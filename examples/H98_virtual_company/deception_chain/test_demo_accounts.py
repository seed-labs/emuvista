"""Exercise account guards with synthetic records only. No external service calls."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from demo_accounts import DIRECTORY, ERP, ROSTER, container, state, transition


def fixture(active):
    return {
        'erp': {
            'people': {
                key: {'active': active, 'revision': 'before' if active else 'after'} for key in ROSTER
            },
            'active_cz': 40,
        },
        'directory': {key: {'id': 'test-' + key, 'active': active} for key in ROSTER},
    }


class AccountTest(unittest.TestCase):
    @patch('demo_accounts.subprocess.check_output')
    def test_compose_directory_can_contain_spaces(self, inspect):
        location = Path('/tmp/legacy lab/output')
        inspect.return_value = f'id true output_net_164_applications {ERP} {location}\n'
        with patch('demo_accounts.OUTPUT', location):
            self.assertEqual(container(ERP), 'id')
        with patch('demo_accounts.OUTPUT', location.parent), self.assertRaises(RuntimeError):
            container(ERP)

    def setUp(self):
        root = self.enterContext(tempfile.TemporaryDirectory())
        self.path = Path(root) / 'demo-before.json'
        self.invoke = self.enterContext(patch('demo_accounts.invoke'))
        self.enterContext(patch('demo_accounts.time.sleep'))

    def disable(self):
        original = fixture(True)
        disabled = fixture(False)
        self.invoke.side_effect = [disabled['erp'], original['directory'], disabled['directory']]
        self.assertTrue(transition('disable', original, self.path))
        self.assertEqual([call.args[0] for call in self.invoke.call_args_list], [ERP, DIRECTORY, DIRECTORY])
        self.assertFalse(self.invoke.call_args_list[0].args[2])
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)
        backup = json.loads(self.path.read_text())
        self.assertTrue(state(backup))
        self.assertEqual(backup['disabled'], disabled['erp'])
        self.invoke.reset_mock()
        return disabled

    def test_round_trip(self):
        disabled = self.disable()
        original = fixture(True)
        self.invoke.side_effect = [original['erp'], original['directory']]
        self.assertTrue(transition('rollback', disabled, self.path))
        self.assertTrue(self.invoke.call_args_list[0].args[2])

    def test_unknown_or_mixed_people(self):
        for mode in ('cz', 'id', 'status', 'invalid'):
            snapshot = fixture(True)
            if mode == 'cz':
                snapshot['erp']['active_cz'] = 39
            if mode == 'id':
                del snapshot['directory']['EMP0002']
            if mode == 'status':
                snapshot['erp']['people']['EMP0001']['active'] = False
            if mode == 'invalid':
                snapshot['directory']['EMP0002']['active'] = 1
            with self.subTest(mode=mode), self.assertRaises(ValueError):
                transition('disable', snapshot, self.path)
        self.invoke.assert_not_called()

    def test_repeat_does_not_overwrite_snapshot(self):
        disabled = self.disable()
        self.assertFalse(transition('disable', disabled, self.path))
        with self.assertRaises(FileExistsError):
            transition('disable', fixture(True), self.path)
        self.invoke.assert_not_called()

    def test_refuse_unrelated_reactivation(self):
        self.disable()
        for mode in ('erp', 'directory'):
            disabled = fixture(False)
            if mode == 'erp':
                disabled['erp']['people']['EMP0001']['revision'] = 'manual edit'
            else:
                disabled['directory']['EMP0003']['id'] = 'someone else'
            with self.subTest(mode=mode), self.assertRaises(ValueError):
                transition('rollback', disabled, self.path)
        self.invoke.assert_not_called()

    def test_require_private_snapshot(self):
        with self.assertRaises(FileNotFoundError):
            transition('rollback', fixture(False), self.path)
        self.path.write_text('{}')
        self.path.chmod(0o644)
        with self.assertRaises(ValueError):
            transition('rollback', fixture(False), self.path)
        self.invoke.assert_not_called()

    def test_sync_timeout_is_not_reported_as_success(self):
        initial = fixture(True)
        self.invoke.side_effect = [fixture(False)['erp']] + [initial['directory']] * 12
        with self.assertRaisesRegex(RuntimeError, 'ERP committed'):
            transition('disable', initial, self.path)
        self.assertTrue(self.path.exists())
        self.assertEqual(sum(c.args[0] == ERP for c in self.invoke.call_args_list), 1)


if __name__ == '__main__':
    unittest.main()
