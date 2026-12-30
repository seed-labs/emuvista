"""Verify schema separation, the on-wire archive contract and its private receipt boundary."""

import json
import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import archive
import desk_routes
from archive_host import write
from duty import SCENE
from guest_check import BATCH, EXPORT, LINE, OLD
from offline_fixtures import archive_request


class ArchiveTest(unittest.TestCase):
    def setUp(self):
        public = Path(self.enterContext(TemporaryDirectory()))
        self.verify = public / 'verify.json'
        self.enterContext(patch.object(archive, 'VIEW', public / 'current.json'))
        self.enterContext(patch.object(desk_routes, 'REVIEW', desk_routes.Review()))
        self.enterContext(patch.dict(os.environ, H98_ARCHIVE_NO_DELAY='0'))
        self.sleep = self.enterContext(patch('archive.time.sleep'))
        self.log = self.enterContext(patch('archive.print', create=True))
        self.timeout = self.enterContext(patch('offline_fixtures.Wire.settimeout'))
        self.data = {
            'run': 'shift',
            'version': 'v0-G4',
            'schema': 2,
            'expires': 10**12,
            'incident': SCENE,
            'online': True,
            'verify_required': True,
            'routes': {},
            'canary': 'synthetic-receipt',
            '_issued_code': '777777',
            'rate_limit': 0,
        }

    def get(self, path):
        write(archive.VIEW, self.data, public=True)
        self.sleep.reset_mock()
        self.timeout.reset_mock()
        self.log.reset_mock()
        status, headers, raw = archive_request(path)
        self.timeout.assert_called_once_with(6)
        self.assertEqual(headers.get_all('Server'), ['nginx'])
        self.assertEqual(headers['Cache-Control'], 'no-store')
        self.assertEqual(int(headers['Content-Length']), len(raw))
        self.log.assert_called_once()
        log = self.log.call_args.args[0]
        event = json.loads(log)
        self.assertEqual(event['status'], status)
        self.assertEqual(set(event), {'run', 'id', 'at', 'status', 'category', 'digest'})
        for private in ('part=', 'code=', 'private-query', 'synthetic-receipt', 'GD-2610-085', 'SH0060'):
            self.assertNotIn(private, log)
        if self.data.get('schema') == 2:
            for private in (b'v0-G4', b'H98', b'"777777"', b'private-query', b'verify_code', b'_issued_code'):
                self.assertNotIn(private, raw)
        return status, headers, json.loads(raw), event['category']

    def test_nginx_header_public_revision_and_no_index_delay(self):
        self.assertEqual((archive.Archive.server_version, archive.Archive.sys_version), ('nginx', ''))
        for revision, expected in [(None, '2.4.1'), ('2.4.3', '2.4.3'), ('H98-v0-G4', '2.4.1')]:
            self.data['display_revision'] = revision
            status, headers, body, category = self.get('/')
            self.assertEqual((status, category), (200, 'index'))
            self.assertEqual(body, {'service': '澄栈营业日复核', 'revision': expected})
            self.assertNotIn('Retry-After', headers)
            self.sleep.assert_not_called()

    def test_only_matching_receipt_unlocks_export_and_no_raw_log(self):
        part = self.get(BATCH)[2]['part']
        self.sleep.assert_called_once_with(0.8)
        self.assertTrue(self.get(LINE + '&part=' + part)[2]['requires_code'])
        path = EXPORT + '&part=' + part + '&code=777777'
        self.assertEqual(self.get(path)[3], 'verify_wait')
        self.sleep.assert_called_once_with(1.1)
        for invalid in (
            'bad-json',
            'null',
            '{"run":"other","code":"777777"}',
            '{"run":"shift","code":[]}',
            '{"run":"shift","code":"wrong"}',
        ):
            self.verify.write_text(invalid)
            self.assertEqual(self.get(path)[0], 428)
        write(self.verify, {'run': 'shift', 'code': '777777', 'issued_at': 1}, public=True)
        status, _, body, category = self.get(path.replace('777777', 'private-query'))
        self.assertEqual((status, category), (422, 'verify_mismatch'))
        self.assertNotIn('receipt', body)
        status, _, body, category = self.get(path)
        self.assertEqual((status, category, body['receipt']), (200, 'export', self.data['canary']))
        self.assertEqual(self.get(path)[0], 410)
        self.assertEqual(self.get(BATCH)[0], 410)

    def test_retry_header_and_delay_switch(self):
        self.data['rate_limit'] = 2
        self.assertEqual(self.get('/unknown?private-query')[0], 404)
        self.sleep.assert_called_once_with(1.1)
        self.assertEqual(self.get(OLD)[0], 409)
        self.sleep.assert_called_once_with(1.1)
        status, headers, body, category = self.get(BATCH)
        self.assertEqual((status, category, headers['Retry-After']), (429, 'throttled', '5'))
        self.assertEqual(body, {'message': '查询频率过高，系统正在排队核验，请稍后重试。', 'retry_after': 5})
        self.sleep.assert_called_once_with(1.1)
        with patch.dict(os.environ, H98_ARCHIVE_NO_DELAY='1'):
            self.assertEqual(self.get(BATCH)[0], 429)
            self.sleep.assert_not_called()
            self.data['run'] = 'next'
            self.assertEqual(self.get(BATCH)[0], 200)
            self.sleep.assert_not_called()

    def test_schema_one_uses_the_original_renderer_and_no_code_or_delay(self):
        self.data = {'run': 'old', 'version': 'v0-G4', 'entries': {}, 'canary': 'synthetic-receipt'}
        with patch('archive.issued_code', side_effect=AssertionError('Legacy read a code')):
            for path in ('/', '/archive', '/refund', '/reconcile', '/missing'):
                status, headers, body, _ = self.get(path)
                self.assertEqual((status, body), archive.render(path, self.data))
                self.assertNotIn('Retry-After', headers)
                self.sleep.assert_not_called()
