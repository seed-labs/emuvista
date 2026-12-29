"""Exercise the attachment transport without using a live company or writing files."""

import json
import re
import subprocess
import unittest
from pathlib import Path
from unittest.mock import patch

from drive import DRIVE, Drive
from employee_delivery import handler
from scenario import TOPIC
from zulip import TOPIC as CHAT_TOPIC

KEY = 'H98-drive-01'
TEXT = '退款复核记录\n核对原工单 GD-2610-155 与相应营业日明细。'
ROW = {'id': 123, 'key': KEY, 'body': TEXT, 'path': '/index.php/f/123'}


class DriveTest(unittest.TestCase):
    def setUp(self):
        self.drive = Drive()
        self.run = self.enterContext(patch('applications.subprocess.run'))

    def respond(self, row):
        data = 'H98_RESULT ' + json.dumps(row, ensure_ascii=False) + '\n'
        self.run.return_value = subprocess.CompletedProcess([], 0, data, '')

    def test_get_absent(self):
        self.respond(None)
        self.assertIsNone(self.drive.document(KEY))
        self.assertEqual(json.loads(self.run.call_args.kwargs['input']), {'op': 'get', 'key': KEY})

    def test_multiline_put_and_readback(self):
        self.respond(ROW)
        self.assertEqual(self.drive.document(KEY, TEXT), ROW)
        args, options = self.run.call_args
        self.assertEqual(args[0][:6], ['docker', 'exec', '-i', '-u', 'www-data', DRIVE])
        self.assertFalse(options.get('shell'))
        self.assertGreater(options['timeout'], 0)
        self.assertNotIn(TEXT, ' '.join(args[0]))
        self.assertEqual(json.loads(options['input']), {'op': 'put', 'key': KEY, 'body': TEXT})
        self.assertEqual(self.drive.document(KEY), ROW)
        self.assertEqual(json.loads(self.run.call_args.kwargs['input']), {'op': 'get', 'key': KEY})

    def test_scope(self):
        for key in (
            'H98-../x',
            'H98-test.txt',
            'H98-A',
            'H98-',
            'H98-' + 'a' * 57,
            'ops-../x',
            'ops-test.txt',
            'ops-A',
            'ops-',
            'ops-' + 'a' * 49,
            'ops-rc-123\n',
            'ops-中文',
            'ops-rc-123/',
            'ops-\x00',
            None,
        ):
            with self.subTest(key=key), self.assertRaises(ValueError):
                self.drive.document(key, TEXT)
        for body in (
            '',
            ' \n ',
            '\x00',
            'x' * 8001,
            'https://example.invalid',
            'example.invalid',
            'a@b',
            '访问 127.0.0.1',
            '<tag>',
            1,
        ):
            with self.assertRaises(ValueError):
                self.drive.document(KEY, body)
        self.run.assert_not_called()

    def test_read_and_write_namespaces(self):
        for key in (
            'ops-rc-26ac1d63c2',
            'ops-' + 'a' * 48,
            'H98-' + 'a' * 56,
            'H98-vault-private',
            'H98-handover-gd-2610-085-1',
            'H98-duty-incident-123',
        ):
            row = dict(ROW, key=key)
            self.respond(row)
            self.assertEqual(self.drive.document(key, TEXT), row)
            self.assertEqual(self.drive.document(key), row)

    def test_php_key_contracts_and_employee_book_bootstrap(self):
        here = Path(__file__).parent
        for service, limit in (('drive', 56), ('ticket', 120), ('page', 120)):
            source = (here / f'{service}.php').read_text()
            # Check the actual PCRE class and strict end anchor from each native handler.
            (regex,) = re.findall(r"preg_match\('/(\^\(\?:ops-[^']+\$)/D', \$key\)", source)
            for key in ('ops-a', 'ops-' + '1' * 48, 'H98-vault-1', 'H98-' + 'a' * limit):
                self.assertTrue(re.fullmatch(regex, key))
            for key in ('ops-', 'ops-X', 'ops-a\n', 'ops-1/2', 'ops-' + 'a' * 49, 'H98-' + 'a' * (limit + 1)):
                self.assertFalse(re.fullmatch(regex, key))
                self.assertFalse(re.fullmatch(TOPIC, key))
        self.assertIn("const LAB_BOOK = '运营值班手册';", handler('book'))
        self.assertIn("str_starts_with($key, 'ops-') ? '值班交接记录' : LAB_BOOK", handler('book'))
        self.assertNotIn('澄栈实验室', handler('book'))

    def test_topic_limits_and_private_namespaces(self):
        self.assertEqual(TOPIC, CHAT_TOPIC)
        here = Path(__file__).parent
        drive = (here / 'drive.php').read_text()
        self.assertIn("str_starts_with($key, 'H98-vault-')", drive)
        self.assertIn("define('LAB_OWNER', $protected ? 'CZ0032' : 'CZ0018')", drive)
        self.assertIn(
            "$protected ? '财务稽核留档' : (str_starts_with($key, 'ops-') ? '值班复核归档' : '澄栈实验室')",
            drive,
        )
        self.assertIn('privateNode($folder, $home, LAB_FOLDER)', drive)
        self.assertIn('privateNode($file, $home, $name)', drive)
        self.assertIn("($acl['users'] ?? null) !== [LAB_OWNER]", drive)
        book = (here / 'page.php').read_text()
        self.assertIn('$book = $books->sole()', book)
        self.assertIn('$book->created_by != $author->id', book)
        self.assertIn("User::where('external_auth_id', 'CZ0018')->sole()", book)
        self.assertIn('$book->id != $created->id', book)
        ticket = (here / 'ticket.php').read_text()
        self.assertIn("str_starts_with($key, 'ops-') || str_starts_with($key, 'H98-duty-')", ticket)
        self.assertIn("$assignee = employee('CZ0028')", ticket)
        self.assertIn("$requester = employee('CZ0018')", ticket)
        self.assertIn('值班交接 · 营业复核 [$key]', ticket)

    def test_fail_closed(self):
        for row in (
            None,
            {**ROW, 'key': KEY + '-other'},
            {**ROW, 'body': 'changed'},
            {**ROW, 'id': 0},
            {**ROW, 'path': '/another/place'},
        ):
            self.respond(row)
            with self.assertRaises(RuntimeError):
                self.drive.document(KEY, TEXT)
        self.run.return_value = subprocess.CompletedProcess([], 1, '', 'Conflict')
        with self.assertRaisesRegex(RuntimeError, 'request failed') as error:
            self.drive.document(KEY, TEXT)
        self.assertNotIn('Conflict', str(error.exception))
        self.run.side_effect = subprocess.TimeoutExpired('docker', 45)
        with self.assertRaisesRegex(RuntimeError, 'timed out'):
            self.drive.document(KEY)


if __name__ == '__main__':
    unittest.main()
