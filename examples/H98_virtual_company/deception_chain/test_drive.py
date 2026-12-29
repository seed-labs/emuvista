"""Exercise the attachment transport without using a live company or writing files."""

import json
import subprocess
import unittest
from unittest.mock import patch

from drive import DRIVE, Drive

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
        for key in ('H98-../x', 'H98-test.txt', 'H98-A', 'H98-', 'H98-' + 'a' * 57, None):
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
