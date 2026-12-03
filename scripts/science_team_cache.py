"""Remove only known team downloads from one local connection cache."""
import re
from pathlib import Path


PROJECT = re.compile(r'[a-z][a-z0-9_-]{0,79}')
REVISION = re.compile(r'r-[a-f0-9]{32}')
FILES = {'package.zip', 'inventory.json', 'history.bundle', 'manifest.json'}


def prune_downloads(server_cache, project):
    if not isinstance(project, str) or not PROJECT.fullmatch(project):
        raise ValueError('团队项目标识无效。')
    server_cache = Path(server_cache).absolute()
    folder = server_cache / 'downloads' / project
    if folder.resolve() != folder:
        raise ValueError('本机下载路径包含链接，未清理。')
    if not folder.exists():
        return {'removed': 0, 'bytes': 0}
    if not folder.is_dir():
        raise ValueError('本机下载目录状态异常，未清理。')
    plan, size = [], 0
    for revision in sorted(folder.iterdir()):
        if not REVISION.fullmatch(revision.name) or revision.resolve() != revision or not revision.is_dir():
            raise ValueError('本机下载含未知文件或链接，未清理。')
        entries = list(revision.iterdir())
        if any(path.name not in FILES or path.resolve() != path or not path.is_file() for path in entries):
            raise ValueError('版本下载含未知文件或链接，未清理。')
        size += sum(path.stat().st_size for path in entries)
        plan.append((revision, entries))
    # Unlink known files by exact path; never recursively delete a tree. The
    # native worker serializes team actions in the running app.
    for revision, entries in plan:
        for path in entries:
            if path.resolve(strict=True) != path or not path.is_file():
                raise ValueError('本机下载文件已变更，已停止清理。')
            path.unlink()
        if revision.resolve(strict=True) != revision:
            raise ValueError('本机下载目录已变更，已停止清理。')
        revision.rmdir()
    if folder.resolve(strict=True) != folder:
        raise ValueError('本机下载目录已变更，已停止清理。')
    folder.rmdir()
    return {'removed': len(plan), 'bytes': size}
