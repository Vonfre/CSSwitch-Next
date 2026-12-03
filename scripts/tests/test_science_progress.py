import hashlib
import importlib.util
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

spec = importlib.util.spec_from_file_location('progress', Path(__file__).parents[1] / 'science_progress.py')
p = importlib.util.module_from_spec(spec); spec.loader.exec_module(p)


class ProgressTests(unittest.TestCase):
    def test_hash_and_copy_report_bytes_without_changing_content(self):
        with tempfile.TemporaryDirectory() as temp:
            source, target = Path(temp)/'source', Path(temp)/'target'
            source.write_bytes(b'content' * 700000)
            events = []
            p.copy(source, target, events.append)
            self.assertEqual(target.read_bytes(), source.read_bytes())
            self.assertEqual(events[0]['completed'], 0)
            self.assertEqual(events[-1]['completed'], source.stat().st_size)
            self.assertEqual(events[-1]['percent'], 100)
            events.clear()
            actual = p.digest(target, events.append)
            self.assertEqual(actual, hashlib.sha256(source.read_bytes()).hexdigest())
            self.assertEqual(events[-1]['percent'], 100)

    @unittest.skipUnless(os.name == 'posix', 'PTY requires POSIX')
    def test_terminal_receives_batch_and_reports_real_intermediate_progress(self):
        events = []
        code = "import os,sys,time; assert os.isatty(1); assert os.tcgetpgrp(1)==os.getpgrp(); assert sys.stdin.read()=='progress\\nput example\\n'; print('file.zip  25%  256KB  1MB/s',end='\\r',flush=True); time.sleep(.3); print('file.zip  80%  819KB  1MB/s',flush=True)"
        result = p.stream_sftp([sys.executable, '-c', code], ['put example'], 5, events.append,
                              {'phase':'upload', 'name':'file.zip', 'total':1024*1024})
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertIn(25, [e.get('percent') for e in events])
        self.assertIn(80, [e.get('percent') for e in events])
        self.assertEqual(events[-1]['percent'], 100)
        self.assertTrue(any(e.get('log_only') for e in events))

    def test_failed_process_does_not_emit_success(self):
        for terminal in ([False, True] if os.name == 'posix' else [False]):
            with self.subTest(terminal=terminal):
                events = []
                result = p.stream_sftp([sys.executable, '-c', "import sys; print('Permission denied',flush=True); sys.exit(1)"], [], 5, events.append,
                                      {'phase':'upload','name':'file','total':100}, use_terminal=terminal)
                self.assertEqual(result.returncode, 1)
                self.assertIn('Permission denied', result.stdout)
                self.assertFalse(any(e.get('percent') == 100 for e in events))

    def test_timeout_reaps_process_and_reports_no_success(self):
        events = []
        with self.assertRaises(subprocess.TimeoutExpired):
            p.stream_sftp([sys.executable, '-c', 'import time; time.sleep(10)'], [], .3, events.append,
                          {'phase':'upload','name':'file','total':100})
        self.assertFalse(any(e.get('percent') == 100 for e in events))

    def test_fallback_download_reports_observed_file_size(self):
        with tempfile.TemporaryDirectory() as temp:
            target = Path(temp)/'download'
            code = "import sys,time; from pathlib import Path; p=Path(sys.argv[1]); p.write_bytes(b'x'*500); time.sleep(1.2); p.write_bytes(b'x'*1000)"
            events = []
            result = p.stream_sftp([sys.executable, '-c', code, str(target)], [], 5, events.append,
                                  {'phase':'download','name':'file','total':1000,'local':str(target)}, use_terminal=False)
            self.assertEqual(result.returncode, 0)
            self.assertIn(50, [e.get('percent') for e in events])
            self.assertEqual(events[-1]['completed'], 1000)


if __name__ == '__main__':
    unittest.main()
