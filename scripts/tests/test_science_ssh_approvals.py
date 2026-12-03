import importlib.util
import unittest
from pathlib import Path

spec = importlib.util.spec_from_file_location('ssh_bridge', Path(__file__).parents[1] / 'science-mcp-manage.py')
bridge = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bridge)


class MemoryScience(bridge.Bridge):
    def __init__(self):
        self.active = {'ssh:a': True, 'ssh:b': True, 'ssh:c': False, 'ssh:d': True}
        self.allowed = True
        self.grants = []
        self.writes = []
        self.reject = set()
        self.lost_replies = set()
        self.snapshots = 0
        self.readback_error = False

    def request(self, path, data=None, method=None):
        if path == '/api/compute/providers?include_off=1':
            self.snapshots += 1
            if self.readback_error and self.snapshots == 2:
                raise bridge.BridgeError('service offline')
            return [{'family': 'ssh', 'name': key, 'checked': checked} for key, checked in self.active.items()]
        if path == '/api/org-policy':
            return {'caps': {'operon_ssh_hosts': {'allowed': self.allowed}}}
        if path == '/api/approvals/grants?kind=remote_exec':
            return {'grants': self.grants}
        if path != '/api/approvals/grants':
            raise AssertionError(path)
        key = data['key']
        self.writes.append((method, dict(data)))
        if key in self.reject:
            raise bridge.BridgeError('policy rejected SSH host')
        if method == 'DELETE':
            self.grants.remove(data)
        elif method == 'PUT':
            self.grants.append({**data, 'scope': 'always'})
        else:
            raise AssertionError(method)
        if key in self.lost_replies:
            raise TimeoutError('reply lost after commit')


def grant(key, tier='allow', scope='always'):
    return {'kind': 'remote_exec', 'key': key, 'tier': tier, 'scope': scope}


class SshApprovalTests(unittest.TestCase):
    def test_batch_verifies_actual_state_continues_after_failure_and_retries(self):
        client = MemoryScience()
        client.grants = [grant('ssh:a', scope='project')]
        client.reject = {'ssh:a'}
        client.lost_replies = {'ssh:b'}
        result = client.ssh_approvals({'hosts': ['ssh:a', 'ssh:b', 'ssh:b'], 'enabled': True})
        self.assertEqual(client.snapshots, 2)
        self.assertEqual([data['key'] for _, data in client.writes], ['ssh:a', 'ssh:b'])
        self.assertEqual(result['failures'], [{'key': 'ssh:a', 'message': 'policy rejected SSH host'}])
        self.assertTrue(next(h for h in result['hosts'] if h['key'] == 'ssh:b')['automatic'])
        self.assertIn(grant('ssh:a', scope='project'), client.grants)
        client.reject.clear()
        result = client.ssh_approvals({'hosts': ['ssh:a', 'ssh:b'], 'enabled': True})
        self.assertEqual(result['failures'], [])
        self.assertEqual([data['key'] for _, data in client.writes], ['ssh:a', 'ssh:b', 'ssh:a'])

    def test_checks_policy_host_status_and_existing_rules(self):
        client = MemoryScience()
        client.grants = [grant('ssh:b', tier='deny'), grant('ssh:d', tier='ask')]
        result = client.ssh_approvals({'hosts': ['ssh:b', 'ssh:c', 'ssh:d', 'ssh:removed'], 'enabled': True})
        self.assertEqual({f['key'] for f in result['failures']}, {'ssh:b', 'ssh:c', 'ssh:d', 'ssh:removed'})
        client.allowed = False
        self.assertEqual(client.ssh_approvals({'host': 'ssh:a', 'enabled': True})['failures'][0]['key'], 'ssh:a')
        self.assertFalse(client.writes)
        with self.assertRaises(bridge.BridgeError):
            client.ssh_approvals({'hosts': ['ssh:a', '*'], 'enabled': True})
        self.assertFalse(client.writes)

    def test_revokes_only_explicit_global_allow_even_if_policy_or_host_disabled(self):
        client = MemoryScience()
        client.allowed = False
        client.grants = [grant('ssh:a', scope='project'), grant('ssh:a'), grant('ssh:b', tier='ask'), grant('ssh:c')]
        result = client.ssh_approvals({'hosts': ['ssh:a', 'ssh:b', 'ssh:c'], 'enabled': False})
        self.assertEqual([data for _, data in client.writes], [grant('ssh:a'), grant('ssh:c')])
        self.assertEqual(client.grants, [grant('ssh:a', scope='project'), grant('ssh:b', tier='ask')])
        self.assertEqual([f['key'] for f in result['failures']], ['ssh:b'])

    def test_lost_final_snapshot_never_reports_verified_success(self):
        client = MemoryScience()
        client.readback_error = True
        with self.assertRaisesRegex(bridge.BridgeError, '刷新'):
            client.ssh_approvals({'hosts': ['ssh:a', 'ssh:b'], 'enabled': True})
        self.assertEqual(len(client.grants), 2)


if __name__ == '__main__':
    unittest.main()
