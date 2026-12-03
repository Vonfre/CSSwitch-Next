"""Project-scoped Science archives and verified native import (macOS 0.1.73).

Packages contain data, never executable database schema. Imports are rebuilt using
the local schema and first passed through Science's importer in an isolated copy.
"""
import base64
import errno
from contextlib import closing, contextmanager
import hashlib
import importlib.util
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import signal
import sqlite3
import stat
import subprocess
import sys
import tempfile
import time
import uuid
import zipfile

FORMAT = 'csswitch-science-project-v1'
TABLES = set('projects frames frame_messages frame_blobs frame_branch_archives frame_system_prompts '
             'artifacts artifact_versions artifact_dependencies artifact_folders execution_log host_call_log '
             'cell_source_log events notifications notes annotations transcript_annotations compaction_archives '
             'queued_user_messages memories memory_categories content_snapshots system_prompt_bodies '
             'verification_checks session_claims frame_read_cursors session_seen_marks session_use_cases '
             'routine_schedules safety_feedback'.split())
FRAME_COLUMNS = {'frame_id', 'root_frame_id', 'sender_frame_id', 'recipient_frame_id', 'target_frame_id', 'subject_frame_id'}
BODY_TABLES = {'content_snapshots', 'system_prompt_bodies'}
RUNTIME_TABLES = {'compute_usage', 'session_concurrency', 'frame_backfill_poison', 'skill_license_assents', 'user_agents'}
JSON_COLUMNS = {'msg_json', 'body', 'payload', 'input_data', 'output_data', 'context_data', 'lineage_messages',
                'dependency_mappings', 'environment_snapshot', 'annotations', 'cell_sources', 'mentioned_artifact_ids',
                'data_inline', 'args_json', 'evidence', 'last_results', 'agent_rename_history', 'files_written', 'files_read'}
UUID_PATTERN = re.compile(r'\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b')
HASH_PATTERN = re.compile(r'\b[0-9a-f]{64}\b')
ID = re.compile(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,127}\Z')
LIMIT = 100 * 1024**3


class ArchiveError(ValueError):
    pass


def module(name):
    spec = importlib.util.spec_from_file_location(name.replace('-', '_'), Path(__file__).with_name(name + '.py'))
    result = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(result)
    return result


transfer = module('science_progress')


def q(value):
    return '"' + value.replace('"', '""') + '"'


def encoded(value):
    return (json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':')) + '\n').encode()


def sha(path, progress=None):
    return transfer.digest(path, progress, '校验 SHA-256：' + Path(path).name)


def save(path, value):
    path = Path(path)
    temp = path.with_suffix('.tmp')
    temp.write_bytes(encoded(value))
    os.chmod(temp, 0o600)
    os.replace(temp, path)


def connect(path):
    db = sqlite3.connect(Path(path).resolve().as_uri() + '?mode=ro', uri=True, timeout=5)
    db.row_factory = sqlite3.Row
    return db


def snapshot(source, destination):
    with closing(connect(source)) as src, closing(sqlite3.connect(destination)) as dst:
        src.backup(dst)
        if dst.execute('PRAGMA quick_check').fetchone()[0] != 'ok':
            raise ArchiveError('数据库快照校验失败。')


def clone(source, destination):
    source, destination = Path(source), Path(destination)
    destination.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    if sys.platform == 'darwin':
        if subprocess.run(['/bin/cp', '-c', str(source), str(destination)], capture_output=True).returncode == 0:
            return
    shutil.copyfile(source, destination)


