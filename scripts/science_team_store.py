"""SFTP-only immutable team archives, plus local verified Science archive operations.

The SSH host or alias and storage root are configured per connection.
Run with a JSON request on stdin; stdout is newline-delimited progress/result JSON.
"""
import contextlib
import hashlib
from graphlib import CycleError, TopologicalSorter
import importlib.util
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import uuid
import zipfile

_spec = importlib.util.spec_from_file_location('science_progress', Path(__file__).with_name('science_progress.py'))
transfer = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(transfer)

NAMESPACE = 'csswitch-v1'
MAX_PACKAGE = 20 * 1024**3
MAX_EXPANDED = 100 * 1024**3
MAX_FILES = 100000
MAX_META = 32 * 1024**2
MAX_BUNDLE = 128 * 1024**2
IDENT = re.compile(r'[a-z][a-z0-9_-]{0,79}\Z')
REVISION = re.compile(r'r-[a-f0-9]{32}\Z')
TRASH = re.compile(r'\.trash-(?P<stamp>[0-9]{1,14})-[a-f0-9]{32}-(?P<project>[a-z][a-z0-9_-]{0,79})'
                   r'(?:\.(?P<title>(?:[a-f0-9]{2}){1,56}))?\Z')
HASH = re.compile(r'[a-f0-9]{64}\Z')


class TeamError(ValueError):
    pass


class ConnectionError(TeamError):
    pass


def connection_config(value):
    if not isinstance(value, dict) or set(value) - {'hostname', 'username', 'port', 'identity_file', 'remote_root'}:
        raise TeamError('服务器配置格式无效；仅支持主机、共享目录、用户名、端口与密钥路径。')
    result = {}
    for name in ('hostname', 'username', 'port', 'identity_file', 'remote_root'):
        item = value.get(name, '')
        if not isinstance(item, str) or len(item) > 1024 or any(ord(c) < 32 for c in item):
            raise TeamError('服务器配置包含无效字符。')
        result[name] = item.strip()
    if result['hostname'] and not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9.-]{0,252}', result['hostname']):
        raise TeamError('服务器地址无效；请输入主机名、SSH 别名或 IPv4 地址。')
    if result['username'] and not re.fullmatch(r'[A-Za-z0-9_][A-Za-z0-9_.-]{0,63}', result['username']):
        raise TeamError('SSH 用户名无效。')
    port = result['port']
    if port and (not port.isascii() or not port.isdigit() or not 1 <= int(port) <= 65535):
        raise TeamError('端口必须是 1–65535 的整数。')
    if port:
        result['port'] = str(int(port))
    if result['identity_file']:
        path = Path(result['identity_file']).expanduser()
        if not path.is_absolute():
            raise TeamError('密钥文件必须使用绝对路径或 ~/ 路径。')
        result['identity_file'] = str(path)
    root = result['remote_root']
    if root:
        if not root.startswith('/') or root.startswith('//') or '..' in root.split('/'):
            raise TeamError('共享目录必须是远端绝对路径，且不能包含 ..。')
        result['remote_root'] = str(PurePosixPath(root))
    return result


def identifier(value, revision=False):
    if not isinstance(value, str) or not (REVISION if revision else IDENT).fullmatch(value):
        raise TeamError('项目或版本 ID 无效。请使用小写字母、数字、短横线或下划线。')
    return value


def branch_name(value):
    if (not isinstance(value, str) or len(value) > 80 or value in ('HEAD', 'snapshot', '__new__') or
            not re.fullmatch(r'[^\W-][\w-]*(?:/[^\W-][\w-]*)*', value)):
        raise TeamError('分支名请使用字母、汉字、数字、下划线、短横线或 / 分组；不能使用 HEAD 或 snapshot。')
    return value


def canonical(value):
    return (json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2) + '\n').encode('utf-8')


def digest(path, progress=None):
    return transfer.digest(path, progress, '校验 SHA-256：' + Path(path).name)


def clone_archive(source, destination):
    if sys.platform != 'darwin':
        return False
    import ctypes
    clonefile = ctypes.CDLL(None).clonefile
    clonefile.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_int]
    return clonefile(os.fsencode(source), os.fsencode(destination), 0x0001) == 0  # CLONE_NOFOLLOW


def file_stamp(info):
    return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)


def write_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    temp = path.with_name(path.name + '.' + uuid.uuid4().hex + '.tmp')
    try:
        temp.write_bytes(canonical(value))
        os.chmod(temp, 0o600)
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


def label(value, name, limit):
    if not isinstance(value, str) or not value.strip() or len(value) > limit or any(ord(c) < 32 and c != '\n' for c in value):
        raise TeamError(name + '为空、过长或含控制字符。')
    return value.strip()


def quoted(path):
    """Quote the SFTP batch language, which is not a shell."""
    text = str(path)
    if any(ord(c) < 32 for c in text):
        raise TeamError('路径包含控制字符。')
    return '"' + ''.join('\\' + c if c in '\\"*?[]' else c for c in text) + '"'


