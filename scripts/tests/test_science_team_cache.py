import importlib.util
from pathlib import Path
import tempfile
import unittest

spec = importlib.util.spec_from_file_location('team_cache', Path(__file__).parents[1] / 'science_team_cache.py')
cache = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cache)


class TeamCacheTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.server = self.root / 'servers' / 'internal'

    def download(self, project, rev='0', server=None):
        path = (server or self.server) / 'downloads' / project / ('r-' + rev*32)
        path.mkdir(parents=True)
        for name in cache.FILES:
            (path / name).write_bytes(b'fixture')
        return path

    def test_only_requested_project_and_server_are_pruned(self):
        self.download('chosen')
        self.download('chosen', '1')
        other = self.download('other')
        external = self.download('chosen', server=self.root / 'servers' / 'external')
        state = self.server / 'state.json'
        state.write_text('{}')
        backup = self.root / 'science-archives' / 'before.db'
        backup.parent.mkdir()
        backup.write_bytes(b'recovery')
        self.assertEqual(cache.prune_downloads(self.server, 'chosen'), {'removed': 2, 'bytes': 56})
        self.assertEqual(cache.prune_downloads(self.server, 'chosen'), {'removed': 0, 'bytes': 0})
        self.assertTrue(other.exists() and external.exists() and state.exists() and backup.exists())

    def test_unknown_entries_abort_before_removing_any_version(self):
        first = self.download('chosen')
        second = self.download('chosen', '1')
        (second / 'notes.txt').write_text('keep')
        with self.assertRaisesRegex(ValueError, '未知'):
            cache.prune_downloads(self.server, 'chosen')
        self.assertTrue((first / 'package.zip').is_file())
        self.assertTrue((second / 'notes.txt').is_file())

    def test_symbolic_links_and_invalid_project_identifiers_fail_closed(self):
        version = self.download('chosen')
        external = self.root / 'external.zip'
        external.write_bytes(b'keep')
        path = version / 'manifest.json'
        path.unlink()
        try:
            path.symlink_to(external)
        except OSError:
            self.skipTest('Symbolic links unavailable on this host')
        with self.assertRaises(ValueError):
            cache.prune_downloads(self.server, 'chosen')
        self.assertEqual(external.read_bytes(), b'keep')
        self.assertTrue((version / 'package.zip').exists())
        for identifier in ('../chosen', '/chosen', None, 'chosen/other'):
            with self.subTest(identifier=identifier), self.assertRaises(ValueError):
                cache.prune_downloads(self.server, identifier)
