import importlib.util
import json
from pathlib import Path
import shutil
import sqlite3
import tempfile
import unittest
from unittest.mock import patch
import zipfile

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location('archive_probe', ROOT/'scripts/probe-science-archive.py')
probe = importlib.util.module_from_spec(spec); spec.loader.exec_module(probe)
a = probe.a


class ArchiveTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.baseline = self.root/'before.db'
        with a.closing(sqlite3.connect(self.baseline)) as db, db:
            db.executescript((ROOT/'scripts/tests/fixtures/science-schema-0.1.73.sql').read_text())
        self.source, self.pid = probe.fixture(self.baseline, self.root/'source')
        self.package = self.root/'project.zip'

    def export(self):
        return a.export_project(self.source, self.pid, self.package)

    def prepare(self):
        self.work = self.root/'work'; self.work.mkdir()
        self.target = self.root/'target'; self.target.mkdir()
        a.snapshot(self.baseline, self.target/'operon-cli.db')
        self.prepared = a.prepare(self.package, self.baseline, self.target, self.work)
        return self.prepared

    def rewrite(self, change):
        with zipfile.ZipFile(self.package) as z:
            files = {n:z.read(n) for n in z.namelist()}
        change(files)
        with zipfile.ZipFile(self.package,'w') as z:
            for n,b in files.items(): z.writestr(n,b)

    def test_export_needs_no_second_database_and_explains_low_disk_space(self):
        free = shutil.disk_usage(self.root)._replace(free=0)
        with patch.object(a, 'snapshot', side_effect=AssertionError('unnecessary snapshot')), \
                patch.object(a.shutil, 'disk_usage', return_value=free):
            with self.assertRaisesRegex(a.ArchiveError, '目标磁盘可用'):
                self.export()
        self.assertFalse(self.package.exists())
        with patch.object(a, 'snapshot', side_effect=AssertionError('unnecessary snapshot')):
            result = self.export()
        self.assertEqual(result['sha256'], a.sha(self.package))
        self.assertGreater(result['files'], 0)

    def test_full_history_and_images_roundtrip(self):
        result = self.export()
        self.assertEqual(result['counts']['frames'],3)
        self.assertEqual(result['counts']['artifact_versions'],2)
        self.assertEqual(result['counts']['frame_messages'],5)
        self.assertEqual(result['counts']['frame_branch_archives'],1)
        p = self.prepare()
        self.assertEqual(p['images_embedded'],2)
        self.assertNotEqual(p['project'],self.pid)
        with a.closing(a.connect(Path(p['source'])/'operon-cli.db')) as db:
            messages = [json.loads(r[0]) for r in db.execute('SELECT msg_json FROM frame_messages')]
            self.assertTrue(any(len(json.dumps(m))>60000 for m in messages))
            self.assertIn('base64',json.dumps(messages))
            self.assertNotIn('_disk_ref',json.dumps(messages))
        report=a.verify(p,self.baseline,Path(p['source'])/'operon-cli.db',Path(p['source']))
        self.assertTrue(report['passed'])
        self.assertEqual(report['main_sessions'],1)
        self.assertEqual(report['files'],3)
        self.assertEqual(report['cell_image_files'],1)
        self.assertTrue(any(rel.startswith('tool-results/') and '/images/' in rel for rel in p['files']))

    def test_hash_only_images_are_exported_and_remain_at_native_endpoint_paths(self):
        with a.closing(sqlite3.connect(self.source)) as db, db:
            for fid,idx,raw in db.execute('SELECT frame_id,idx,msg_json FROM frame_messages').fetchall():
                obj=json.loads(raw)
                if '_cell_images' in obj:
                    obj['content']=[{'type':'text','text':'hash-only image reference'}]
                    db.execute('UPDATE frame_messages SET msg_json=? WHERE frame_id=? AND idx=?',[json.dumps(obj),fid,idx])
            db.execute('DELETE FROM frame_branch_archives')
        self.export();p=self.prepare()
        self.assertEqual(len(p['files']),3)
        with a.closing(a.connect(Path(p['source'])/'operon-cli.db')) as db:
            refs=a.cell_image_refs({table:a.rows(db,table) for table in ('frames','frame_messages','frame_branch_archives')})
        self.assertEqual(len(refs),1)
        for rel,digest in refs:
            self.assertEqual(a.sha(Path(p['source'])/rel),digest)

    def test_old_package_missing_hash_image_requires_reexport(self):
        self.export()
        def remove_image(files):
            m=json.loads(files['manifest.json'])
            item=next(f for f in m['files'] if '/images/' in f['relative'])
            files.pop(item['member']);m['files'].remove(item);m['checksums'].pop(item['member'])
            # Remove disk refs so the remaining hash association is the only requirement.
            for table in ('frame_messages','frame_branch_archives'):
                key='records/'+table+'.json';records=json.loads(files[key])
                for row in records:
                    col='msg_json' if table=='frame_messages' else 'payload'
                    obj=json.loads(row[col]);messages=[obj] if table=='frame_messages' else obj
                    for msg in messages:
                        if '_cell_images' in msg:msg['content']='image association'
                    row[col]=json.dumps(obj)
                files[key]=a.encoded(records)
                m['checksums'][key]={'sha256':a.hashlib.sha256(files[key]).hexdigest(),'bytes':len(files[key])}
            files['manifest.json']=a.encoded(m)
        self.rewrite(remove_image)
        with self.assertRaisesRegex(a.ArchiveError,'重新导出'):
            self.prepare()

    def test_excludes_other_projects_and_private_tables(self):
        with a.closing(sqlite3.connect(self.source)) as db, db:
            db.execute("INSERT INTO projects(id,name,created_at,updated_at) VALUES ('proj_other','PRIVATE',1,1)")
            db.execute("INSERT INTO frames(id,agent_name,status,created_at,updated_at,conversation_type,project_id) VALUES ('other','OPERON','completed',1,1,'conversation','proj_other')")
            db.execute("INSERT INTO frame_messages(frame_id,idx,msg_json) VALUES ('other',0,'PRIVATE')")
        self.export()
        with zipfile.ZipFile(self.package) as z:
            m=json.loads(z.read('manifest.json'))
            self.assertNotIn('oauth_tokens',m['counts'])
            self.assertNotIn('anthropic_api_keys',m['counts'])
            self.assertNotIn('PRIVATE',z.read('records/projects.json').decode())
            self.assertEqual(m['counts']['frame_messages'],5)

    def test_inline_frame_state_is_verified_against_immutable_expectation(self):
        with a.closing(sqlite3.connect(self.source)) as db, db:
            db.execute('UPDATE frames SET input_data=?', ['{"request":"preserve"}'])
        self.export(); p=self.prepare()
        source=Path(p['source'])/'operon-cli.db'
        with a.closing(sqlite3.connect(source)) as db, db:
            db.execute('UPDATE frames SET input_data=?', ['{"request":"changed"}'])
        with self.assertRaisesRegex(a.ArchiveError,'内联会话状态不一致'):
            a.verify(p,self.baseline,source,Path(p['source']))

    def test_missing_artifact_rejects_incomplete_export(self):
        next((self.source.parent/'artifacts').rglob('*.txt')).unlink()
        with self.assertRaisesRegex(a.ArchiveError,'缺失'): self.export()
        self.assertFalse(self.package.exists())

    def strip_native_images(self, source, corrupt=False):
        with a.closing(sqlite3.connect(source)) as db, db:
            for fid, idx, raw in db.execute('SELECT frame_id,idx,msg_json FROM frame_messages').fetchall():
                obj = json.loads(raw)
                if obj.pop('_cell_images', None) is not None:
                    db.execute('UPDATE frame_messages SET msg_json=? WHERE frame_id=? AND idx=?', [json.dumps(obj),fid,idx])
            for fid, branch, raw in db.execute('SELECT frame_id,branch_id,payload FROM frame_branch_archives').fetchall():
                obj = json.loads(raw)
                for msg in obj:
                    msg.pop('_cell_images', None)
                if corrupt:
                    obj[0]['content'] = 'unexpected changed text'
                db.execute('UPDATE frame_branch_archives SET payload=? WHERE frame_id=? AND branch_id=?', [json.dumps(obj),fid,branch])

    def test_restores_native_dropped_image_associations_and_verifies_all_records(self):
        self.export(); p=self.prepare(); source=Path(p['source'])/'operon-cli.db'
        self.strip_native_images(source)
        with self.assertRaises(a.ArchiveError):
            a.verify(p,self.baseline,source,Path(p['source']))
        restored = a.restore_native_message_metadata(p, source)
        self.assertEqual(restored['images'], {'frame_messages':1,'frame_branch_archives':1})
        self.assertEqual(sum(restored['other'].values()), 0)
        self.assertTrue(a.verify(p,self.baseline,source,Path(p['source']))['passed'])
        self.assertFalse(any(n for group in a.restore_native_message_metadata(p, source).values() for n in group.values()))

    def test_restores_native_metadata_with_and_without_image_associations(self):
        fields = {'_ts': 123, '_intent_id': 'synthetic-intent', '_persisted_spills': {'number': 1}}
        with a.closing(sqlite3.connect(self.source)) as db, db:
            for frame, idx, raw in db.execute('SELECT frame_id,idx,msg_json FROM frame_messages').fetchall():
                msg = json.loads(raw)
                msg.update(fields)
                db.execute('UPDATE frame_messages SET msg_json=? WHERE frame_id=? AND idx=?',
                           [json.dumps(msg), frame, idx])
        self.export(); p = self.prepare(); source = Path(p['source'])/'operon-cli.db'
        self.strip_native_images(source)
        with a.closing(sqlite3.connect(source)) as db, db:
            for frame, idx, raw in db.execute('SELECT frame_id,idx,msg_json FROM frame_messages').fetchall():
                msg = json.loads(raw)
                for key in fields:
                    del msg[key]
                db.execute('UPDATE frame_messages SET msg_json=? WHERE frame_id=? AND idx=?',
                           [json.dumps(msg), frame, idx])
        report = a.restore_native_message_metadata(p, source)
        self.assertEqual(report['images']['frame_messages'], 1)
        self.assertEqual(report['other']['frame_messages'], 5 * len(fields))
        self.assertTrue(a.verify(p, self.baseline, source, Path(p['source']))['passed'])

    def test_changed_metadata_is_not_overwritten_to_allow_image_repair(self):
        with a.closing(sqlite3.connect(self.source)) as db, db:
            for frame, idx, raw in db.execute('SELECT frame_id,idx,msg_json FROM frame_messages').fetchall():
                msg = json.loads(raw)
                if '_cell_images' in msg:
                    msg['_ts'] = 999
                    db.execute('UPDATE frame_messages SET msg_json=? WHERE frame_id=? AND idx=?',
                               [json.dumps(msg), frame, idx])
        self.export(); p = self.prepare(); source = Path(p['source'])/'operon-cli.db'
        self.strip_native_images(source)
        with a.closing(sqlite3.connect(source)) as db, db:
            for frame, idx, raw in db.execute('SELECT frame_id,idx,msg_json FROM frame_messages').fetchall():
                msg = json.loads(raw)
                if msg.get('_ts') == 999:
                    msg['_ts'] = 1000
                    db.execute('UPDATE frame_messages SET msg_json=? WHERE frame_id=? AND idx=?',
                               [json.dumps(msg), frame, idx])
        with self.assertRaisesRegex(a.ArchiveError, '未恢复消息元数据'):
            a.restore_native_message_metadata(p, source)

    def test_image_restoration_rejects_other_changes_and_rolls_back(self):
        self.export(); p=self.prepare(); source=Path(p['source'])/'operon-cli.db'
        self.strip_native_images(source,corrupt=True)
        with a.closing(a.connect(source)) as db:
            before=list(db.execute('SELECT msg_json FROM frame_messages'))
            before=[r[0] for r in before]
        with self.assertRaisesRegex(a.ArchiveError,'原生导入内容不一致'):
            a.restore_native_message_metadata(p,source)
        with a.closing(a.connect(source)) as db:
            self.assertEqual(before,[r[0] for r in db.execute('SELECT msg_json FROM frame_messages')])

    def test_existing_image_metadata_is_never_overwritten_to_pass_verification(self):
        self.export(); p=self.prepare(); source=Path(p['source'])/'operon-cli.db'
        with a.closing(sqlite3.connect(source)) as db, db:
            fid,branch,raw=db.execute('SELECT frame_id,branch_id,payload FROM frame_branch_archives').fetchone()
            obj=json.loads(raw);obj[2]['_cell_images']={'changed':[]}
            db.execute('UPDATE frame_branch_archives SET payload=? WHERE frame_id=? AND branch_id=?',[json.dumps(obj),fid,branch])
        self.assertFalse(any(n for group in a.restore_native_message_metadata(p, source).values() for n in group.values()))
        with self.assertRaisesRegex(a.ArchiveError,'历史分支内容不一致'):
            a.verify(p,self.baseline,source,Path(p['source']))

    def test_future_failed_trial_discards_only_generated_copies_without_journal(self):
        manager = object.__new__(a.ArchiveManager)
        manager.cache = self.root / 'archive-cache'
        work = manager.cache / ('import-' + 'a'*32)
        work.mkdir(parents=True)
        for name in ('package.zip', 'before.db', 'expected.db', 'failure.json', 'native-import.log', 'prepared.json'):
            (work/name).write_text('test file')
        (work/'trial').mkdir()
        (work/'trial'/'isolated.db').write_text('trial DB')
        outside = self.root/'original.zip'
        outside.write_text('not staging')
        (work/'source').symlink_to(outside)
        (work/'operation.json').write_text('damaged but must retain')
        manager.discard_uninstalled_trial(work)
        self.assertTrue((work/'package.zip').exists())
        self.assertTrue((work/'before.db').exists())
        self.assertTrue((work/'trial'/'isolated.db').exists())
        (work/'operation.json').unlink()
        manager.discard_uninstalled_trial(work)
        self.assertEqual({p.name for p in work.iterdir()}, {'failure.json', 'native-import.log', 'prepared.json', 'source'})
        self.assertEqual(outside.read_text(), 'not staging')

    def test_hash_mismatch_rejected(self):
        self.export()
        self.rewrite(lambda files: files.__setitem__('records/frames.json',b'[]'))
        with self.assertRaisesRegex(a.ArchiveError,'校验失败'): self.prepare()

    def test_path_traversal_rejected(self):
        self.export()
        self.rewrite(lambda files: files.__setitem__('../escape',b'x'))
        with self.assertRaisesRegex(a.ArchiveError,'不安全'): self.prepare()
        self.assertFalse((self.root/'escape').exists())

    def test_duplicate_file_mapping_rejected(self):
        self.export()
        def change(files):
            m=json.loads(files['manifest.json']);m['files'].append(m['files'][0]);files['manifest.json']=a.encoded(m)
        self.rewrite(change)
        with self.assertRaisesRegex(a.ArchiveError,'映射重复'): self.prepare()

    def test_schema_mismatch_rejected(self):
        self.export()
        def change(files):
            m=json.loads(files['manifest.json']);m['schema']='0'*64;files['manifest.json']=a.encoded(m)
        self.rewrite(change)
        with self.assertRaisesRegex(a.ArchiveError,'数据结构不同'): self.prepare()

    def test_repeat_package_identity_and_no_original_changes(self):
        self.export();original=a.sha(self.baseline);p=self.prepare()
        self.assertEqual(original,a.sha(self.baseline))
        with a.closing(sqlite3.connect(self.baseline)) as db, db:
            db.execute('INSERT INTO projects(id,name,created_at,updated_at) VALUES (?,?,1,1)',(p['project'],'already'))
        work=self.root/'repeat';work.mkdir()
        with self.assertRaisesRegex(a.ArchiveError,'已导入'): a.prepare(self.package,self.baseline,self.target,work)

    def install_setup(self):
        self.export();p=self.prepare()
        shutil.copytree(p['source'],self.work/'trial')
        manager=a.ArchiveManager.__new__(a.ArchiveManager)
        manager.progress=lambda _:None;manager.assert_stopped=lambda _:None
        report=a.verify(p,self.baseline,self.work/'trial/operon-cli.db',self.work/'trial')
        return manager,p,report

    def test_install_preserves_backup_and_validates_destination(self):
        manager,p,report=self.install_setup()
        before=a.sha(self.baseline)
        result=manager.install(p,self.baseline,self.work,self.target,report)
        self.assertEqual(result['mode'],'import')
        self.assertEqual(a.sha(self.baseline),before)
        self.assertEqual(json.loads((self.work/'operation.json').read_bytes())['phase'],'complete')
        self.assertTrue(a.verify(p,self.baseline,self.target/'operon-cli.db',self.target)['passed'])

    def test_install_rolls_back_database_and_own_files(self):
        manager,p,report=self.install_setup()
        with patch.object(a,'verify',side_effect=a.ArchiveError('injected verification failure')):
            with self.assertRaisesRegex(a.ArchiveError,'injected'):
                manager.install(p,self.baseline,self.work,self.target,report)
        self.assertEqual(a.sha(self.baseline),a.sha(self.target/'operon-cli.db'))
        self.assertFalse((self.target/'artifacts'/p['project']).exists())
        self.assertEqual(json.loads((self.work/'operation.json').read_bytes())['phase'],'rolled_back')

    def test_changed_baseline_rejects_install(self):
        manager,p,report=self.install_setup()
        with a.closing(sqlite3.connect(self.target/'operon-cli.db')) as db, db:
            db.execute("INSERT INTO projects(id,name,created_at,updated_at) VALUES ('proj_new','New live work',1,1)")
        with self.assertRaisesRegex(a.ArchiveError,'发生变化'):
            manager.install(p,self.baseline,self.work,self.target,report)
        self.assertFalse((self.target/'artifacts'/p['project']).exists())

    def test_busy_daemon_is_never_stopped(self):
        manager=a.ArchiveManager.__new__(a.ArchiveManager)
        manager.status=lambda:{'running':True,'daemon':{'active_frames':1,'active_conversations':1}}
        with patch.object(a.subprocess,'run') as run:
            with self.assertRaisesRegex(a.ArchiveError,'仍有任务'):manager.quiesce(self.root,{})
            run.assert_not_called()

    def test_token_replacement_does_not_match_partial_ids_or_paths(self):
        p=a.replacement_pattern(['proj_abc','/data/f.txt'])
        value='xproj_abc proj_abcd proj_abc /data/f.txt.bak /data/f.txt'
        self.assertEqual(p.sub('NEW',value),'xproj_abc proj_abcd NEW /data/f.txt.bak NEW')


if __name__=='__main__': unittest.main()