class SFTP:
    def __init__(self, namespace=NAMESPACE, config=None, progress=None):
        self.namespace = identifier(namespace)
        self.config = connection_config(config or {})
        self.host = self.config['hostname']
        self.root = self.config['remote_root']
        self.base = self.root.rstrip('/') + '/' + self.namespace
        self.progress = progress or (lambda _: None)

    def verify(self):
        # Authentication and directory access must succeed before listing team data.
        self.run([f'cd {quoted(self.root)}', 'pwd'])

    def remote(self, relative):
        path = PurePosixPath(relative)
        if path.is_absolute() or '..' in path.parts or not all(re.fullmatch(r'[A-Za-z0-9_.-]+', s) for s in path.parts):
            raise TeamError('远端路径不在团队存储目录内。')
        return self.base + ('/' + str(path) if str(path) != '.' else '')

    def run(self, commands, timeout=60, transfer_info=None):
        if not self.host or not self.root:
            raise ConnectionError('请填写 SSH 主机或别名与共享目录。')
        exe = shutil.which('sftp')
        if not exe:
            raise ConnectionError('未找到 OpenSSH sftp，请先安装 OpenSSH。')
        try:
            args = [exe, '-oLogLevel=ERROR', '-oBatchMode=yes', '-oStrictHostKeyChecking=yes',
                                '-oConnectTimeout=10', '-oServerAliveInterval=15',
                                '-oServerAliveCountMax=3', '-oControlMaster=no', '-oControlPath=none']
            for name, option in [('username', 'User'), ('port', 'Port')]:
                if self.config[name]:
                    args.append('-o' + option + '=' + self.config[name])
            if self.config['identity_file']:
                args.extend(['-i', self.config['identity_file'], '-oIdentitiesOnly=yes'])
            args.extend(['-b', '-', self.host])
            p = transfer.stream_sftp(args, commands, timeout, self.progress, transfer_info)
        except subprocess.TimeoutExpired:
            raise ConnectionError('SFTP 超时，连接状态已失效；请重新连接后确认远端版本。') from None
        except OSError as exc:
            raise ConnectionError('无法启动 SFTP：' + str(exc)) from None
        if p.returncode:
            detail = (p.stderr.strip() or p.stdout.strip())[-1200:]
            raise ConnectionError('SFTP 操作失败：' + detail)
        return p.stdout

    def initialize(self):
        # Ignore only an existing mkdir; cd must succeed before further operations.
        self.run([f'cd {quoted(self.root)}', f'-mkdir {quoted(self.base)}',
                  f'cd {quoted(self.base)}', '-mkdir projects', 'cd projects'])

    def mkdir(self, relative):
        remote = quoted(self.remote(relative))
        self.run([f'-mkdir {remote}', f'cd {remote}'])

    def list(self, relative):
        return self._list(relative, 'ls -1')

    def list_all(self, relative):
        return self._list(relative, 'ls -1a')

    def _list(self, relative, command):
        output = self.run([f'{command} {quoted(self.remote(relative))}'])
        lines = [line.strip() for line in output.splitlines() if line.strip() and not line.startswith('sftp>')]
        if len(lines) > 20000:
            raise TeamError('远端版本过多，请分项目归档。')
        # PurePosixPath would collapse '/.' to the requested directory name,
        # which would make a hidden-file listing invent an active project.
        return [name for line in lines if (name := line.rsplit('/', 1)[-1]) not in ('', '.', '..')]

    def file_sizes(self, paths, limit):
        output = self.run([f'ls -ln {quoted(path)}' for path in paths])
        rows = [line.split(None, 8) for line in output.splitlines() if line.startswith('-')]
        if len(rows) != len(paths):
            raise TeamError('远端文件不是可识别的普通文件。')
        sizes = []
        for path, row in zip(paths, rows):
            if len(row) != 9 or row[8] != path or not row[4].isdigit():
                raise TeamError('远端文件不是可识别的普通文件。')
            size = int(row[4])
            if size > limit:
                raise TeamError('远端文件超过允许大小。')
            sizes.append(size)
        return sizes

    def get_files(self, files, limit, show_progress=False):
        # One stat batch, then one download batch. Never download unchecked paths.
        paths = [self.remote(relative) for relative, _ in files]
        sizes = self.file_sizes(paths, limit)
        info = None
        if show_progress:
            info = {'phase': 'download', 'name': PurePosixPath(paths[0]).name,
                    'total': sizes[0], 'local': str(files[0][1])}
        self.run([f'get {quoted(path)} {quoted(local)}' for path, (_, local) in zip(paths, files)],
                 timeout=3600 if show_progress else 60, transfer_info=info)
        for (_, local), size in zip(files, sizes):
            if Path(local).stat().st_size != size:
                raise TeamError('远端文件在传输期间大小变化，已拒绝。')

    def get(self, relative, local, limit):
        self.get_files([(relative, local)], limit, show_progress=True)

    def put(self, local, relative):
        self.run([f'put {quoted(local)} {quoted(self.remote(relative))}',
                  f'chmod 0640 {quoted(self.remote(relative))}'], timeout=3600,
                 transfer_info={'phase': 'upload', 'name': Path(local).name, 'total': Path(local).stat().st_size})

    def rename(self, source, target):
        self.run([f'rename {quoted(self.remote(source))} {quoted(self.remote(target))}'])