def schema(db):
    return {r['name']: [list(c) for c in db.execute('PRAGMA table_info(' + q(r['name']) + ')')]
            for r in db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")}


def fingerprint(layout):
    return hashlib.sha256(encoded({t: layout[t] for t in sorted(TABLES & layout.keys())})).hexdigest()


def rows(db, table, where='1', args=()):
    return [dict(r) for r in db.execute('SELECT * FROM ' + q(table) + ' WHERE ' + where, args)]


def in_rows(db, table, column, values):
    result = []
    values = sorted(set(v for v in values if v is not None))
    for i in range(0, len(values), 500):
        batch = values[i:i+500]
        result.extend(rows(db, table, q(column) + ' IN (' + ','.join('?' for _ in batch) + ')', batch))
    return result


def collect(db, project):
    layout = schema(db)
    if not {'projects', 'frames', 'frame_messages'} <= layout.keys():
        raise ArchiveError('当前数据库没有受支持的 Science 会话结构。')
    project_rows = rows(db, 'projects', 'id=?', [project])
    if len(project_rows) != 1:
        raise ArchiveError('项目不存在。')
    data = {t: [] for t in TABLES & layout.keys()}
    data['projects'] = project_rows
    data['frames'] = rows(db, 'frames', 'project_id=?', [project])
    fids = {r['id'] for r in data['frames']}
    if not fids:
        raise ArchiveError('项目没有会话。')
    for table in sorted(data.keys() - {'projects', 'frames', 'artifacts', 'artifact_versions', 'artifact_dependencies',
                                      'host_call_log', 'content_snapshots', 'system_prompt_bodies', 'memory_categories'}):
        cols = {c[1] for c in layout[table]}
        selected = []
        if 'project_id' in cols:
            selected.extend(rows(db, table, 'project_id=?', [project]))
        if 'subject_project_id' in cols:
            selected.extend(rows(db, table, 'subject_project_id=?', [project]))
        for col in sorted(FRAME_COLUMNS & cols):
            selected.extend(in_rows(db, table, col, fids))
        keys = [c[1] for c in layout[table] if c[5]]
        data[table] = list({tuple(r[k] for k in keys): r for r in selected}.values())
    # Unexpected project-scoped history is not silently discarded on new schemas.
    for table in layout.keys() - TABLES - RUNTIME_TABLES:
        cols = {c[1] for c in layout[table]}
        if cols & {'frame_id', 'root_frame_id', 'project_id'}:
            for col in cols & {'frame_id', 'root_frame_id', 'project_id'}:
                values = [project] if col == 'project_id' else fids
                if in_rows(db, table, col, values):
                    raise ArchiveError('新版本包含尚未适配的项目表：' + table)
    if 'host_call_log' in data:
        data['host_call_log'] = in_rows(db, 'host_call_log', 'execution_log_id', [r['id'] for r in data.get('execution_log', [])])
    # Resolve artifact references in messages/context as well as dependency edges.
    refs = set()
    for table_rows in data.values():
        for row in table_rows:
            for value in row.values():
                if isinstance(value, str):
                    refs.update(UUID_PATTERN.findall(value))
    all_artifacts = {r['id']: r for r in rows(db, 'artifacts')} if 'artifacts' in data else {}
    all_versions = {r['id']: r for r in rows(db, 'artifact_versions')} if 'artifact_versions' in data else {}
    artifact_ids = {k for k, v in all_artifacts.items() if v['project_id'] == project} | (refs & all_artifacts.keys())
    version_ids = refs & all_versions.keys()
    dependencies = rows(db, 'artifact_dependencies') if 'artifact_dependencies' in data else []
    while True:
        before = (len(artifact_ids), len(version_ids))
        artifact_ids.update(all_versions[v]['artifact_id'] for v in version_ids if v in all_versions)
        version_ids.update(k for k, v in all_versions.items() if v['artifact_id'] in artifact_ids)
        version_ids.update(d['depends_on_version_id'] for d in dependencies if d['artifact_version_id'] in version_ids)
        artifact_ids.update(all_artifacts[a]['superseded_by_artifact_id'] for a in list(artifact_ids)
                            if all_artifacts.get(a, {}).get('superseded_by_artifact_id'))
        if before == (len(artifact_ids), len(version_ids)):
            break
    if artifact_ids - all_artifacts.keys() or version_ids - all_versions.keys():
        raise ArchiveError('附件依赖记录缺失，不能生成完整包。')
    if 'artifacts' in data:
        data['artifacts'] = [all_artifacts[k] for k in sorted(artifact_ids)]
        data['artifact_versions'] = [all_versions[k] for k in sorted(version_ids)]
        data['artifact_dependencies'] = [d for d in dependencies if d['artifact_version_id'] in version_ids]
    hashes = set()
    for table_rows in data.values():
        for row in table_rows:
            for value in row.values():
                if isinstance(value, str):
                    hashes.update(HASH_PATTERN.findall(value))
    for table in BODY_TABLES & data.keys():
        data[table] = in_rows(db, table, 'hash', hashes)
    if 'memory_categories' in data:
        data['memory_categories'] = in_rows(db, 'memory_categories', 'id', [r.get('category_id') for r in data.get('memories', [])])
    return data, layout


def objects(value):
    if isinstance(value, dict):
        yield value
        for v in value.values():
            yield from objects(v)
    elif isinstance(value, list):
        for v in value:
            yield from objects(v)


def cell_image_refs(data):
    """Native image endpoint resolves hashes under the conversation root frame."""
    frames = {r['id']: r for r in data['frames']}
    refs = set()
    for table, column in [('frame_messages', 'msg_json'), ('frame_branch_archives', 'payload')]:
        for row in data.get(table, []):
            frame = frames.get(row['frame_id'])
            if not frame:
                raise ArchiveError('图片引用的会话不存在。')
            root_id = frame.get('root_frame_id') or frame['id']
            for obj in objects(json.loads(row[column])):
                associations = obj.get('_cell_images')
                if not isinstance(associations, dict):
                    continue
                for entries in associations.values():
                    if not isinstance(entries, list):
                        raise ArchiveError('会话图片关联格式无效。')
                    for item in entries:
                        digest = item.get('sha256') if isinstance(item, dict) else None
                        if digest is None:
                            continue  # Native records can note an image that was never persisted.
                        extension = {'image/png':'png','image/jpeg':'jpg','image/gif':'gif','image/webp':'webp'}.get(item.get('content_type'))
                        if not isinstance(digest,str) or not HASH_PATTERN.fullmatch(digest) or not extension or not ID.fullmatch(root_id):
                            raise ArchiveError('会话图片关联格式无效。')
                        refs.add(('tool-results/' + root_id + '/images/' + digest + '.' + extension, digest))
    return sorted(refs)


def managed_path(root, value, required=False):
    root = Path(root).resolve()
    raw = Path(value)
    candidates = [raw] if raw.is_absolute() else [root / raw, root / 'artifacts' / raw]
    for candidate in candidates:
        try:
            rel = candidate.resolve().relative_to(root)
        except ValueError:
            continue
        if not rel.parts or rel.parts[0] not in {'artifacts', 'tool-results', 'compaction-history'}:
            continue
        if candidate.is_file() and not candidate.is_symlink():
            return candidate.resolve()
    if required:
        raise ArchiveError('必需附件/图片不在可导出的 Science 文件目录中或已缺失：' + str(value)[:200])
    return None


def export_project(dbpath, project, output, progress=lambda _: None):
    """Export a whole project with full raw rows and managed file dependencies."""
    dbpath, output = Path(dbpath).resolve(), Path(output)
    if output.exists():
        raise ArchiveError('导出目标已存在。')
    output.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    root = dbpath.parent
    progress('在只读事务中读取一致的项目记录…')
    with tempfile.TemporaryDirectory(dir=output.parent) as temp:
        # Pin one SQLite snapshot only while collecting rows, not while hashing or
        # compressing attachments. No private/global database copy is needed.
        with closing(connect(dbpath)) as db:
            db.execute('BEGIN')
            if db.execute('PRAGMA quick_check').fetchone()[0] != 'ok':
                raise ArchiveError('数据库校验失败。')
            data, layout = collect(db, project)
        paths = {}
        aliases = {}
        version_paths = {}
        def add(value, required=False):
            path = managed_path(root, value, required)
            if path:
                paths[str(path)] = path
                aliases[value] = str(path)
            return path
        for version in data.get('artifact_versions', []):
            value = version['storage_path']
            path = add(str(root / 'artifacts' / value) if not Path(value).is_absolute() else value, True)
            version_paths.setdefault(str(path), []).append(version)
        for row in data.get('host_call_log', []):
            if row.get('data_ref'):
                add(row['data_ref'], True)
        for rel, digest in cell_image_refs(data):
            path = add(rel, True)
            if sha(path) != digest:
                raise ArchiveError('会话图片内容与哈希引用不一致：' + rel)
        prefix = re.escape(str(root))
        path_re = re.compile(prefix + r'/[^\s\x00"\'<>\\]+')
        for table, table_rows in data.items():
            for row in table_rows:
                for col, value in row.items():
                    if not isinstance(value, str):
                        continue
                    if col in JSON_COLUMNS:
                        try:
                            obj = json.loads(value)
                        except ValueError:
                            obj = None
                        for item in objects(obj):
                            if item.get('type') == '_disk_ref' and isinstance(item.get('path'), str):
                                add(item['path'], True)
                    for candidate in path_re.findall(value):
                        add(candidate.rstrip('.,);]'))
                    if value.startswith((str(root) + '/', 'tool-results/', 'artifacts/')):
                        add(value)
        # Compaction archives may be referenced by frame in filenames rather than JSON.
        compaction = root / 'compaction-history'
        fids = {r['id'] for r in data['frames']}
        if compaction.is_dir():
            for path in compaction.rglob('*'):
                if path.is_file() and any(fid in str(path.relative_to(compaction)) for fid in fids):
                    add(str(path), True)
        attachment_bytes = sum(p.stat().st_size for p in paths.values())
        if attachment_bytes > LIMIT:
            raise ArchiveError('项目文件超过 100 GiB。')

        def pack(package, phase):
            checksums, file_map = {}, []
            meter = transfer.Progress(progress, phase, attachment_bytes, 'archive')
            with zipfile.ZipFile(package, 'w', zipfile.ZIP_DEFLATED, compresslevel=3, allowZip64=True) as z:
                def put_bytes(name, raw):
                    z.writestr(name, raw)
                    checksums[name] = {'sha256': hashlib.sha256(raw).hexdigest(), 'bytes': len(raw)}
                for table, table_rows in sorted(data.items()):
                    put_bytes('records/' + table + '.json', encoded(table_rows))
                total = 0
                for index, (name, path) in enumerate(sorted(paths.items())):
                    before = path.stat()
                    rel = path.relative_to(root).as_posix()
                    member = 'files/' + rel
                    h, size = hashlib.sha256(), 0
                    with path.open('rb') as src, z.open(member, 'w', force_zip64=True) as dst:
                        for chunk in iter(lambda: src.read(4 * 1024**2), b''):
                            h.update(chunk); size += len(chunk); dst.write(chunk)
                            meter.update(total + size)
                    after = path.stat()
                    if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
                        raise ArchiveError('附件在导出期间发生变化，请待任务结束后重试。')
                    total += size
                    if total > LIMIT:
                        raise ArchiveError('项目文件超过 100 GiB。')
                    checksums[member] = {'sha256': h.hexdigest(), 'bytes': size}
                    for version in version_paths.get(name, []):
                        if (version.get('checksum') and version['checksum'] != h.hexdigest()) or version.get('size_bytes') != size:
                            raise ArchiveError('附件文件与数据库记录不一致，请先在 Science 修复：' + version['storage_path'])
                    file_map.append({'source': name, 'relative': rel, 'member': member,
                                     'aliases': [a for a, v in aliases.items() if v == name]})
                meter.update(total, force=True)
                manifest = {'format': FORMAT, 'project': project, 'title': data['projects'][0]['name'],
                            'schema': fingerprint(layout), 'columns': {t: [c[1] for c in layout[t]] for t in data},
                            'counts': {t: len(v) for t, v in data.items()}, 'files': file_map,
                            'checksums': checksums, 'source_root': str(root), 'created_at': int(time.time()*1000),
                            'scope': 'project history and managed files; excludes credentials, runtime environments and unrelated filesystem files'}
                z.writestr('manifest.json', encoded(manifest))
            return manifest

        reserve = 16 * 1024**2
        free = shutil.disk_usage(output.parent).free
        # Compression ratio is unknown (mixed text and already-compressed files).
        # Only when space looks tight, count the actual compressed stream without
        # writing it. Non-seekable ZIP uses data descriptors: a small overestimate.
        estimated = attachment_bytes + sum(len(encoded(records)) for records in data.values())
        if free <= reserve + estimated + estimated // 100 + 4096 * (len(paths) + len(data) + 1):
            progress('目标磁盘空间较紧，正在试算压缩大小（不会写入临时 ZIP）…')
            class SpaceProbe:
                written = 0
                def write(self, chunk):
                    self.written += len(chunk)
                    if self.written + reserve > free:
                        raise ArchiveError(f'目标磁盘可用 {free / 1024**3:.2f} GiB，无法容纳完整 ZIP 并预留 16 MiB。请释放空间后重试；不会删除已有包。')
                    return len(chunk)
                def flush(self): pass
            pack(SpaceProbe(), '试算压缩大小…')
        progress('打包完整消息、分支及全部附件版本…')
        package = Path(temp) / 'package.zip'
        try:
            manifest = pack(package, '打包项目附件…')
            os.chmod(package, 0o600)
            size, checksum = package.stat().st_size, sha(package, progress)
            os.replace(package, output)
        except OSError as exc:
            if exc.errno == errno.ENOSPC:
                raise ArchiveError('写入 ZIP 时目标磁盘空间不足，请释放空间后重试；不会删除已有包。') from exc
            raise
    return {'path': str(output), 'project': project, 'title': manifest['title'], 'counts': manifest['counts'],
            'files': len(manifest['files']), 'bytes': size, 'sha256': checksum, 'format': FORMAT}


def unpack(package, destination, progress=None):
    """Only extract declared, hashed records/files; never execute package SQL."""
    destination = Path(destination)
    destination.mkdir(mode=0o700)
    with zipfile.ZipFile(package) as z:
        infos = z.infolist()
        if len(infos) > 100000 or sum(i.file_size for i in infos) > LIMIT:
            raise ArchiveError('包文件数量或解压体积超过限制。')
        names = set()
        for i in infos:
            p = PurePosixPath(i.filename)
            if (i.filename in names or p.is_absolute() or '..' in p.parts or '\\' in i.filename or ':' in i.filename
                    or any(ord(c) < 32 or ord(c) == 127 for c in i.filename)
                    or str(p) != i.filename or stat.S_ISLNK(i.external_attr >> 16) or i.is_dir() or i.flag_bits & 1):
                raise ArchiveError('包包含不安全、重复或加密条目。')
            names.add(i.filename)
        if 'manifest.json' not in names or z.getinfo('manifest.json').file_size > 32*1024**2:
            raise ArchiveError('不是完整 Science 项目包；普通 Markdown/旧阅读包不能直接恢复。')
        manifest = json.loads(z.read('manifest.json'))
        if manifest.get('format') != FORMAT:
            raise ArchiveError('不支持此会话包格式，请用“导出完整项目”重新生成。')
        if not ID.fullmatch(manifest.get('project', '')) or not isinstance(manifest.get('title'), str):
            raise ArchiveError('项目标识无效。')
        if not isinstance(manifest.get('source_root'), str) or not Path(manifest['source_root']).is_absolute():
            raise ArchiveError('源目录标识无效。')
        checks = manifest['checksums']
        if set(checks) | {'manifest.json'} != names:
            raise ArchiveError('包文件列表与校验清单不匹配。')
        if not set(manifest['counts']) <= TABLES or set(manifest['counts']) != set(manifest['columns']):
            raise ArchiveError('会话包包含未允许的数据表。')
        allowed = {'records/' + t + '.json' for t in manifest['counts']}
        mapped_members, mapped_sources, mapped_aliases = set(), set(), set()
        for item in manifest['files']:
            member, source = item['member'], item['source']
            aliases = [source, *item.get('aliases', [])]
            if member in mapped_members or source in mapped_sources or any(not isinstance(a,str) or not a or len(a)>8192 or any(ord(c)<32 for c in a) for a in aliases):
                raise ArchiveError('文件映射重复或无效。')
            if mapped_aliases.intersection(aliases): raise ArchiveError('文件别名映射冲突。')
            mapped_members.add(member); mapped_sources.add(source); mapped_aliases.update(aliases)
        allowed.update(f['member'] for f in manifest['files'])
        if allowed != set(checks):
            raise ArchiveError('包内记录/文件映射不完整。')
        meter = transfer.Progress(progress, '解包并校验完整项目…', sum(z.getinfo(n).file_size for n in checks))
        done = 0
        for name, info in checks.items():
            if not name.startswith(('records/', 'files/artifacts/', 'files/tool-results/', 'files/compaction-history/')):
                raise ArchiveError('包包含不允许的文件类型。')
            target = destination / name
            target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            h, size = hashlib.sha256(), 0
            with z.open(name) as src, target.open('xb') as dst:
                for chunk in iter(lambda: src.read(4*1024**2), b''):
                    size += len(chunk); h.update(chunk); dst.write(chunk)
                    done += len(chunk); meter.update(done)
            if size != info['bytes'] or h.hexdigest() != info['sha256']:
                raise ArchiveError('会话包校验失败：' + name)
        meter.update(done, force=True)
    data = {}
    for table, count in manifest['counts'].items():
        values = json.loads((destination / 'records' / (table + '.json')).read_bytes())
        if not isinstance(values, list) or len(values) != count or any(not isinstance(r, dict) or set(r) != set(manifest['columns'][table]) for r in values):
            raise ArchiveError('原始表记录格式/条数不匹配：' + table)
        data[table] = values
    if len(data.get('projects', [])) != 1 or data['projects'][0]['id'] != manifest['project']:
        raise ArchiveError('只支持单项目完整包。')
    return manifest, data


def image_source(path):
    raw = Path(path).read_bytes()
    media = ('image/png' if raw.startswith(b'\x89PNG\r\n\x1a\n') else 'image/jpeg' if raw.startswith(b'\xff\xd8\xff')
             else 'image/gif' if raw.startswith((b'GIF87a', b'GIF89a'))
             else 'image/webp' if raw[:4] == b'RIFF' and raw[8:12] == b'WEBP' else None)
    if not media:
        raise ArchiveError('本地图片格式不受原生导入器支持。')
    return {'type': 'base64', 'media_type': media, 'data': base64.b64encode(raw).decode()}


def replacement_pattern(values):
    # A trie avoids a thousands-of-alternatives scan for every character of long messages.
    trie = {}
    for value in values:
        node = trie
        for char in value: node = node.setdefault(char, {})
        node[''] = {}
    def pattern(node):
        choices = [re.escape(char) + pattern(child) for char,child in node.items() if char]
        if not choices: return ''
        part = choices[0] if len(choices) == 1 else '(?:' + '|'.join(choices) + ')'
        return '(?:' + part + ')?' if '' in node else part
    return re.compile(r'(?<![\w])' + pattern(trie) + r'(?![\w./-])')


def prepare(package, baseline, target_root, work, progress=lambda _: None):
    package, baseline, target_root, work = Path(package), Path(baseline), Path(target_root), Path(work)
    # Pin the selected bytes so another process cannot swap the package mid-import.
    progress('准备会话包副本…')
    clone(package, work/'package.zip')
    package = work/'package.zip'
    manifest, data = unpack(package, work / 'unpacked', progress)
    package_hash = sha(package, progress)
    with closing(connect(baseline)) as target:
        layout = schema(target)
        if manifest['schema'] != fingerprint(layout):
            raise ArchiveError('会话包与本机 Science 数据结构不同，已停止；需要适配后导入。')
        for table, cols in manifest['columns'].items():
            if cols != [c[1] for c in layout[table]]:
                raise ArchiveError('数据列不匹配：' + table)
        seed = package_hash + ':' + str(target_root.resolve())
        mapping = {}
        for table, values in data.items():
            keys = [c[1] for c in layout[table] if c[5]]
            if table not in BODY_TABLES and keys == ['id']:
                for row in values:
                    if isinstance(row['id'], str):
                        new = uuid.uuid5(uuid.NAMESPACE_URL, seed + ':' + table + ':' + row['id'])
                        mapping[row['id']] = 'proj_' + new.hex[:12] if table == 'projects' else str(new)
        for table, column in [('queued_user_messages','intent_id'), ('frame_messages','msg_uuid')]:
            for row in data.get(table, []):
                value = row.get(column)
                if value:
                    mapping.setdefault(value, str(uuid.uuid5(uuid.NAMESPACE_URL, seed + ':' + column + ':' + value)))
        old_project = manifest['project']; new_project = mapping[old_project]
        if target.execute('SELECT 1 FROM projects WHERE id=?', [new_project]).fetchone():
            raise ArchiveError('此包已导入当前 Science。重复导入不会再创建副本。')
        for table, key in [('host_call_log', 'id'), ('queued_user_messages', 'seq')]:
            if table in data:
                maximum = target.execute('SELECT COALESCE(MAX(' + q(key) + '),0) FROM ' + q(table)).fetchone()[0]
                for i, row in enumerate(data[table], 1):
                    row[key] = maximum + i
        ddl = [r[0] for r in target.execute("SELECT sql FROM sqlite_master WHERE sql IS NOT NULL AND type IN ('table','index') AND name NOT LIKE 'sqlite_%' ORDER BY CASE type WHEN 'table' THEN 0 ELSE 1 END")]
        migrations = {t: rows(target, t) for t in ('__drizzle_migrations', 'db_layout') if t in layout}
    source = work / 'source'; source.mkdir(mode=0o700)
    file_paths, file_aliases, file_info = {}, {}, {}
    native_tapes = {r['data_ref']: 'host_call_tapes/' + mapping[r['execution_log_id']] + '-' + str(r['seq']) + '.json'
                    for r in data.get('host_call_log', []) if r.get('data_ref')}
    def mapped_ids(text):
        return mapping.get(text, text)
    for item in manifest['files']:
        rel = PurePosixPath(item['relative'])
        if item['member'] != 'files/' + str(rel) or '..' in rel.parts or rel.is_absolute() or rel.parts[0] not in ('artifacts', 'tool-results', 'compaction-history'):
            raise ArchiveError('文件映射越界。')
        if str(rel).startswith('artifacts/') and str(rel)[10:] in native_tapes:
            new_rel = PurePosixPath('artifacts', native_tapes[str(rel)[10:]])
        elif rel.parts[0] == 'artifacts' and len(rel.parts) >= 4 and rel.parts[2] in mapping:
            new_rel = PurePosixPath('artifacts', new_project, mapping[rel.parts[2]], *rel.parts[3:])
        elif rel.parts[0] == 'tool-results' and len(rel.parts) >= 3 and rel.parts[1] in mapping:
            new_rel = PurePosixPath('tool-results', mapping[rel.parts[1]], *rel.parts[2:])
        else:
            # All other referenced files live under the new project, never overwrite originals.
            new_rel = PurePosixPath('artifacts', new_project, 'imported-files', hashlib.sha256(str(rel).encode()).hexdigest()[:16], rel.name)
        local = work / 'unpacked' / item['member']
        dest = source / str(new_rel)
        clone(local, dest)
        file_info[str(new_rel)] = manifest['checksums'][item['member']]
        for alias in {item['source'], str(PurePosixPath(manifest['source_root']) / rel), *item.get('aliases', [])}:
            file_aliases[alias] = str(target_root / str(new_rel))
            file_paths[alias] = dest
        file_aliases[str(rel)] = str(new_rel)
        if str(rel).startswith('artifacts/'):
            file_aliases[str(rel)[10:]] = str(new_rel)[10:]
            file_paths[str(rel)[10:]] = dest
    # Replace IDs only at token boundaries, not substrings inside hashes or unrelated prose.
    substitutions = dict(mapping); substitutions.update(file_aliases)
    pattern = replacement_pattern(substitutions) if substitutions else None
    images = [0]
    image_cache = {}
    def text_change(value):
        if value in substitutions:
            return substitutions[value]
        return pattern.sub(lambda m: substitutions[m.group()], value) if pattern else value
    def transform(value):
        if isinstance(value, dict):
            if value.get('type') == '_disk_ref':
                path = value.get('path')
                if path not in file_paths:
                    raise ArchiveError('图片引用不在包内：' + str(path))
                if path not in image_cache:
                    image_cache[path] = image_source(file_paths[path])
                images[0] += 1
                return image_cache[path]
            return {mapped_ids(k): transform(v) for k, v in value.items()}
        if isinstance(value, list):
            return [transform(v) for v in value]
        return text_change(value) if isinstance(value, str) else value
    fids = {r['id'] for r in data['frames']}
    folders = {r['id'] for r in data.get('artifact_folders', [])}
    uploads = data['projects'][0].get('uploads_frame_id')
    if uploads not in fids:
        uploads = next((r['id'] for r in data['frames'] if not r.get('parent_frame_id')), next(iter(fids)))
    repairs = []
    for table, values in data.items():
        for row in values:
            if table in ('artifacts', 'artifact_folders'):
                if row.get('project_id') != old_project:
                    repairs.append({'table': table, 'id': row['id'], 'reason': 'cross-project artifact dependency consolidated'})
                row['project_id'] = old_project
            for col in row.keys() & (FRAME_COLUMNS | {'parent_frame_id', 'source_frame_id', 'reviewer_frame_id'}):
                if row[col] and row[col] not in fids:
                    row[col] = uploads if col in ('root_frame_id', 'sender_frame_id', 'recipient_frame_id') else None
            if 'folder_id' in row and row['folder_id'] not in folders:
                row['folder_id'] = None
            if table == 'frames' and row.get('status') in ('processing', 'running', 'pending', 'queued'):
                row['status'] = 'interrupted'
            if table == 'queued_user_messages':
                row['state'] = 'drained'
            if table == 'routine_schedules':
                row['enabled'] = 0; row['locked_at'] = None
            if table == 'projects':
                row['name'] = manifest['title'][:180] + ' [共享 ' + package_hash[:8] + ']'
                row['user_id'] = 'local-dev'; row['archived_at'] = None
            if table in BODY_TABLES:
                continue
            for col, value in list(row.items()):
                if not isinstance(value, str):
                    continue
                if col in JSON_COLUMNS:
                    try:
                        obj = json.loads(value)
                    except ValueError:
                        row[col] = text_change(value)
                    else:
                        row[col] = json.dumps(transform(obj), ensure_ascii=False, separators=(',', ':'))
                else:
                    row[col] = text_change(value)
    # Newly mapped attachment paths must reference the exact included files.
    for rel, digest in cell_image_refs(data):
        if rel not in file_info or file_info[rel]['sha256'] != digest:
            raise ArchiveError('会话包缺少可显示的图片文件，请使用新版“导出完整项目”重新导出。')
    for version in data.get('artifact_versions', []):
        path = source / 'artifacts' / version['storage_path']
        if Path(version['storage_path']).is_absolute():
            try:
                path = source / Path(version['storage_path']).relative_to(target_root)
                version['storage_path'] = path.relative_to(source / 'artifacts').as_posix()
            except ValueError:
                raise ArchiveError('附件路径未映射到新项目。') from None
        if not path.is_file():
            raise ArchiveError('附件版本文件缺失：' + version['storage_path'])
        version['size_bytes'] = path.stat().st_size
        version['checksum'] = sha(path)
    with closing(sqlite3.connect(source / 'operon-cli.db')) as db:
        for statement in ddl:
            db.execute(statement)
        for table, values in {**migrations, **data}.items():
            cols = [c[1] for c in layout[table]]
            if values:
                db.executemany('INSERT INTO ' + q(table) + '(' + ','.join(map(q, cols)) + ') VALUES (' + ','.join('?' for _ in cols) + ')',
                               [[r[c] for c in cols] for r in values])
        bad = db.execute('PRAGMA foreign_key_check').fetchall()
        if bad:
            raise ArchiveError('包存在无法修复的外部引用：' + str(bad[:5]))
        db.commit()
    expected_db = work/'expected.db'
    snapshot(source/'operon-cli.db', expected_db)
    prepared = {'source': str(source), 'expected_db':str(expected_db), 'project': new_project, 'name': data['projects'][0]['name'],
                'package_sha256': package_hash, 'counts': {t: len(v) for t,v in data.items()},
                'files': file_info, 'images_embedded': images[0], 'repairs': repairs}
    save(work / 'prepared.json', prepared)
    return prepared


def semantic(value):
    if isinstance(value, dict):
        return {k: semantic(v) for k,v in value.items() if k not in ('_outcome', '_answer_provenance')}
    if isinstance(value, list):
        return [semantic(v) for v in value]
    return value


def visible_sessions(db, project):
    # Native 0.1.73 session-list predicate: an unnamed/unstarted frame is not a session.
    return db.execute("SELECT count(*) FROM frames WHERE project_id=? AND parent_frame_id IS NULL "
                      "AND task_summary IS NOT NULL AND agent_name NOT IN ('CONCIERGE','CANVAS_CONCIERGE') "
                      "AND conversation_type<>'uploads' AND (is_hidden IS NOT TRUE OR is_hidden IS NULL)", [project]).fetchone()[0]


def historical_blob(raw, kind):
    value = json.loads(raw)
    if kind == 'context' and isinstance(value, dict):
        return {k:v for k,v in value.items() if k not in {'_running_children', '_running_executions', '_imported'}}
    return value


def actual_blob(db, frame_id, kind):
    row = db.execute('SELECT body FROM frame_blobs WHERE frame_id=? AND kind=?', [frame_id, kind]).fetchone()
    if row: return row[0]
    if kind in ('context', 'input', 'output'):
        row = db.execute('SELECT ' + q(kind + '_data') + ' FROM frames WHERE id=?', [frame_id]).fetchone()
        if row: return row[0]
    return None


NATIVE_MESSAGE_METADATA = {'_cell_images': dict, '_ts': int, '_intent_id': str, '_persisted_spills': dict}


def restore_native_message_metadata(prepared, imported):
    """Repair known top-level metadata dropped by the native message deserializer.

    Only fill missing fields on imported records in the trial database. Before
    writing a repaired payload, require it to match the immutable expectation under
    the same comparison used by verify(); changed fields and other missing content
    are not repaired. The final verifier still checks records and files.
    """
    tables = ('frame_messages', 'frame_branch_archives')
    restored = {kind: dict.fromkeys(tables, 0) for kind in ('images', 'other')}
    with closing(connect(prepared['expected_db'])) as src, closing(sqlite3.connect(imported)) as dst, dst:
        for table, keys, column in [('frame_messages', ('frame_id', 'idx'), 'msg_json'),
                                    ('frame_branch_archives', ('frame_id', 'branch_id'), 'payload')]:
            where = ' AND '.join(q(k) + '=?' for k in keys)
            for row in src.execute('SELECT * FROM ' + q(table)):
                ids = [row[k] for k in keys]
                actual = dst.execute('SELECT ' + q(column) + ' FROM ' + q(table) + ' WHERE ' + where, ids).fetchone()
                if not actual:
                    continue  # The verifier reports missing records.
                expected, candidate = json.loads(row[column]), json.loads(actual[0])
                before_messages = [expected] if table == 'frame_messages' else expected
                after_messages = [candidate] if table == 'frame_messages' else candidate
                if not isinstance(before_messages, list) or not isinstance(after_messages, list) or len(before_messages) != len(after_messages):
                    continue
                counts = {'images': 0, 'other': 0}
                for before, after in zip(before_messages, after_messages):
                    if not isinstance(before, dict) or not isinstance(after, dict):
                        continue
                    for field, expected_type in NATIVE_MESSAGE_METADATA.items():
                        if field not in after and type(before.get(field)) is expected_type:
                            after[field] = before[field]
                            counts['images' if field == '_cell_images' else 'other'] += 1
                if any(counts.values()):
                    if semantic(expected) != semantic(candidate):
                        raise ArchiveError('原生导入内容不一致，未恢复消息元数据：' + table)
                    dst.execute('UPDATE ' + q(table) + ' SET ' + q(column) + '=? WHERE ' + where,
                                [json.dumps(candidate, ensure_ascii=False, separators=(',', ':')), *ids])
                    for kind, count in counts.items():
                        restored[kind][table] += count
    return restored


def verify(prepared, baseline, imported, files_root, progress=None):
    meter = transfer.Progress(progress, '校验导入后的原始记录…', sum(prepared['counts'].values()), 'verify', 'records')
    done = 0
    report = {'passed': False, 'project': prepared['project'], 'name': prepared['name'], 'messages': 0,
              'files': 0, 'branches': 0, 'existing_rows_changed': {}, 'counts': prepared['counts']}
    with closing(connect(imported)) as dst, closing(connect(prepared['expected_db'])) as src:
        dst.execute('ATTACH DATABASE ? AS before_import', [str(baseline)])
        if dst.execute('PRAGMA quick_check').fetchone()[0] != 'ok' or dst.execute('PRAGMA foreign_key_check').fetchall():
            raise ArchiveError('原生导入后数据库完整性校验失败。')
        for table in schema(dst):
            if table == 'db_layout':
                continue
            missing = dst.execute('SELECT count(*) FROM (SELECT * FROM before_import.' + q(table) + ' EXCEPT SELECT * FROM main.' + q(table) + ')').fetchone()[0]
            if missing:
                report['existing_rows_changed'][table] = missing
        if report['existing_rows_changed']:
            raise ArchiveError('原生导入改变了已有记录：' + str(report['existing_rows_changed']))
        layout = schema(src)
        for table, count in prepared['counts'].items():
            keys = [c[1] for c in layout[table] if c[5]]
            if table == 'host_call_log': keys = ['execution_log_id', 'seq']
            if table == 'queued_user_messages': keys = ['frame_id', 'intent_id']
            for expected in src.execute('SELECT * FROM ' + q(table)):
                done += 1; meter.update(done)
                if table == 'frame_blobs':
                    body = actual_blob(dst, expected['frame_id'], expected['kind'])
                    if body is None or historical_blob(expected['body'], expected['kind']) != historical_blob(body, expected['kind']):
                        raise ArchiveError('会话状态内容不一致：' + expected['kind'] + ' / ' + expected['frame_id'])
                    continue
                actual = dst.execute('SELECT * FROM ' + q(table) + ' WHERE ' + ' AND '.join(q(k) + ' IS ?' for k in keys), [expected[k] for k in keys]).fetchone()
                if not actual:
                    raise ArchiveError('原生导入缺少记录：' + table)
                if table == 'frame_messages':
                    if semantic(json.loads(expected['msg_json'])) != semantic(json.loads(actual['msg_json'])):
                        raise ArchiveError('消息内容在原生导入后不一致。')
                    report['messages'] += 1
                elif table == 'frame_branch_archives':
                    if semantic(json.loads(expected['payload'])) != semantic(json.loads(actual['payload'])):
                        raise ArchiveError('历史分支内容不一致。')
                    report['branches'] += 1
                elif table == 'frames':
                    for col in ('id','name','project_id','parent_frame_id','root_frame_id','agent_name','model',
                                'task_summary','is_hidden','conversation_type','last_user_message_at'):
                        if expected[col] != actual[col]:
                            raise ArchiveError('会话结构不一致：' + col)
                    for kind in ('context','input','output'):
                        raw = expected[kind+'_data']
                        if raw is not None:
                            body = actual_blob(dst, expected['id'], kind)
                            if body is None or historical_blob(raw,kind) != historical_blob(body,kind):
                                raise ArchiveError('内联会话状态不一致：' + kind)
                elif table == 'projects':
                    if expected['name'] != actual['name'] or expected['uploads_frame_id'] != actual['uploads_frame_id']:
                        raise ArchiveError('项目恢复不一致。')
                elif table != 'frame_blobs':
                    for col in expected.keys():
                        if (table, col) in {('host_call_log','id'), ('queued_user_messages','seq')}:
                            continue
                        if expected[col] != actual[col]:
                            raise ArchiveError('原始记录在导入后不一致：' + table + '.' + col)
        count = dst.execute('SELECT count(*) FROM frame_messages WHERE frame_id IN (SELECT id FROM frames WHERE project_id=?)', [prepared['project']]).fetchone()[0]
        if count != prepared['counts']['frame_messages']:
            raise ArchiveError('导入消息总数不匹配。')
        report['main_sessions'] = visible_sessions(src, prepared['project'])
        if visible_sessions(dst, prepared['project']) != report['main_sessions']:
            raise ArchiveError('Science 可见主会话数量不匹配。')
        image_refs = cell_image_refs({table:rows(src,table) for table in ('frames','frame_messages','frame_branch_archives')})
    meter.update(done, force=True)
    for rel, info in prepared['files'].items():
        path = Path(files_root) / rel
        if not path.is_file() or path.stat().st_size != info['bytes'] or sha(path, progress) != info['sha256']:
            raise ArchiveError('导入后的文件校验失败：' + rel)
        report['files'] += 1
    for rel, digest in image_refs:
        info = prepared['files'].get(rel)
        if not info or info['sha256'] != digest:
            raise ArchiveError('导入图片未保存在 Science 可读取的位置：' + rel)
    report['cell_image_files'] = len(image_refs)
    report['passed'] = True
    return report


def native_trial(cli, prepared, baseline, work, progress=lambda _: None):
    work = Path(work)
    trial = work / 'trial'; trial.mkdir(mode=0o700)
    clone(baseline, trial / 'operon-cli.db')
    config = work / 'trial.toml'
    config.write_text('data_dir = ' + json.dumps(str(trial)) + '\n[paths]\nauth_dir = ' + json.dumps(str(work/'trial-auth')) + '\n[update]\nauto_update = false\n')
    env = {k:v for k,v in os.environ.items() if k not in ('ANTHROPIC_API_KEY','ANTHROPIC_AUTH_TOKEN','OPENAI_API_KEY','BUN_OPTIONS')}
    command = [str(cli), 'import', prepared['source'], '--data-dir', str(trial), '--config', str(config)]
    if sys.platform != 'darwin' or not Path('/usr/bin/sandbox-exec').exists():
        raise ArchiveError('原生导入目前仅验证 macOS；其他平台需完成隔离验证后启用。')
    command = ['/usr/bin/sandbox-exec','-p','(version 1)(allow default)(deny network-outbound)',*command]
    progress('在隔离数据库中运行 Science 原生导入器…')
    with (work/'native-import.log').open('w') as log:
        result = subprocess.run(command, env=env, stdout=log, stderr=subprocess.STDOUT, timeout=900)
    if result.returncode:
        raise ArchiveError('Science 原生导入失败，日志：' + str(work/'native-import.log'))
    restored = restore_native_message_metadata(prepared, trial/'operon-cli.db')
    if sum(restored['images'].values()) + sum(restored['other'].values()):
        progress('已恢复图片关联及原生导入省略的消息元数据，继续校验…')
    progress('逐条校验原有记录、导入消息、分支及附件…')
    report = verify(prepared, baseline, trial/'operon-cli.db', trial, progress)
    report['image_associations_restored'] = restored['images']
    report['other_message_metadata_restored'] = restored['other']
    save(work/'verification.json', report)
    return report


class ArchiveManager:
    def __init__(self, config, home=None, progress=lambda _: None):
        self.config = Path(config)
        self.home = Path(home or Path.home())
        self.progress = progress
        self.cache = self.config/'science-archives'
        self.cache.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.location = module('science_paths').resolve(home=self.home)

    def target(self):
        data = Path(self.location['data'])
        active_path = Path(self.location['auth'])/'active-org.json'
        active = json.loads(active_path.read_text()) if active_path.exists() else {}
        org = active.get('org_uuid')
        if org:
            if str(uuid.UUID(org)) != org: raise ArchiveError('活动组织标识无效。')
            root = data/'orgs'/org
        else:
            candidates = list(data.glob('orgs/*/operon-cli.db'))
            if len(candidates) > 1: raise ArchiveError('请先在 Science 选择当前组织。')
            root = candidates[0].parent if candidates else data
        root = root.resolve()
        if not (root/'operon-cli.db').is_file(): raise ArchiveError('请先在 Science 创建本地项目。')
        return root

    def projects(self):
        workspace = module('science-workspace').Workspace(self.home, Path(self.location['data']), self.config)
        sessions = workspace.sessions()
        projects = {}
        for row in sessions['sessions']:
            if row.get('project_id'):
                key = row['org'] + ':' + row['project_id']
                p = projects.setdefault(key, {'key': key, 'title': row['project_name'], 'sessions': 0, 'session_key': row['key']})
                p['sessions'] += 1
        for p in projects.values():
            dbpath, _ = workspace.session_path(p['session_key'])
            with closing(connect(dbpath)) as db:
                p['sessions'] = visible_sessions(db, p['key'].split(':',1)[1])
        return {'projects': list(projects.values()), 'warnings': sessions['warnings']}

    def export(self, key):
        workspace = module('science-workspace').Workspace(self.home, Path(self.location['data']), self.config)
        # Resolve shared-history aliases using the existing reader's checks.
        found = next((p for p in self.projects()['projects'] if p['key'] == key), None)
        if not found: raise ArchiveError('请选择本机项目。')
        dbpath, _ = workspace.session_path(found['session_key'])
        project = key.split(':',1)[1]
        return export_project(dbpath, project, self.cache/('project-'+uuid.uuid4().hex+'.zip'), self.progress)

    def import_package(self, package, apply=False):
        package = Path(package).expanduser().resolve()
        if not package.is_file(): raise ArchiveError('会话包不存在。')
        target = self.target()
        if apply and sys.platform != 'darwin':
            raise ArchiveError('原生安装目前仅支持已验证的 macOS。')
        work = self.cache/('import-'+uuid.uuid4().hex)
        work.mkdir(mode=0o700)
        baseline = work/'before.db'
        lifecycle = {}
        @contextmanager
        def guard():
            if not apply:
                yield
                return
            import fcntl
            with (target/'.csswitch-import.lock').open('a') as lock:
                try: fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError: raise ArchiveError('另一窗口正在导入，请完成后再试。') from None
                for journal_path in self.cache.glob('import-*/operation.json'):
                    journal = json.loads(journal_path.read_bytes())
                    if journal.get('target') == str(target) and journal.get('phase') not in ('complete','rolled_back'):
                        raise ArchiveError('上次安装中断，请先检查恢复记录：'+str(journal_path))
                try:
                    self.quiesce(target, lifecycle)
                    yield
                finally:
                    journal_path = work/'operation.json'
                    phase = json.loads(journal_path.read_bytes()).get('phase') if journal_path.exists() else None
                    if phase in (None, 'complete', 'rolled_back'):
                        self.resume(lifecycle)
                    else:
                        self.progress('安装中断，Science 保持关闭；恢复记录：'+str(journal_path))
        try:
            with guard():
                snapshot(target/'operon-cli.db', baseline)
                prepared = prepare(package, baseline, target, work, self.progress)
                report = native_trial(self.location['binary'], prepared, baseline, work, self.progress)
                if apply:
                    result = self.install(prepared, baseline, work, target, report)
                else:
                    result = {**report, 'mode':'trial', 'report':str(work/'verification.json'), 'message':'Science 原生导入验证通过；本机历史未修改。'}
            for folder in ('unpacked','source','trial'):
                shutil.rmtree(work/folder, ignore_errors=True)
            (work/'expected.db').unlink(missing_ok=True)
            (work/'package.zip').unlink(missing_ok=True)
            if not apply: baseline.unlink()
            if apply: result['reopened'] = lifecycle.get('reopened', False)
            return result
        except Exception:
            self.discard_uninstalled_trial(work)
            try:
                save(work/'failure.json', {'message':'操作未完成；检查 native-import.log / operation.json', 'time':int(time.time()*1000)})
            except OSError:
                pass  # Do not mask the original error (for example, disk exhaustion).
            raise

    def discard_uninstalled_trial(self, work):
        """Discard only generated copies from this failed run, never recovery data."""
        try:
            if not re.fullmatch(r'import-[a-f0-9]{32}', work.name) or work.is_symlink():
                return
            expected = self.cache.resolve(strict=True) / work.name
            if work.resolve(strict=True) != expected:
                return
        except (OSError, RuntimeError):
            return
        try:
            (expected/'operation.json').lstat()
        except FileNotFoundError:
            pass
        except OSError:
            return
        else:
            return  # Any install journal, even unreadable or invalid, may be needed.
        for name in ('unpacked', 'source', 'trial', 'trial-auth', 'before.db',
                     'expected.db', 'before.db-wal', 'before.db-shm',
                     'expected.db-wal', 'expected.db-shm', 'package.zip'):
            path = expected / name
            try:
                if path.resolve(strict=True) != path:
                    continue
                if path.is_dir():
                    shutil.rmtree(path)
                elif path.is_file():
                    path.unlink()
            except (OSError, RuntimeError):
                pass  # Best effort, leave diagnostics and propagate the import error.

    def status(self):
        cli = self.location['binary']
        command = [cli, 'status', '--data-dir', self.location['data'], '--config', self.location['config']]
        result = subprocess.run(command, capture_output=True, text=True, timeout=15)
        if result.returncode: raise ArchiveError('无法确认 Science 运行状态。')
        return json.loads(result.stdout)

    def quiesce(self, target, lifecycle):
        current = self.status()
        if current.get('running'):
            daemon = current.get('daemon') or {}
            if daemon.get('active_frames') != 0 or daemon.get('active_conversations') != 0:
                raise ArchiveError('Science 仍有任务运行，请任务结束后再导入；可以先选择“仅验证”。')
            if Path(daemon.get('data_dir','')).resolve() != Path(self.location['data']).resolve():
                raise ArchiveError('Science 运行目录与导入目标不同。')
        if self.target() != target: raise ArchiveError('活动账号已改变，请重新导入。')
        app = Path('/Applications/Claude Science.app')
        import plistlib
        info = plistlib.loads((app/'Contents/Info.plist').read_bytes())
        executable = str(app/'Contents/MacOS'/info['CFBundleExecutable'])
        gui_pids = []
        for line in subprocess.check_output(['/bin/ps','-axo','pid=,args='], text=True).splitlines():
            parts = line.strip().split(None,1)
            if len(parts)==2 and parts[1]==executable: gui_pids.append(int(parts[0]))
        lifecycle.update(gui=bool(gui_pids), running=current.get('running'), app=str(app), touched=True)
        self.progress('暂停空闲 Science，建立稳定的导入恢复点…')
        for pid in gui_pids: os.kill(pid, signal.SIGTERM)
        for _ in range(40):
            alive = []
            for pid in gui_pids:
                try: os.kill(pid,0); alive.append(pid)
                except ProcessLookupError: pass
            if not alive: break
            time.sleep(.1)
        else: raise ArchiveError('Science 窗口尚未退出，未写入数据。')
        if current.get('running'):
            subprocess.run([self.location['binary'],'stop','--data-dir',self.location['data'],'--config',self.location['config']], check=True, capture_output=True, timeout=30)
        self.assert_stopped(target)

    def resume(self, lifecycle):
        if not lifecycle.get('touched'): return
        try:
            if lifecycle.get('gui'):
                result = subprocess.run(['/usr/bin/open','-g','-a',lifecycle['app']],capture_output=True,timeout=15)
            elif lifecycle.get('running'):
                result = subprocess.run([self.location['binary'],'serve','--detached','--no-browser','--no-auto-update',
                    '--data-dir',self.location['data'],'--config',self.location['config']],capture_output=True,timeout=30)
            else: return
            lifecycle['reopened'] = result.returncode == 0
            if result.returncode: self.progress('数据处理已结束；请手动重新打开 Science。')
        except (OSError, subprocess.SubprocessError):
            self.progress('数据处理已结束；请手动重新打开 Science。')

    def assert_stopped(self, target):
        if self.status().get('running'): raise ArchiveError('Science 已重启，未写入；请关闭后重试。')
        if self.target() != target: raise ArchiveError('活动账号已改变，未写入。')
        handles = subprocess.run(['/usr/sbin/lsof','-t',str(target/'operon-cli.db')],capture_output=True,text=True,timeout=10)
        if handles.returncode not in (0,1) or handles.stdout.strip():
            raise ArchiveError('Science 数据库仍被其他进程占用，未写入。')

    def install(self, prepared, baseline, work, target, report):
        self.assert_stopped(target)
        # A native trial may take minutes. Detect external writers before replacing anything.
        with closing(connect(target/'operon-cli.db')) as live:
            live.execute('ATTACH DATABASE ? AS baseline', [str(baseline)])
            for table in schema(live):
                for left,right in [('main','baseline'),('baseline','main')]:
                    sql = 'SELECT 1 FROM (SELECT * FROM '+left+'.'+q(table)+' EXCEPT SELECT * FROM '+right+'.'+q(table)+') LIMIT 1'
                    if live.execute(sql).fetchone():
                        raise ArchiveError('验证期间本机数据库发生变化，未写入；请重新导入。')
        self.progress('安装已验证的新项目，保留数据库恢复点…')
        journal = {'phase':'prepared','target':str(target),'backup':str(baseline),'project':prepared['project'], 'package_sha256':prepared['package_sha256'], 'files':list(prepared['files'])}
        # All new files are namespaced by the remapped project ID.
        new_root = target/'artifacts'/prepared['project']
        if new_root.exists(): raise ArchiveError('新项目文件目录已存在，未覆盖。')
        if any((target/rel).exists() for rel in prepared['files']): raise ArchiveError('导入文件目标已存在，未覆盖。')
        trial = work/'trial'
        staging = target/('.csswitch-import-'+uuid.uuid4().hex)
        staging.mkdir(mode=0o700)
        installed_files = []
        try:
            save(work/'operation.json',journal)
            for rel in prepared['files']:
                clone(trial/rel, staging/rel)
            for rel in prepared['files']:
                destination = target/rel
                destination.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
                os.link(staging/rel, destination)  # Atomic, never replaces an existing file.
                installed_files.append(destination)
            snapshot(trial/'operon-cli.db', staging/'operon-cli.db')
            self.assert_stopped(target)
            # Checkpoint stopped WAL before replacing the database; keep rollback backup.
            with closing(sqlite3.connect(target/'operon-cli.db')) as db:
                checkpoint = db.execute('PRAGMA wal_checkpoint(TRUNCATE)').fetchone()
                if checkpoint and checkpoint[0]: raise ArchiveError('数据库仍被占用，未替换。')
            journal['phase']='installing_database'; save(work/'operation.json',journal)
            os.replace(staging/'operon-cli.db', target/'operon-cli.db')
            journal['phase']='database_installed'; save(work/'operation.json',journal)
            result = verify(prepared,baseline,target/'operon-cli.db',target,self.progress)
            save(work/'verification.json',result)
            journal['phase']='complete';save(work/'operation.json',journal)
        except Exception:
            if journal['phase'] in ('database_installed','installing_database'):
                clone(baseline,staging/'restore.db');os.replace(staging/'restore.db',target/'operon-cli.db')
            for path in installed_files: path.unlink(missing_ok=True)
            if new_root.exists(): shutil.rmtree(new_root)
            journal['phase']='rolled_back';save(work/'operation.json',journal)
            raise
        finally:
            shutil.rmtree(staging,ignore_errors=True)
        return {**report,'mode':'import','backup':str(baseline),'report':str(work/'verification.json'),
                'message':'已导入独立项目副本：'+prepared['name']}

    def run(self, operation, params):
        if operation=='archive_projects': return self.projects()
        if operation=='archive_export': return self.export(params.get('key'))
        if operation=='archive_trial': return self.import_package(params.get('path',''),False)
        if operation=='archive_import': return self.import_package(params.get('path',''),True)
        raise ArchiveError('未知会话归档操作。')
