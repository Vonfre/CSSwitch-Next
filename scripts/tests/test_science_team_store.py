import importlib.util
import json
from pathlib import Path
import shutil
import stat
import subprocess
import tempfile
import unittest
from unittest.mock import patch, Mock
import zipfile

spec = importlib.util.spec_from_file_location('team_store', Path(__file__).parents[1] / 'science_team_store.py')
t = importlib.util.module_from_spec(spec)
spec.loader.exec_module(t)


SERVER = {'hostname': 'team-server', 'remote_root': '/srv/team-library'}


class LocalTransport:
    host = 'local-fixture'
    namespace = 'test-team'

    def __init__(self, root):
        self.root = Path(root)
        self.fail_put = None
        self.before_rename = None

    def remote(self, relative):
        return str(self.root / relative)

    def initialize(self):
        (self.root / 'projects').mkdir(parents=True, exist_ok=True)

    def mkdir(self, relative):
        (self.root / relative).mkdir(exist_ok=True)

    def list(self, relative):
        return [name for name in self.list_all(relative) if not name.startswith('.')]

    def list_all(self, relative):
        return [p.name for p in (self.root / relative).iterdir()]

    def get(self, relative, local, limit):
        source = self.root / relative
        if source.stat().st_size > limit:
            raise t.TeamError('size limit')
        shutil.copyfile(source, local)

    def get_files(self, files, limit):
        for relative, local in files:
            self.get(relative, local, limit)

    def put(self, local, relative):
        if self.fail_put == Path(relative).name:
            raise t.TeamError('connection lost')
        shutil.copyfile(local, self.root / relative)

    def rename(self, source, target):
        if self.before_rename:
            fn, self.before_rename = self.before_rename, None
            fn()
        (self.root / source).rename(self.root / target)


class TeamTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.remote = LocalTransport(self.root / 'remote')
        self.a = t.TeamStore(self.root / 'a', self.remote)
        self.b = t.TeamStore(self.root / 'b', self.remote)
        self.source = self.root / '会话 包.zip'
        self.archive({'conversation.jsonl': '{"text":"' + '长' * 70000 + '"}\n', 'files/图像.txt': 'v1'})

    def archive(self, files):
        with zipfile.ZipFile(self.source, 'w', compression=zipfile.ZIP_DEFLATED) as z:
            for name, text in files.items():
                z.writestr(name, text)

    def publish(self, client=None, parents=None, author='Alice'):
        return (client or self.a).publish('sample', self.source, '示例项目', author, '保存研究进展', parents or [])['manifest']

    def test_roundtrip_exact_bytes_and_git_parent_history(self):
        original = self.source.read_bytes()
        first = self.publish()
        self.assertFalse(self.a.check()['projects'][0]['has_update'])
        self.assertTrue(self.b.check()['projects'][0]['has_update'])
        local = self.b.download('sample', first['revision'])
        self.assertEqual(Path(local['path']).read_bytes(), original)
        self.assertFalse(self.b.check()['projects'][0]['has_update'])
        with zipfile.ZipFile(local['path']) as z:
            self.assertGreater(len(z.read('conversation.jsonl')), 60000)
        self.archive({'conversation.jsonl': '{"text":"new"}', 'files/new.txt': 'new'})
        second = self.publish(self.b, [first['revision']], 'Bob')
        self.assertTrue(self.a.check()['projects'][0]['has_update'])
        diff = self.a.compare('sample', first['revision'], second['revision'])
        self.assertEqual({d['change'] for d in diff['changes']}, {'added', 'removed', 'modified'})
        downloaded = self.a.download('sample', second['revision'])
        repo = self.root / 'verify.git'
        subprocess.run(['git', 'clone', '--bare', downloaded['git_bundle'], str(repo)], check=True, capture_output=True)
        parents = subprocess.check_output(['git', '--git-dir='+str(repo), 'rev-list', '--parents', '-n', '1', 'HEAD'], text=True).split()
        self.assertEqual(parents, [second['git_commit'], first['git_commit']])
        authors = subprocess.check_output(['git', '--git-dir='+str(repo), 'log', '--format=%an'], text=True).splitlines()
        self.assertEqual(authors, ['Bob', 'Alice'])

    def test_project_move_and_restore_preserve_remote_zip_history_and_local_cache(self):
        first = self.publish()
        fork = self.a.publish('sample', self.source, '分支示例项目', 'Alice', '新分支', [],
                              branch='other', base_revision=first['revision'])['manifest']
        prior = self.b.check()['projects'][0]
        downloaded = Path(self.b.download('sample', first['revision'])['path'])
        contents = downloaded.read_bytes()
        b_state = self.b.state()
        moved = self.a.run('project_trash', {'project': 'sample', 'expected_heads': prior['heads']})
        hidden = self.remote.root / 'projects' / moved['trash_id']
        self.assertEqual(moved['project'], 'sample')
        self.assertTrue((hidden / fork['revision'] / 'history.bundle').is_file())
        self.assertEqual((hidden / first['revision'] / 'package.zip').read_bytes(), contents)
        self.assertEqual(downloaded.read_bytes(), contents)
        self.assertEqual(self.b.state(), b_state)
        checked = self.b.check()
        self.assertEqual(checked['projects'], [])
        self.assertEqual(len(checked['trashed']), 1)
        self.assertEqual(checked['trashed'][0]['project'], 'sample')
        self.assertEqual(checked['trashed'][0]['trash_id'], moved['trash_id'])
        self.assertGreater(checked['trashed'][0]['trashed_at'], 0)
        self.assertIn(checked['trashed'][0]['title'], {first['title'], fork['title']})
        self.assertEqual(self.remote.list('projects'), [])
        self.assertEqual(self.b.run('project_restore', moved), {'project': 'sample'})
        self.assertFalse(hidden.exists())
        self.assertEqual(self.a.check()['trashed'], [])
        self.assertEqual(self.b.check()['projects'][0]['heads'], prior['heads'])

    def test_project_move_rejects_stale_or_invalid_heads_without_rename(self):
        first = self.publish()
        self.publish(parents=[first['revision']])
        with patch.object(self.remote, 'rename') as rename:
            with self.assertRaisesRegex(t.TeamError, '已有新版本'):
                self.a.project_trash('sample', [first['revision']])
            for heads in (None, [], ['../evil'], [first['revision']] * 2):
                with self.subTest(heads=heads), self.assertRaises(t.TeamError):
                    self.a.project_trash('sample', heads)
            rename.assert_not_called()

    def test_project_restore_never_clobbers_an_existing_project(self):
        first = self.publish()
        moved = self.a.project_trash('sample', [first['revision']])
        fresh = self.publish(self.b)
        with patch.object(self.remote, 'rename') as rename:
            with self.assertRaisesRegex(t.TeamError, '不能覆盖还原'):
                self.a.project_restore(moved['trash_id'])
            with self.assertRaisesRegex(t.TeamError, '标识无效'):
                self.a.project_restore('../sample')
            rename.assert_not_called()
        self.assertTrue((self.remote.root / 'projects' / moved['trash_id']).is_dir())
        self.assertEqual(self.a.check()['projects'][0]['heads'], [fresh['revision']])

    def test_trash_title_preview_is_bounded_and_titleless_ids_can_restore(self):
        project = 'p' + 'x' * 79
        title = '示例会话' * 30
        rev = self.a.publish(project, self.source, title, 'Alice', '保存进展', [])['manifest']['revision']
        moved = self.a.project_trash(project, [rev])
        item = self.b.check()['trashed'][0]
        self.assertLessEqual(len(item['trash_id'].encode()), 255)
        self.assertLessEqual(len(item['title'].encode()), 56)
        self.assertTrue(title.startswith(item['title']))
        # Verify an item without an optional preview still appears and restores.
        raw_id = moved['trash_id'].rsplit('.', 1)[0]
        self.remote.rename('projects/' + moved['trash_id'], 'projects/' + raw_id)
        self.assertNotIn('title', self.b.check()['trashed'][0])
        self.assertEqual(self.b.project_restore(raw_id), {'project': project})

    def test_project_move_rolls_back_if_a_publish_finishes_during_rename(self):
        first = self.publish()
        self.remote.before_rename = lambda: self.publish(self.b, parents=[first['revision']])
        with self.assertRaisesRegex(t.TeamError, '检测到新版本，已还原项目'):
            self.a.project_trash('sample', [first['revision']])
        checked = self.b.check()
        self.assertEqual(checked['trashed'], [])
        self.assertEqual(len(checked['projects'][0]['revisions']), 2)

    def test_files_directory_search_and_paging_use_only_selected_metadata(self):
        paths = {f'资料/DATA-{i:03}.txt': 'ab' for i in range(103)}
        self.archive({**paths, '资料/sub/图.txt': '1', '资料集/data.txt': '', 'zero': ''})
        first = self.publish()['revision']
        self.archive({'new': 'latest'})
        self.publish(parents=[first])
        params = {'project': 'sample', 'revision': first}
        with patch.object(self.remote, 'get', wraps=self.remote.get) as get:
            root = self.b.run('files', params)
        self.assertEqual(root, {'files': [{'kind':'dir','path':'资料','bytes':0},
                                          {'kind':'dir','path':'资料集','bytes':0},
                                          {'kind':'file','path':'zero','bytes':0}], 'offset':0, 'total':3})
        self.assertEqual([call.args[0] for call in get.call_args_list],
                         [f'projects/sample/{first}/{name}.json' for name in ('manifest','inventory')])
        with patch.object(self.remote, 'get', wraps=self.remote.get) as get:
            page = self.b.run('files', {**params, 'directory':'资料'})
        self.assertEqual([call.args[0] for call in get.call_args_list], [f'projects/sample/{first}/manifest.json'])
        (self.b.cache / 'last-inventory.json').write_bytes(b'bad local metadata')
        self.assertEqual((page['total'], len(page['files']), page['files'][0]['path']), (104,100,'资料/sub'))
        page = self.b.run('files', {**params, 'query':'data-', 'offset':100})
        self.assertEqual(page, {'files':[{'kind':'file','path':f'资料/DATA-{i}.txt','bytes':2} for i in range(100,103)],
                                'total':103,'offset':100})
        self.assertEqual(self.b.run('files', {**params,'query':'图','directory':'资料','offset':1}),
                         {'files':[],'total':1,'offset':1})
        self.assertEqual(self.b.state()['known'], {})

    def test_files_reject_invalid_parameters_and_corrupt_inventory(self):
        rev = self.publish()['revision']
        params = {'project':'sample','revision':rev}
        for invalid in [{'query':[]},{'offset':True},{'offset':-1},{'directory':'../other'},
                        {'directory':'/root'},{'directory':None},{'project':'../other'},{'revision':''}]:
            with self.subTest(invalid=invalid), self.assertRaises(t.TeamError), patch.object(self.remote,'get') as get:
                try:
                    self.b.run('files',{**params,**invalid})
                finally:
                    get.assert_not_called()
        (self.remote.root/'projects'/'sample'/rev/'inventory.json').write_bytes(b'[]')
        with self.assertRaisesRegex(t.TeamError,'SHA-256'):
            self.b.run('files',params)

    def test_stale_publisher_is_rejected_without_overwrite(self):
        first = self.publish()
        with self.assertRaisesRegex(t.TeamError, '团队版本已更新'):
            self.publish(self.b)
        self.assertEqual(t.heads(self.a.revisions('sample')), [first['revision']])

    def test_parallel_publication_retains_both_heads(self):
        first = self.publish()
        other = []
        self.remote.before_rename = lambda: other.append(self.publish(self.b, [first['revision']], 'Bob'))
        mine = self.publish(self.a, [first['revision']])
        project = self.a.check()['projects'][0]
        self.assertTrue(project['diverged'])
        self.assertEqual(set(project['heads']), {mine['revision'], other[0]['revision']})
        self.assertTrue(project['has_update'])
        merged = self.publish(self.a, project['heads'])
        self.assertEqual(t.heads(self.a.revisions('sample')), [merged['revision']])

    def test_cleanup_only_after_success_for_current_app_export(self):
        directory = self.root.resolve() / 'science-archives'
        directory.mkdir()
        source = directory / ('project-' + 'a'*32 + '.zip')
        shutil.copyfile(self.source, source)
        self.a.archive_dir = directory
        checksum = t.digest(source)
        params = ('sample', source, '项目', 'Alice', '更新', [])
        self.remote.fail_put = 'history.bundle'
        with self.assertRaises(t.TeamError):
            self.a.publish(*params, cleanup_sha256=checksum)
        self.assertTrue(source.is_file())
        self.remote.fail_put = None
        result = self.a.publish(*params, cleanup_sha256=checksum)
        self.assertTrue(result['local_archive_removed'])
        self.assertFalse(source.exists())
        downloaded = self.b.download('sample', result['manifest']['revision'])
        self.assertEqual(t.digest(downloaded['path']), checksum)

    def test_full_copy_fallback_checks_space_before_copying(self):
        free = shutil.disk_usage(self.root)._replace(free=0)
        with patch.object(t, 'clone_archive', return_value=False), patch.object(t.shutil, 'disk_usage', return_value=free):
            with self.assertRaisesRegex(t.TeamError, '空间不足'):
                self.publish()
        self.assertTrue(self.source.is_file())
        self.assertEqual(self.a.check()['projects'], [])

    def test_partial_upload_is_not_published(self):
        self.remote.fail_put = 'history.bundle'
        with self.assertRaisesRegex(t.TeamError, 'connection lost'):
            self.publish()
        self.assertEqual(self.b.check()['projects'], [])
        self.assertTrue(any(p.name.startswith('.upload-') for p in (self.remote.root / 'projects/sample').iterdir()))

    def test_named_fork_preserves_main_and_git_branch(self):
        first = self.publish()
        fork = self.b.publish('sample', self.source, '示例项目', 'Bob', '独立分析', [],
                              branch='bob/分析', base_revision=first['revision'])['manifest']
        project = self.a.check()['projects'][0]
        self.assertFalse(project['diverged'])
        self.assertEqual({b['name']: b['heads'] for b in project['branches']},
                         {'main': [first['revision']], 'bob/分析': [fork['revision']]})
        downloaded = self.a.download('sample', fork['revision'])
        repo = self.root / 'named.git'
        subprocess.run(['git', 'clone', '--bare', downloaded['git_bundle'], str(repo)], check=True, capture_output=True)
        ref = subprocess.check_output(['git', '--git-dir='+str(repo), 'symbolic-ref', 'HEAD'], text=True).strip()
        self.assertEqual(ref, 'refs/heads/bob/分析')
        lineage = subprocess.check_output(['git', '--git-dir='+str(repo), 'rev-list', '--parents', '-n', '1', 'HEAD'], text=True).split()
        self.assertEqual(lineage, [fork['git_commit'], first['git_commit']])
        # Downloading another branch must not forget already acquired versions.
        self.assertFalse(self.a.check()['projects'][0]['has_update'])

    def test_members_advance_different_branches_independently(self):
        first = self.publish()
        fork = self.b.publish('sample', self.source, '示例项目', 'Bob', '分支初版', [],
                              branch='bob', base_revision=first['revision'])['manifest']
        main = self.publish(parents=[first['revision']])
        next_b = self.b.publish('sample', self.source, '示例项目', 'Bob', '分支第二版', [fork['revision']],
                                branch='bob')['manifest']
        project = self.a.check()['projects'][0]
        self.assertEqual(set(project['heads']), {main['revision'], next_b['revision']})
        self.assertEqual(next_b['parents'], [fork['revision']])
        self.a.download('sample', next_b['revision'])
        self.b.download('sample', main['revision'])
        self.assertFalse(self.a.check()['projects'][0]['has_update'])
        self.assertFalse(self.b.check()['projects'][0]['has_update'])
        with self.assertRaisesRegex(t.TeamError, '团队版本已更新'):
            self.b.publish('sample', self.source, '示例项目', 'Bob', '过期上传', [fork['revision']], branch='bob')

    def test_new_branch_requires_known_base_and_existing_branch_rejects_base(self):
        first = self.publish()
        for base in [None, 'r-'+'e'*32]:
            with self.subTest(base=base), self.assertRaises(t.TeamError):
                self.a.publish('sample', self.source, '示例项目', 'Alice', '分支', [], branch='alice', base_revision=base)
        with self.assertRaises(t.TeamError):
            self.a.publish('sample', self.source, '示例项目', 'Alice', '重置', [first['revision']],
                           branch='main', base_revision=first['revision'])

    def test_concurrent_creation_of_same_named_branch_retains_both(self):
        first = self.publish()
        other = []
        self.remote.before_rename = lambda: other.append(self.b.publish(
            'sample', self.source, '示例项目', 'Bob', '并行创建', [], branch='analysis', base_revision=first['revision'])['manifest'])
        mine = self.a.publish('sample', self.source, '示例项目', 'Alice', '创建', [],
                              branch='analysis', base_revision=first['revision'])['manifest']
        branches = {b['name']: b['heads'] for b in self.a.check()['projects'][0]['branches']}
        self.assertEqual(branches['main'], [first['revision']])
        self.assertEqual(set(branches['analysis']), {mine['revision'], other[0]['revision']})

    def test_legacy_manifest_maps_to_main(self):
        first = self.publish()
        first['format'] = 'csswitch-team-v1'
        del first['branch']
        t.validate_manifest(first, 'sample', first['revision'])
        self.assertEqual(t.branch_heads([first]), {'main': [first['revision']]})

    def test_branch_names_reject_git_ref_syntax_and_ui_sentinel(self):
        for name in ['', '-x', '../x', 'a//b', 'a..b', 'HEAD', 'snapshot', '__new__', 'a.lock', 'a\nb', 'a@{1}']:
            with self.subTest(name=name), self.assertRaises(t.TeamError):
                t.branch_name(name)

    def test_corrupt_download_never_replaces_verified_copy(self):
        first = self.publish()
        local = Path(self.b.download('sample', first['revision'])['path'])
        expected = local.read_bytes()
        (self.remote.root / 'projects/sample' / first['revision'] / 'package.zip').write_bytes(b'bad')
        with self.assertRaisesRegex(t.TeamError, 'SHA-256'):
            self.b.download('sample', first['revision'])
        self.assertEqual(local.read_bytes(), expected)

    def test_tampered_parent_git_bundle_is_rejected(self):
        first = self.publish()
        (self.remote.root / 'projects/sample' / first['revision'] / 'history.bundle').write_bytes(b'bad')
        with self.assertRaisesRegex(t.TeamError, 'SHA-256'):
            self.publish(self.b, [first['revision']])
        self.assertEqual(len(self.a.revisions('sample')), 1)

    def test_archive_paths_and_symlinks_rejected(self):
        for name in ['../escape', '/absolute', 'C:/private', 'a\\b', 'a/../b', 'a\nb']:
            with self.subTest(name=name):
                self.archive({name: 'x'})
                with self.assertRaises(t.TeamError):
                    t.inventory(self.source)
        with zipfile.ZipFile(self.source, 'w') as z:
            i = zipfile.ZipInfo('link')
            i.external_attr = (stat.S_IFLNK | 0o777) << 16
            z.writestr(i, '/private')
        with self.assertRaises(t.TeamError):
            t.inventory(self.source)

    def test_archive_size_budget_and_empty_archive(self):
        with patch.object(t, 'MAX_EXPANDED', 10):
            with self.assertRaises(t.TeamError):
                t.inventory(self.source)
        self.archive({})
        with self.assertRaises(t.TeamError):
            self.publish()

    def test_ids_cannot_escape_or_inject_commands(self):
        for value in ['../other', 'a\n!touch pwn', 'a/b', '-oProxyCommand=x', '', '中文']:
            with self.subTest(value=value):
                with self.assertRaises(t.TeamError):
                    self.a.revisions(value)
        with self.assertRaises(t.TeamError):
            t.SFTP().remote('../outside')
        with self.assertRaises(t.TeamError):
            t.quoted('a\nrm b')
        self.assertEqual(t.quoted('/tmp/a*[x]".zip'), '"/tmp/a\\*\\[x\\]\\".zip"')

    def test_missing_and_cyclic_parents_fail_closed(self):
        with self.assertRaises(t.TeamError):
            t.heads([{'revision': 'a', 'parents': ['b']}])
        with self.assertRaises(t.TeamError):
            t.heads([{'revision': 'a', 'parents': ['b']}, {'revision': 'b', 'parents': ['a']}])

    def test_manifest_size_or_identity_tampering(self):
        first = self.publish()
        with self.assertRaises(t.TeamError):
            t.validate_manifest(first, 'other', first['revision'])
        first['package']['bytes'] = t.MAX_PACKAGE + 1
        with self.assertRaises(t.TeamError):
            t.validate_manifest(first, 'sample', first['revision'])

    def test_offline_check_does_not_change_known_versions(self):
        first = self.publish()
        self.b.download('sample', first['revision'])
        before = self.b.state()
        with patch.object(self.remote, 'list', side_effect=t.TeamError('offline')):
            with self.assertRaises(t.TeamError):
                self.b.check()
        self.assertEqual(self.b.state(), before)

    def test_metadata_stat_batch_fails_before_get_on_missing_or_oversize_file(self):
        sftp = t.SFTP()
        files = [('a', self.root / 'a.json'), ('b', self.root / 'b.json')]
        def row(name, size):
            return f'-rw-r--r-- 1 1000 1000 {size} Nov 24 12:00 {sftp.remote(name)}\n'
        for output in [row('a', 10), row('a', 10) + row('b', 101), row('b', 10) + row('a', 10)]:
            with self.subTest(output=output), patch.object(sftp, 'run', return_value=output) as run:
                with self.assertRaises(t.TeamError):
                    sftp.get_files(files, 100)
                run.assert_called_once()

    def test_local_openssh_batch_checks_versions_without_server_login(self):
        server = next((p for p in ['/usr/libexec/sftp-server', '/usr/lib/openssh/sftp-server'] if Path(p).is_file()), None)
        if not server or not shutil.which('sftp'):
            self.skipTest('local OpenSSH sftp-server unavailable')
        first = self.publish()
        second = self.publish(parents=[first['revision']])
        remote = t.SFTP()
        remote.base = str(self.remote.root)
        def local_run(commands, **kwargs):
            p = subprocess.run(['sftp', '-D', server, '-b', '-'], input='\n'.join(commands) + '\n',
                               capture_output=True, text=True, check=True, timeout=20)
            return p.stdout
        with patch.object(remote, 'run', side_effect=local_run) as run:
            versions = t.TeamStore(self.root / 'check', remote).revisions('sample')
        self.assertEqual([v['revision'] for v in versions], [second['revision'], first['revision']])
        self.assertEqual([len(call.args[0]) for call in run.call_args_list], [1, 2, 2])
        with patch.object(remote, 'run', side_effect=local_run), patch.object(remote, 'initialize'):
            client = t.TeamStore(self.root / 'check', remote)
            moved = client.project_trash('sample', [second['revision']])
            self.assertEqual(remote.list('projects'), [])
            self.assertIn(moved['trash_id'], remote.list_all('projects'))
            self.assertEqual(client.check()['trashed'][0]['title'], second['title'])
            client.project_restore(moved['trash_id'])
            self.assertEqual(client.check()['projects'][0]['heads'], [second['revision']])

    def test_transport_uses_configured_alias_and_directory(self):
        result = subprocess.CompletedProcess([], 0, 'sftp> pwd\n', '')
        with patch.object(t.shutil, 'which', return_value='/usr/bin/sftp'), patch.object(t.transfer, 'stream_sftp', return_value=result) as run:
            t.SFTP(config=SERVER).initialize()
        args = run.call_args.args[0]
        self.assertEqual(args[0], '/usr/bin/sftp')
        self.assertEqual(args[-1], 'team-server')
        self.assertIn('-oStrictHostKeyChecking=yes', args)
        self.assertNotIn('shell', run.call_args.kwargs)
        self.assertIn('/srv/team-library', '\n'.join(run.call_args.args[1]))


class ConnectionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.cache = Path(self.tmp.name)
        self.remote = Mock()
        self.factory = Mock(return_value=self.remote)
        self.manager = t.TeamConnection(self.cache, 'app-one', transport_factory=self.factory)

    def test_status_and_save_never_connect_and_remote_actions_require_login(self):
        self.assertFalse(self.manager.run('connection_status', {})['configured'])
        self.manager.run('connection_save', {'config': {**SERVER, 'username': 'alice', 'port': '22'}})
        for op in ('check', 'download', 'publish', 'compare', 'files', 'project_trash', 'project_restore'):
            with self.assertRaisesRegex(t.TeamError, '先连接服务器'):
                self.manager.run(op, {})
        self.factory.assert_not_called()
        self.assertEqual(self.manager.path.stat().st_mode & 0o777, 0o600)

    def test_local_cache_prune_reuses_server_identity_without_transport(self):
        params = {'project': 'sample'}
        with self.assertRaisesRegex(t.TeamError, '先保存服务器'):
            self.manager.run('cache_prune', params)
        configured = self.manager.save({**SERVER, 'username': 'alice'})['config']
        identity = t.hashlib.sha256(t.canonical(configured)).hexdigest()
        cache_module = Mock()
        spec = Mock()
        with patch.object(t.importlib.util, 'spec_from_file_location', return_value=spec) as source, \
             patch.object(t.importlib.util, 'module_from_spec', return_value=cache_module):
            self.assertIs(self.manager.run('cache_prune', params), cache_module.prune_downloads.return_value)
        self.assertEqual(source.call_args.args[1].name, 'science_team_cache.py')
        cache_module.prune_downloads.assert_called_once_with(self.cache / 'servers' / identity, 'sample')
        self.factory.assert_not_called()

    def test_login_persists_across_requests_but_not_app_restart(self):
        status = self.manager.run('connection_connect', {'config': {**SERVER, 'username': 'alice'}})
        self.assertTrue(status['connected'])
        self.remote.verify.assert_called_once()
        same_app = t.TeamConnection(self.cache, 'app-one')
        self.assertTrue(same_app.status()['connected'])
        restarted = t.TeamConnection(self.cache, 'app-two')
        self.assertFalse(restarted.status()['connected'])
        self.assertEqual(restarted.status()['status'], 'unverified')
        self.assertEqual(restarted.status()['last_connected_at'], status['last_connected_at'])
        self.assertEqual(restarted.status()['config']['username'], 'alice')
        with self.assertRaises(t.TeamError):
            restarted.run('check', {})

    def test_disconnect_and_config_change_revoke_access(self):
        self.manager.connect({'config': SERVER})
        self.manager.run('connection_disconnect', {})
        self.assertFalse(self.manager.status()['connected'])
        self.manager.connect({})
        self.manager.save({'username': 'bob'})
        self.assertFalse(self.manager.status()['connected'])
        self.assertIsNone(self.manager.status()['last_connected_at'])

    def test_failed_authentication_saves_settings_without_granting_access(self):
        self.remote.verify.side_effect = t.ConnectionError('Permission denied')
        with self.assertRaises(t.ConnectionError):
            self.manager.connect({'config': {**SERVER, 'username': 'alice'}})
        status = self.manager.status()
        self.assertFalse(status['connected'])
        self.assertTrue(status['configured'])
        self.assertEqual(status['error'], 'Permission denied')
        self.remote.initialize.assert_not_called()

    def test_transport_failure_revokes_login_and_stops_future_network_calls(self):
        self.manager.connect({'config': SERVER})
        self.remote.initialize.side_effect = t.ConnectionError('connection lost')
        with self.assertRaises(t.ConnectionError):
            self.manager.run('check', {})
        self.factory.reset_mock()
        with self.assertRaisesRegex(t.TeamError, '先连接服务器'):
            self.manager.run('check', {})
        self.factory.assert_not_called()
        self.assertFalse(self.manager.status()['connected'])

    def test_each_server_configuration_has_isolated_cache(self):
        caches = []
        def capture(store, operation, params):
            caches.append(store.cache)
        with patch.object(t.TeamStore, 'run', capture):
            for user in ('alice', 'bob', 'alice'):
                self.manager.connect({'config': {**SERVER, 'username': user}})
                self.manager.run('check', {})
        self.assertNotEqual(caches[0], caches[1])
        self.assertEqual(caches[0], caches[2])

    def test_invalid_config_and_secrets_rejected_without_saving(self):
        for config in ({'password': 'never-store'}, {'hostname': '-oProxyCommand=touch pwn'},
                       {'hostname': 'host\nfoo'}, {'username': 'alice@host'}, {'port': '65536'},
                       {'port': '22 -oFoo'}, {'identity_file': '-X'}, {'hostname': ['bad']},
                       {'remote_root': '/srv/../other'}, {'remote_root': 'relative'}):
            with self.subTest(config=config):
                with self.assertRaises(t.TeamError):
                    self.manager.save(config)
        self.assertFalse(self.manager.path.exists())
        self.factory.assert_not_called()

    def test_overrides_use_sftp_argv(self):
        config = {**SERVER, 'hostname': '10.0.0.8', 'username': 'alice', 'port': '2222', 'identity_file': '/tmp/a key'}
        result = subprocess.CompletedProcess([], 0, '', '')
        with patch.object(t.shutil, 'which', return_value='/usr/bin/sftp'), patch.object(t.transfer, 'stream_sftp', return_value=result) as run:
            t.SFTP(config=config).verify()
        args = run.call_args.args[0]
        self.assertEqual(args[-1], '10.0.0.8')
        for option in ('-oUser=alice', '-oPort=2222', '/tmp/a key', '-oControlPath=none'):
            self.assertIn(option, args)
        self.assertEqual(run.call_args.args[1], ['cd "/srv/team-library"', 'pwd'])
        self.assertNotIn('shell', run.call_args.kwargs)

    def test_publish_conflict_does_not_revoke_valid_connection(self):
        self.manager.connect({'config': SERVER})
        with patch.object(t.TeamStore, 'run', side_effect=t.TeamError('团队版本已更新')):
            with self.assertRaises(t.TeamError):
                self.manager.run('publish', {})
        self.assertTrue(self.manager.status()['connected'])


if __name__ == '__main__':
    unittest.main()