def inventory(path, progress=None):
    """Validate and hash every ZIP member without extracting or executing it."""
    files, seen, expanded = [], set(), 0
    try:
        with zipfile.ZipFile(path) as z:
            if len(z.infolist()) > MAX_FILES:
                raise TeamError('会话包文件数超过限制。')
            total = sum(entry.file_size for entry in z.infolist())
            if total > MAX_EXPANDED:
                raise TeamError('会话包过大，无法校验。')
            meter = transfer.Progress(progress, '校验 ZIP 内容和文件清单…', total)
            done = 0
            for entry in z.infolist():
                name = entry.filename
                p = PurePosixPath(name)
                if (not name or name in seen or p.is_absolute() or '..' in p.parts or
                        '\\' in name or ':' in name or any(ord(c) < 32 for c in name) or
                        str(p) != name.rstrip('/') or stat.S_ISLNK(entry.external_attr >> 16)):
                    raise TeamError('会话包包含重复、不安全路径或符号链接：' + name[:160])
                seen.add(name)
                if entry.is_dir():
                    continue
                expanded += entry.file_size
                if expanded > MAX_EXPANDED or entry.flag_bits & 1:
                    raise TeamError('会话包过大或已加密，无法校验。')
                h, size = hashlib.sha256(), 0
                with z.open(entry) as f:
                    for chunk in iter(lambda: f.read(4 * 1024**2), b''):
                        size += len(chunk)
                        if size > entry.file_size:
                            raise TeamError('会话包文件长度异常。')
                        h.update(chunk)
                        done += len(chunk); meter.update(done)
                files.append({'path': name, 'bytes': size, 'sha256': h.hexdigest()})
            meter.update(done, force=True)
    except (zipfile.BadZipFile, NotImplementedError, RuntimeError) as exc:
        raise TeamError('无法校验 ZIP 会话包：' + str(exc)) from None
    if not files:
        raise TeamError('不能发布空会话包。')
    return sorted(files, key=lambda f: f['path'])


def validate_manifest(m, project, revision):
    if not isinstance(m, dict) or m.get('format') not in ('csswitch-team-v1', 'csswitch-team-v2') or m.get('project') != project or m.get('revision') != revision:
        raise TeamError('远端版本清单格式或标识不匹配。')
    branch_name(m.get('branch', 'main') if m['format'] == 'csswitch-team-v1' else m.get('branch'))
    label(m.get('title'), '项目名称', 200)
    label(m.get('author'), '发布人', 100)
    label(m.get('note'), '版本说明', 2000)
    if not isinstance(m.get('created_at'), int) or not 0 < m['created_at'] < 10**14:
        raise TeamError('版本时间无效。')
    parents = m.get('parents')
    if not isinstance(parents, list) or len(parents) > 32 or len(set(parents)) != len(parents):
        raise TeamError('父版本列表无效。')
    for parent in parents:
        identifier(parent, True)
        if parent == revision:
            raise TeamError('版本不能引用自身。')
    for field, maximum in [('package', MAX_PACKAGE), ('inventory', MAX_META), ('git', MAX_BUNDLE)]:
        item = m.get(field, {})
        if (not isinstance(item, dict) or not isinstance(item.get('sha256'), str) or
                not HASH.fullmatch(item['sha256']) or not isinstance(item.get('bytes'), int) or
                not 0 < item['bytes'] <= maximum):
            raise TeamError('版本文件校验信息无效。')
    if not re.fullmatch(r'[a-f0-9]{40}', m.get('git_commit', '')):
        raise TeamError('Git 提交标识无效。')
    return m


def heads(revisions):
    ids = {m['revision'] for m in revisions}
    used = {p for m in revisions for p in m['parents']}
    if used - ids:
        raise TeamError('版本历史缺少父版本，请刷新或联系目录管理员。')
    # Validate a DAG, including cycles disconnected from otherwise valid heads.
    try:
        TopologicalSorter({m['revision']: m['parents'] for m in revisions}).prepare()
    except CycleError:
        raise TeamError('版本历史存在循环引用。') from None
    return sorted(ids - used)


def branch_heads(revisions):
    """A fork consumes no source-branch tip; same-branch children advance it."""
    heads(revisions)
    result = {}
    for m in revisions:
        result.setdefault(m.get('branch', 'main'), set()).add(m['revision'])
    for m in revisions:
        result[m.get('branch', 'main')].difference_update(m['parents'])
    return {name: sorted(tips) for name, tips in sorted(result.items())}


class TeamStore:
    def __init__(self, cache, transport=None, progress=None, archive_dir=None):
        self.cache = Path(cache)
        self.archive_dir = Path(archive_dir) if archive_dir is not None else None
        self.cache.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.progress = progress or (lambda message: None)
        self.remote = transport or SFTP(progress=self.progress)

    def state(self):
        path = self.cache / 'state.json'
        return json.loads(path.read_text()) if path.exists() else {'known': {}}

    def remember(self, project, revisions):
        state = self.state()
        known = state.setdefault('known', {})
        known[project] = sorted(set(known.get(project, [])) | set(revisions))
        write_json(self.cache / 'state.json', state)

    def json_remote(self, relative):
        with tempfile.TemporaryDirectory(dir=self.cache) as temp:
            path = Path(temp) / 'metadata.json'
            self.remote.get(relative, path, MAX_META)
            return self.read_metadata(path)

    @staticmethod
    def read_metadata(path):
        try:
            return json.loads(path.read_bytes())
        except (ValueError, UnicodeError):
            raise TeamError('远端 JSON 文件损坏。') from None

    def revisions(self, project):
        return self.history(project)[0]

    def history(self, project):
        project = identifier(project)
        return self._history(project, project)

    def _history(self, project, folder):
        result = []
        ids = [r for r in self.remote.list('projects/' + folder) if REVISION.fullmatch(r)]
        for start in range(0, len(ids), 32):
            batch = ids[start:start + 32]
            with tempfile.TemporaryDirectory(dir=self.cache) as temp:
                files = [(f'projects/{folder}/{r}/manifest.json', Path(temp) / r) for r in batch]
                # v1/v2 manifests contain only labels, hashes and up to 32 parent IDs.
                self.remote.get_files(files, 256 * 1024)
                for revision, (_, path) in zip(batch, files):
                    result.append(validate_manifest(self.read_metadata(path), project, revision))
        result.sort(key=lambda m: (m['created_at'], m['revision']), reverse=True)
        return result, branch_heads(result)

    def check(self):
        self.progress('通过 SFTP 检查团队版本…')
        self.remote.initialize()
        state = self.state()
        known, projects, trashed = state.get('known', {}), [], []
        for project in self.remote.list_all('projects'):
            removed = TRASH.fullmatch(project)
            if removed:
                item = {'project': removed['project'], 'trash_id': project, 'trashed_at': int(removed['stamp'])}
                if removed['title']:
                    with contextlib.suppress(UnicodeError, TeamError):
                        item['title'] = label(bytes.fromhex(removed['title']).decode('utf-8'), '项目名称', 56)
                trashed.append(item)
                continue
            if not IDENT.fullmatch(project):
                continue
            revisions, branches = self.history(project)
            if not revisions:
                continue
            acquired = set(known.get(project, []))
            current = sorted(r for tips in branches.values() for r in tips)
            projects.append({'id': project, 'title': revisions[0]['title'],
                             'heads': current, 'diverged': any(len(tips) > 1 for tips in branches.values()),
                             'branches': [{'name': name, 'heads': tips,
                                           'has_update': any(r not in acquired for r in tips)}
                                          for name, tips in branches.items()],
                             'acquired': known.get(project, []),
                             'has_update': any(r not in acquired for r in current),
                             'revisions': revisions})
        return {'host': self.remote.host, 'root': str(self.remote.root), 'namespace': self.remote.namespace,
                'checked_at': int(time.time() * 1000), 'projects': projects,
                'trashed': sorted(trashed, key=lambda item: (item['trashed_at'], item['trash_id']), reverse=True),
                'cache': str(self.cache), 'author': state.get('author', '')}

    def project_trash(self, project, expected_heads):
        project = identifier(project)
        if not isinstance(expected_heads, list) or not 0 < len(expected_heads) <= 20000:
            raise TeamError('移除前必须先刷新并确认项目版本。')
        expected = sorted(identifier(rev, True) for rev in expected_heads)
        if len(set(expected)) != len(expected):
            raise TeamError('移除前必须先刷新并确认项目版本。')
        listed = self.remote.list_all('projects')
        if project not in listed:
            raise TeamError('共享项目不存在或已经移除，请刷新。')
        revisions, branches = self.history(project)
        if not revisions or sorted(rev for tips in branches.values() for rev in tips) != expected:
            raise TeamError('项目已有新版本，请刷新后重新确认是否移除。')
        # A short optional title in the directory name avoids an extra SFTP read
        # for every removed project. Never truncate inside a UTF-8 character.
        title = ' '.join(revisions[0]['title'].split()).encode('utf-8', 'replace')[:56].decode('utf-8', 'ignore')
        trash_id = f'.trash-{int(time.time() * 1000)}-{uuid.uuid4().hex}-{project}'
        if title:
            trash_id += '.' + title.encode().hex()
        if trash_id in listed:
            raise TeamError('已移除项目标识发生冲突，请重试。')
        # Rename the whole directory on the same SFTP filesystem; no ZIP or
        # manifest is deleted. The hidden path also stays invisible to old apps.
        source, hidden = 'projects/' + project, 'projects/' + trash_id
        self.remote.rename(source, hidden)
        _, moved = self._history(project, trash_id)
        if sorted(rev for tips in moved.values() for rev in tips) != expected:
            # A publish may have finished just before the rename. Preserve all
            # moved history and undo the operation when the original name is free.
            try:
                self.project_restore(trash_id)
            except ConnectionError:
                raise
            except TeamError:
                raise TeamError('移除时检测到新版本且无法原位还原；全部版本仍在“已移除项目”，请刷新后查看。') from None
            raise TeamError('移除时检测到新版本，已还原项目；请刷新后重试。')
        return {'project': project, 'trash_id': trash_id}

    def project_restore(self, trash_id):
        match = TRASH.fullmatch(trash_id) if isinstance(trash_id, str) else None
        if not match:
            raise TeamError('已移除项目标识无效。')
        project = match['project']
        listed = self.remote.list_all('projects')
        if trash_id not in listed:
            raise TeamError('已移除项目不存在，请刷新。')
        if project in listed:
            raise TeamError('已有同标识的共享项目，不能覆盖还原。')
        # OpenSSH POSIX rename also rejects a nonempty target created after the
        # listing. It can replace a concurrently created empty placeholder only.
        self.remote.rename('projects/' + trash_id, 'projects/' + project)
        return {'project': project}

    def verified_get(self, project, revision, name, expected, destination, limit):
        self.remote.get(f'projects/{project}/{revision}/{name}', destination, limit)
        if Path(destination).stat().st_size != expected['bytes'] or digest(destination, self.progress) != expected['sha256']:
            Path(destination).unlink(missing_ok=True)
            raise TeamError(name + ' 的 SHA-256 或大小不匹配，已拒绝。')

    def git_bundle(self, temp, metadata, files, parent_manifests):
        """Git holds metadata/file hashes; never the archive's large binaries."""
        exe = shutil.which('git')
        if not exe:
            raise TeamError('未找到 Git；请安装后再发布版本。')
        repo = Path(temp) / 'history.git'
        env = {k: v for k, v in os.environ.items() if not k.startswith('GIT_')}
        author = re.sub(r'[<>\r\n]', ' ', metadata['author'])
        date = str(metadata['created_at'] // 1000) + ' +0000'
        env.update(GIT_CONFIG_NOSYSTEM='1', GIT_CONFIG_GLOBAL=os.devnull,
                   GIT_AUTHOR_NAME=author, GIT_AUTHOR_EMAIL='member@csswitch.local',
                   GIT_COMMITTER_NAME='CSSwitch', GIT_COMMITTER_EMAIL='csswitch@localhost',
                   GIT_AUTHOR_DATE=date, GIT_COMMITTER_DATE=date)

        def git(*args, data=None):
            try:
                result = subprocess.run([exe, '--git-dir=' + str(repo), *args], input=data,
                                        capture_output=True, env=env, timeout=120)
            except subprocess.TimeoutExpired:
                raise TeamError('本地 Git 操作超时。') from None
            if result.returncode:
                raise TeamError('本地 Git 历史构建失败：' + result.stderr.decode(errors='replace')[-600:])
            return result.stdout.decode().strip()

        git('init', '--bare', '--template=', '--object-format=sha1', str(repo))
        parents = []
        for parent in parent_manifests:
            target = Path(temp) / (parent['revision'] + '.bundle')
            self.verified_get(metadata['project'], parent['revision'], 'history.bundle', parent['git'], target, MAX_BUNDLE)
            # A detached maintenance process could still be writing when the temporary repo is removed.
            git('-c', 'fetch.fsckObjects=true', '-c', 'protocol.file.allow=always',
                '-c', 'maintenance.auto=false', '-c', 'gc.auto=0', 'fetch', '--no-tags',
                str(target), 'refs/heads/snapshot:refs/parents/' + parent['revision'])
            commit = git('rev-parse', 'refs/parents/' + parent['revision'])
            if commit != parent['git_commit']:
                raise TeamError('父版本 Git 提交与清单不匹配。')
            parents.extend(['-p', commit])
        entries = []
        for name, value in [('files.json', files), ('revision.json', metadata)]:
            oid = git('hash-object', '-w', '--stdin', data=canonical(value))
            entries.append(f'100644 blob {oid}\t{name}\n')
        tree = git('mktree', data=''.join(entries).encode())
        commit = git('commit-tree', tree, *parents, '-m', metadata['note'])
        git('update-ref', 'refs/heads/snapshot', commit)
        branch_ref = 'refs/heads/' + branch_name(metadata.get('branch', 'main'))
        git('update-ref', branch_ref, commit)
        git('symbolic-ref', 'HEAD', branch_ref)
        bundle = Path(temp) / 'history.bundle'
        git('bundle', 'create', str(bundle), 'refs/heads/snapshot', branch_ref, 'HEAD')
        return bundle, commit

    def publish(self, project, path, title, author, note, expected_heads, branch='main', base_revision=None,
                cleanup_sha256=None):
        project = identifier(project)
        branch = branch_name(branch)
        title, author, note = label(title, '项目名称', 200), label(author, '发布人', 100), label(note, '版本说明', 2000)
        if not isinstance(expected_heads, list) or len(set(expected_heads)) != len(expected_heads) or len(expected_heads) > 32:
            raise TeamError('必须提供检查过的父版本列表。')
        for r in expected_heads:
            identifier(r, True)
        source = Path(path).expanduser()
        if not source.is_absolute() or not source.is_file() or source.is_symlink() or source.suffix.lower() not in ('.zip', '.csscience'):
            raise TeamError('请选择本机已有的 ZIP 会话包绝对路径。')
        if not 0 < source.stat().st_size <= MAX_PACKAGE:
            raise TeamError('会话包为空或超过 20 GiB。')
        self.remote.initialize()
        self.remote.mkdir('projects/' + project)
        existing, branches = self.history(project)
        if branches.get(branch, []) != sorted(expected_heads):
            raise TeamError('团队版本已更新，请刷新后比较；本次没有覆盖远端版本。')
        if base_revision is not None:
            identifier(base_revision, True)
            if branch in branches or base_revision not in {m['revision'] for m in existing}:
                raise TeamError('新分支的起始版本无效，或分支已存在；请刷新后选择。')
        elif existing and branch not in branches:
            raise TeamError('创建分支必须选择起始版本。')
        parent_ids = [base_revision] if base_revision else sorted(expected_heads)
        revision = 'r-' + uuid.uuid4().hex
        with tempfile.TemporaryDirectory(dir=self.cache) as temp:
            temp = Path(temp)
            package = temp / 'package.zip'
            self.progress('复制并校验本机会话包…')
            before = source.stat()
            # A copy-on-write snapshot isolates validation/upload from edits to the
            # original without allocating a second full archive on macOS/APFS.
            cloned = clone_archive(source, package)
            if not cloned:
                package.unlink(missing_ok=True)
                if shutil.disk_usage(temp).free < before.st_size + 16 * 1024**2:
                    raise TeamError('磁盘空间不足，无法建立上传所需的隔离副本。请先释放空间；原会话包已保留。')
                transfer.copy(source, package, self.progress)
            if file_stamp(before) != file_stamp(source.lstat()):
                raise TeamError('会话包在复制期间发生变化，请重新导出后发布。')
            files = inventory(package, self.progress)
            inv = temp / 'inventory.json'
            inv.write_bytes(canonical(files))
            if inv.stat().st_size > MAX_META:
                raise TeamError('会话包文件清单过大。')
            m = {'format': 'csswitch-team-v2', 'project': project, 'revision': revision, 'branch': branch,
                 'parents': parent_ids, 'title': title, 'author': author, 'note': note,
                 'created_at': int(time.time() * 1000), 'filename': source.name,
                 'package': {'sha256': digest(package, self.progress), 'bytes': package.stat().st_size},
                 'inventory': {'sha256': digest(inv, self.progress), 'bytes': inv.stat().st_size},
                 'file_count': len(files)}
            self.progress('生成 Git 版本记录…')
            bundle, commit = self.git_bundle(temp, m, files, [p for p in existing if p['revision'] in parent_ids])
            m.update(git_commit=commit, git={'sha256': digest(bundle, self.progress), 'bytes': bundle.stat().st_size})
            validate_manifest(m, project, revision)
            manifest = temp / 'manifest.json'
            manifest.write_bytes(canonical(m))
            stage = f'projects/{project}/.upload-{revision}'
            final = f'projects/{project}/{revision}'
            # Append-only publication: parallel children remain visible as branches.
            self.remote.mkdir(stage)
            self.progress('通过 SFTP 上传会话包及版本记录…')
            for name in ('package.zip', 'inventory.json', 'history.bundle', 'manifest.json'):
                self.remote.put(temp / name, stage + '/' + name)
            self.progress('发布版本目录…')
            try:
                self.remote.rename(stage, final)
            except TeamError:
                # Connection loss after rename is ambiguous; confirm rather than republish.
                if self.json_remote(final + '/manifest.json') != m:
                    raise
            self.remember(project, [revision])
            state = self.state()
            state['author'] = author
            write_json(self.cache / 'state.json', state)
            removed = False
            if cleanup_sha256 is not None:
                try:
                    if (source.parent == self.archive_dir and source.resolve(strict=True) == source
                            and re.fullmatch(r'project-[a-f0-9]{32}\.zip', source.name)
                            and cleanup_sha256 == m['package']['sha256']
                            and file_stamp(source.lstat()) == file_stamp(before)):
                        source.unlink()
                        removed = True
                except OSError:
                    pass  # The remote publish succeeded; cleanup is best effort.
            return {'manifest': m, 'remote_path': self.remote.remote(final),
                    'local_archive_removed': removed,
                    'message': '已发布。并发发布会保留为分支，请刷新检查。'}

    def selected(self, project, revision):
        project, revision = identifier(project), identifier(revision, True)
        return validate_manifest(self.json_remote(f'projects/{project}/{revision}/manifest.json'), project, revision)

    def download(self, project, revision):
        m = self.selected(project, revision)
        folder = self.cache / 'downloads' / project / revision
        folder.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.progress('通过 SFTP 下载并校验会话包…')
        with tempfile.TemporaryDirectory(dir=self.cache) as temp:
            for name, field, maximum in [('package.zip', 'package', MAX_PACKAGE), ('inventory.json', 'inventory', MAX_META), ('history.bundle', 'git', MAX_BUNDLE)]:
                target = Path(temp) / name
                self.verified_get(project, revision, name, m[field], target, maximum)
            # A downloaded archive is stored, never automatically extracted or executed.
            for name in ('package.zip', 'inventory.json', 'history.bundle'):
                os.replace(Path(temp) / name, folder / name)
            write_json(folder / 'manifest.json', m)
        known = self.state().get('known', {}).get(project, [])
        self.remember(project, list(set(known + [revision])))
        return {'path': str(folder / 'package.zip'), 'git_bundle': str(folder / 'history.bundle'),
                'sha256': m['package']['sha256'], 'message': '会话包已下载并校验，可用于后续原生导入。'}

    def inventory_metadata(self, project, revision, expected):
        # A single slot per server bounds persistent storage. A fresh, validated
        # remote manifest is authoritative even for a cache hit on a later page.
        cached = self.cache / 'last-inventory.json'
        if not cached.is_symlink() and cached.is_file():
            with cached.open('rb') as f:
                data = f.read(expected['bytes'] + 1)
            if len(data) == expected['bytes'] and hashlib.sha256(data).hexdigest() == expected['sha256']:
                return json.loads(data)
        with tempfile.TemporaryDirectory(dir=self.cache) as temp:
            path = Path(temp) / 'inventory.json'
            self.verified_get(project, revision, 'inventory.json', expected, path, MAX_META)
            value = self.read_metadata(path)
            os.chmod(path, 0o600)
            os.replace(path, cached)
            return value

    def read_inventory(self, project, revision):
        manifest = self.selected(project, revision)
        value = self.inventory_metadata(project, revision, manifest['inventory'])
        if not isinstance(value, list) or len(value) > MAX_FILES:
            raise TeamError('文件清单格式无效。')
        result = {}
        for entry in value:
            if (not isinstance(entry, dict) or not isinstance(entry.get('path'), str) or not entry['path'] or
                    entry['path'] in result or not isinstance(entry.get('sha256'), str) or
                    not HASH.fullmatch(entry['sha256']) or type(entry.get('bytes')) is not int or
                    not 0 <= entry['bytes'] <= MAX_EXPANDED):
                raise TeamError('文件清单含无效或重复条目。')
            result[entry['path']] = entry
        return result

    def files(self, project, revision, query='', offset=0, directory=''):
        if not isinstance(query, str) or len(query) > 1024 or type(offset) is not int or offset < 0:
            raise TeamError('文件搜索词或分页偏移无效。')
        if not isinstance(directory, str) or (directory and (
                any(part in ('', '.', '..') for part in directory.split('/')) or '\\' in directory or
                ':' in directory or any(ord(c) < 32 for c in directory))):
            raise TeamError('文件清单目录格式无效。')
        prefix = directory + '/' if directory else ''
        query = query.casefold()
        rows = {}
        for path, entry in self.read_inventory(project, revision).items():
            if not path.startswith(prefix):
                continue
            child, separator, _ = path[len(prefix):].partition('/')
            if not query and separator:
                rows['dir', prefix + child] = 0
            elif not query or query in path.casefold():
                rows['file', path] = entry['bytes']
        keys = sorted(rows)[offset:offset+100]
        return {'files': [{'kind': kind, 'path': path, 'bytes': rows[kind, path]} for kind, path in keys],
                'total': len(rows), 'offset': offset}

    def compare(self, project, before, after):
        old = self.read_inventory(project, before) if before else {}
        new = self.read_inventory(project, after) if after else {}
        changes = [{'path': p, 'change': 'added' if p not in old else 'removed' if p not in new else 'modified',
                    'before_bytes': old.get(p, {}).get('bytes'), 'after_bytes': new.get(p, {}).get('bytes')}
                   for p in sorted(old.keys() | new.keys()) if old.get(p) != new.get(p)]
        return {'changes': changes[:2000], 'total': len(changes), 'truncated': len(changes) > 2000}

    def run(self, operation, params):
        if operation == 'check':
            return self.check()
        if operation == 'publish':
            return self.publish(params.get('project'), params.get('path', ''), params.get('title'),
                                params.get('author'), params.get('note'), params.get('expected_heads'),
                                params.get('branch', 'main'), params.get('base_revision'), params.get('cleanup_sha256'))
        if operation == 'download':
            return self.download(params.get('project'), params.get('revision'))
        if operation == 'files':
            return self.files(params.get('project'), params.get('revision'), params.get('query', ''),
                              params.get('offset', 0), params.get('directory', ''))
        if operation == 'compare':
            return self.compare(params.get('project'), params.get('before'), params.get('after'))
        if operation == 'project_trash':
            return self.project_trash(params.get('project'), params.get('expected_heads'))
        if operation == 'project_restore':
            return self.project_restore(params.get('trash_id'))
        raise TeamError('未知团队会话操作。')


class TeamConnection:
    """Persist settings and validation history; gate transfers to this app lifetime.

    This is a local connection latch, not a long-lived SSH socket. Every transfer
    authenticates again with OpenSSH. The native bridge owns the session ID.
    """
    def __init__(self, cache, session, progress=None, transport_factory=None):
        self.cache = Path(cache)
        self.path = self.cache / 'connection.json'
        self.session = session
        self.progress = progress or (lambda message: None)
        self.transport_factory = transport_factory or (lambda config: SFTP(config=config, progress=self.progress))

    def record(self):
        return json.loads(self.path.read_text()) if self.path.exists() else {}

    def status(self):
        record = self.record()
        connected = bool(self.session and record.get('session') == self.session and record.get('connected'))
        config = connection_config(record.get('config', {}))
        configured = bool(config['hostname'] and config['remote_root'])
        return {'config': config, 'configured': configured, 'connected': configured and connected,
                'last_connected_at': record.get('last_connected_at'),
                'error': record.get('error', '') if record.get('session') == self.session else '',
                'status': 'connected' if connected else 'error' if record.get('error') and record.get('session') == self.session
                          else 'unverified' if record.get('connected') else 'disconnected'}

    def save(self, config):
        config = connection_config(config)
        old = self.record()
        record = {'config': config, 'connected': False, 'session': self.session, 'error': ''}
        if old.get('config') == config:
            record['last_connected_at'] = old.get('last_connected_at')
        write_json(self.path, record)
        return self.status()

    def disconnect(self, error=''):
        record = self.record()
        record.update(connected=False, session=self.session, error=error)
        write_json(self.path, record)
        return self.status()

    def connect(self, params):
        if not self.session:
            raise TeamError('缺少当前应用连接标识，请重启应用。')
        if 'config' in params:
            self.save(params['config'])
        status = self.status()
        if not status['configured']:
            raise TeamError('请先填写并保存服务器信息。')
        self.disconnect()
        config = status['config']
        target = config['hostname']
        if config['port']:
            target += ':' + config['port']
        self.progress(f'正在验证 {target} SFTP 登录与共享目录访问权限…')
        try:
            self.transport_factory(status['config']).verify()
        except Exception as exc:
            self.disconnect(str(exc))
            raise
        record = self.record()
        record.update(connected=True, last_connected_at=int(time.time() * 1000), session=self.session, error='')
        write_json(self.path, record)
        return self.status()

    def run(self, operation, params):
        if operation == 'connection_status':
            return self.status()
        if operation == 'connection_save':
            return self.save(params.get('config'))
        if operation == 'connection_connect':
            return self.connect(params)
        if operation == 'connection_disconnect':
            return self.disconnect()
        if operation not in ('check', 'publish', 'download', 'compare', 'files', 'project_trash',
                             'project_restore', 'cache_prune'):
            raise TeamError('未知团队会话操作。')
        status = self.status()
        # Isolate downloads and acknowledgements for each connection configuration.
        identity = hashlib.sha256(canonical(status['config'])).hexdigest()
        server_cache = self.cache / 'servers' / identity
        if operation == 'cache_prune':
            if not status['configured']:
                raise TeamError('请先保存服务器信息，才能确定要清理的本机缓存。')
            spec = importlib.util.spec_from_file_location('science_team_cache', Path(__file__).with_name('science_team_cache.py'))
            cache = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(cache)
            return cache.prune_downloads(server_cache, params.get('project'))
        if not status['connected']:
            raise TeamError('请先连接服务器并验证登录，才能访问团队会话目录。')
        store = TeamStore(server_cache, self.transport_factory(status['config']), self.progress,
                          archive_dir=self.cache.parent / 'science-archives')
        try:
            return store.run(operation, params)
        except ConnectionError as exc:
            self.disconnect(str(exc))
            raise


def main():
    try:
        os.umask(0o077)
        req = json.load(sys.stdin)
        last_progress = [0.0, None]
        def progress(message):
            if isinstance(message, dict) and not message.get('log_only'):
                now = time.monotonic()
                if message.get('phase') == last_progress[1] and now - last_progress[0] < .2:
                    return
                last_progress[:] = [now, message.get('phase')]
            print(json.dumps({'progress': message}, ensure_ascii=False), flush=True)
        cache = Path(req['config']) / 'team-library'
        with contextlib.ExitStack():
            if req['operation'].startswith('archive_'):
                import importlib.util
                spec = importlib.util.spec_from_file_location('science_archive', Path(__file__).with_name('science_archive.py'))
                archive = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(archive)
                store = archive.ArchiveManager(req['config'], progress=progress)
            else:
                store = TeamConnection(cache, req.get('session', ''), progress=progress)
            value = store.run(req['operation'], req.get('params') or {})
        print(json.dumps({'ok': True, 'value': value}, ensure_ascii=False), flush=True)
    except Exception as exc:
        print(json.dumps({'ok': False, 'message': str(exc)}, ensure_ascii=False), flush=True)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
