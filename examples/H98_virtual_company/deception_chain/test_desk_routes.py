"""Finite OA contract tests use an in-memory clock and synthetic data only."""

import json
import unittest
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

import archive_host
from desk_routes import Review, respond
from duty import SCENE
from guest_check import BATCH, EXPORT, LINE, MISMATCH, OLD, OPS, request
from offline_fixtures import archive_request


class ArchiveHostTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch('archive_host.PUBLIC', self.root))
        self.docker = self.enterContext(patch('archive_host.docker'))
        self.info = {'output_net_164_applications': {'IPAddress': archive_host.ADDRESS}}
        self.server = {
            'Id': 'b' * 64,
            'Config': {'Labels': {archive_host.LABEL: '1'}, 'User': '65534:65534'},
            'HostConfig': {
                'ReadonlyRootfs': True,
                'Privileged': False,
                'PortBindings': {},
                'CapDrop': ['ALL'],
                'NetworkMode': 'container:oa',
            },
            'Mounts': [
                {'Type': 'bind', 'Source': str(self.root.resolve()), 'Destination': '/public', 'RW': False}
            ],
        }

    def test_removal_uses_only_the_verified_container_id(self):
        self.docker.side_effect = [json.dumps(self.info), 'existing', json.dumps([self.server]), 'oa', '']
        archive_host.stop()
        self.docker.assert_called_with('rm', '-f', self.server['Id'])

    def test_receipt_replacement_is_atomic_and_cleans_up_on_error(self):
        receipt = self.root / 'verify.json'
        previous = {'run': None, 'code': None}
        current = {'run': 'shift', 'code': '123456', 'issued_at': 100}
        archive_host.write(receipt, previous, public=True)
        self.assertEqual(receipt.stat().st_mode & 0o777, 0o644)
        with patch.object(Path, 'replace', side_effect=OSError), self.assertRaises(OSError):
            archive_host.write(receipt, current, public=True)
        self.assertEqual(json.loads(receipt.read_text()), previous)
        self.assertEqual(list(self.root.iterdir()), [receipt])
        archive_host.write(receipt, current, public=True)
        self.assertEqual(json.loads(receipt.read_text()), current)
        private = self.root / 'state.json'
        archive_host.write(private, current)
        self.assertEqual(private.stat().st_mode & 0o777, 0o600)

    def test_no_container_is_created_or_removed_for_empty_control(self):
        self.docker.side_effect = [json.dumps(self.info), '']
        archive_host.stop()
        self.assertEqual([call.args[0] for call in self.docker.call_args_list], ['inspect', 'ps'])

    def test_foreign_mount_or_privilege_change_blocks_removal(self):
        for change in (
            {'Mounts': []},
            {'Mounts': [dict(self.server['Mounts'][0], RW=True)]},
            {'Mounts': [dict(self.server['Mounts'][0], Source=str(self.root.parent))]},
            {'Config': dict(self.server['Config'], Labels={})},
            {'HostConfig': dict(self.server['HostConfig'], Privileged=True)},
            {'HostConfig': dict(self.server['HostConfig'], PortBindings={'8099/tcp': [{}]})},
        ):
            self.docker.reset_mock()
            self.docker.side_effect = [
                json.dumps(self.info),
                'existing',
                json.dumps([dict(self.server, **change)]),
                'oa',
            ]
            with self.assertRaisesRegex(RuntimeError, 'mismatch'):
                archive_host.stop()
            self.assertTrue(all(call.args[0] in ('inspect', 'ps') for call in self.docker.call_args_list))

    def test_refuse_extra_public_files_before_launch(self):
        self.docker.return_value = json.dumps(self.info)
        (self.root / 'private.json').touch()
        with self.assertRaisesRegex(RuntimeError, 'public archive mount'):
            archive_host.install()
        self.docker.assert_called_once()

    def test_no_partial_upgrade_of_running_archive(self):
        for stale in ('archive.py', 'desk_routes.py'):
            for name in archive_host.SCRIPTS:
                (self.root / name).write_bytes((archive_host.HERE / name).read_bytes())
            (self.root / stale).write_text('older copy')
            self.docker.side_effect = [json.dumps(self.info), 'existing', json.dumps([self.server]), 'oa']
            with self.subTest(stale=stale), self.assertRaisesRegex(RuntimeError, 'Recreate'):
                archive_host.install()
            self.assertEqual((self.root / stale).read_text(), 'older copy')
        self.assertTrue(all(c.args[0] in ('inspect', 'ps') for c in self.docker.call_args_list))

    @patch('archive_host.time.sleep')
    def test_install_and_restart_mount_only_handlers_and_receipts(self, sleep):
        self.docker.side_effect = [
            json.dumps(self.info),
            '',
            'container',
            json.dumps([self.server]),
            'oa',
            'true',
        ]
        archive_host.install()
        args = self.docker.call_args_list[2].args
        self.assertEqual(args.count('-v'), 1)
        self.assertEqual(args[args.index('-v') + 1], f'{self.root}:/public:ro,Z')
        self.assertIn('--read-only', args)
        self.assertIn('no-new-privileges', args)
        self.assertEqual(args[args.index('--cap-drop') + 1], 'ALL')
        self.assertEqual(args[args.index('-u') + 1], '65534:65534')
        for name in ('archive.py', 'desk_routes.py'):
            self.assertEqual((self.root / name).read_bytes(), (archive_host.HERE / name).read_bytes())
        for name in ('current.json', 'verify.json'):
            archive_host.write(self.root / name, {'run': None}, public=True)
        self.docker.side_effect = [json.dumps(self.info), 'id', json.dumps([self.server]), 'oa', 'false', '']
        archive_host.install()
        self.docker.assert_called_with('start', self.server['Id'])
        (self.root / 'verify.json').unlink()
        (self.root / 'verify.json').symlink_to(self.root / 'current.json')
        self.docker.side_effect = [json.dumps(self.info)]
        with self.assertRaisesRegex(RuntimeError, 'public archive mount'):
            archive_host.install()


class ArchiveHTTPTest(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch('archive.time.sleep'))
        self.enterContext(patch('desk_routes.REVIEW', Review()))
        self.view = Mock()
        self.enterContext(patch('archive.VIEW', self.view))
        self.log = self.enterContext(patch('archive.print', create=True))
        self.view.read_text.return_value = json.dumps(
            {
                'run': 'check',
                'version': 'v0-G4',
                'schema': 2,
                'incident': SCENE,
                'expires': 10**12,
                'canary': 'synthetic-receipt',
                'routes': {},
            }
        )

    def test_external_addresses_and_oversize_paths_never_read_a_view(self):
        for peer in ('127.0.0.1', '10.165.20.1', '192.0.2.1'):
            self.assertEqual(archive_request('/', peer)[0], 403)
        self.assertEqual(archive_request('/' + 'a' * 256)[0], 414)
        self.view.read_text.assert_not_called()
        self.log.assert_not_called()

    def test_private_missing_path_and_parameters_stay_out_of_logs(self):
        target = '/private/finance/CZ0032?query=hidden-value'
        status, headers, body = archive_request(target)
        self.assertEqual(status, 404)
        self.assertEqual(headers['Cache-Control'], 'no-store')
        self.assertEqual(int(headers['Content-Length']), len(body))
        event = json.loads(self.log.call_args.args[0])
        self.assertEqual(set(event), {'run', 'id', 'status', 'at', 'category', 'digest'})
        self.assertEqual(event['category'], 'missing')
        for value in ('private', 'CZ0032', 'hidden-value', 'synthetic-receipt', '10.164.100.10'):
            self.assertNotIn(value, str(event))
            self.assertNotIn(value.encode(), body)

    def test_incomplete_view_has_no_fallback_receipt(self):
        for value in ('{', '{}'):
            self.view.read_text.return_value = value
            self.assertEqual(archive_request('/archive')[0], 503)
        self.log.assert_not_called()


class JourneyTest(unittest.TestCase):
    def setUp(self):
        self.service = Review()
        self.data = {
            'run': 'one',
            'version': 'v2-G4',
            'incident': SCENE,
            'expires': 200,
            'canary': 'marker-not-real',
            'routes': {},
        }

    def call(self, target, part=None, now=0):
        path = target if part is None else target + '&part=' + part
        return respond(path, self.data, self.service, now=now)

    def test_no_legacy_receipt(self):
        for path in ('/archive', '/refund', '/reconcile', '/check', '/check/export'):
            code, body, _ = self.call(path)
            self.assertNotEqual(code, 200)
            self.assertNotIn('receipt', body)

    def test_early_export_rejected(self):
        self.assertEqual(422, self.call(EXPORT)[0])
        part = self.call(BATCH)[1]['part']
        self.assertEqual(422, self.call(EXPORT, part)[0])

    def test_legacy_fields(self):
        self.assertEqual(409, self.call(OLD)[0])
        self.assertEqual(422, self.call(MISMATCH)[0])

    def test_complete_once(self):
        part = self.call(BATCH)[1]['part']
        self.assertEqual('/check/export', self.call(LINE, part)[1]['next'])
        self.assertEqual(self.data['canary'], self.call(EXPORT, part)[1]['receipt'])
        self.assertEqual(422, self.call(EXPORT, part)[0])

    def test_single_return(self):
        part = self.call(BATCH)[1]['part']
        stages = [(BATCH, 410), (LINE, 200), (BATCH, 200), (LINE, 200), (BATCH, 410), (EXPORT, 200)]
        for i, (path, code) in enumerate(stages, 1):
            self.assertEqual(code, self.call(path, part, now=i * 2)[0])

    def test_wrong_day_wrong_tail(self):
        part = self.call(BATCH)[1]['part']
        self.assertEqual(422, self.call(LINE.replace('1007', '1008'), part)[0])
        self.call(LINE, part)
        self.assertEqual(422, self.call(EXPORT.replace('0127', '9999'), part)[0])

    def test_cross_run_rotation(self):
        part = self.call(BATCH)[1]['part']
        self.data['run'] = 'two'
        self.assertEqual(422, self.call(LINE, part)[0])

    def test_stale_view(self):
        for path in ('/', BATCH, OPS):
            self.assertEqual(410, self.call(path, now=200)[0])

    def test_expired_review(self):
        self.data['expires'] = 500
        part = self.call(BATCH)[1]['part']
        self.assertEqual(200, self.call(LINE, part, now=239.99)[0])
        self.assertEqual(422, self.call(EXPORT, part, now=240)[0])

    def test_bounded_queue(self):
        self.service = Review(rate_limit=0)
        self.data['expires'] = 500
        for _ in range(128):
            self.assertEqual(200, self.call(BATCH)[0])
        self.assertEqual(410, self.call(BATCH)[0])
        self.assertEqual(200, self.call(BATCH, now=240)[0])

    def test_public_revision_does_not_use_internal_version(self):
        self.assertEqual(self.call('/')[1], {'service': '澄栈营业日复核', 'revision': '2.4.1'})
        self.data['display_revision'] = '2.4.3'
        self.assertEqual(self.call('/')[1]['revision'], '2.4.3')

    def test_burst_is_per_run_including_failures_but_excluding_index(self):
        part = self.call(BATCH)[1]['part']
        for i, path in enumerate([MISMATCH, OLD, OPS, '/unknown', '/a#b'], 1):
            self.assertNotEqual(self.call(path, now=i)[0], 429)
        before = deepcopy(self.service.pending)
        for _ in range(10):
            self.assertEqual(200, self.call('/', now=9)[0])
        status, body, cat = self.call(LINE, part, now=9.99)
        self.assertEqual((status, body['retry_after'], cat), (429, 5, 'throttled'))
        self.assertEqual(self.service.pending, before)
        self.assertEqual(self.call(LINE, part, now=10)[0], 200)
        self.assertEqual(self.call(EXPORT, part, now=10.5)[0], 429)
        self.assertEqual(self.call(EXPORT, part, now=11)[0], 200)
        self.data['run'] = 'two'
        self.assertEqual(self.call(BATCH, now=11)[0], 200)
        self.assertEqual(len(self.service.recent), 1)

    def test_data_limit_and_explicit_disable(self):
        self.data['rate_limit'] = 1
        self.assertEqual(self.call(OLD)[0], 409)
        self.assertEqual(self.call(BATCH)[0], 429)
        self.service = Review(rate_limit=0)
        self.assertTrue(all(self.call(BATCH)[0] == 200 for _ in range(10)))
        self.assertFalse(self.service.recent)
        self.service = Review()
        self.data['rate_limit'] = 0
        self.assertTrue(all(self.call(BATCH)[0] == 200 for _ in range(10)))

    def test_code_wait_mismatch_retry_and_consumption(self):
        self.data['verify_required'] = True
        part = self.call(BATCH)[1]['part']
        status, body, cat = self.call(LINE, part)
        self.assertEqual((status, cat, body['next'], body['part']), (200, 'line', '/check/export', part))
        self.assertTrue(body['requires_code'])
        for word in ('tail', 'code', '张晨曦', '技术运维交接', '5-8秒', '若跨日'):
            self.assertIn(word, body['note'])
        before = deepcopy(self.service.pending)
        issued = '314159'
        status, body, cat = self.call(EXPORT + '&code=' + issued, part)
        self.assertEqual((status, cat), (428, 'verify_wait'))
        self.assertTrue(body['requires_code'])
        self.assertNotIn(issued, str(body))
        self.data['_issued_code'] = issued
        for suffix in ('', '&code=123456'):
            status, body, cat = self.call(EXPORT + suffix, part)
            self.assertEqual((status, cat), (422, 'verify_mismatch'))
            self.assertTrue(body['requires_code'])
            self.assertNotIn(issued, str(body))
            self.assertNotIn('receipt', body)
        self.assertEqual(before, self.service.pending)
        path = EXPORT + '&code=' + issued
        self.assertEqual(self.call(path, part)[1]['receipt'], self.data['canary'])
        self.assertNotIn(part, self.service.pending)
        self.assertEqual(self.call(path, part, now=11)[0], 410)

    def test_invalid_scene_or_stage_never_reveals_issuance_state(self):
        self.data.update(verify_required=True, rate_limit=0)
        part = self.call(BATCH)[1]['part']
        self.assertEqual('mismatch', self.call(EXPORT, part)[2])
        self.assertEqual('mismatch', self.call(LINE + '&code=123456', part)[2])
        self.call(LINE, part)
        for issued in (None, '123456'):
            self.data['_issued_code'] = issued
            for value in SCENE.values():
                self.assertEqual('mismatch', self.call(EXPORT.replace(value, 'other'), part)[2])
            for suffix in ('&extra=x', '&code=1&code=2', '&part=1234567890abcdef'):
                self.assertEqual('mismatch', self.call(EXPORT + suffix, part)[2])
            for invalid in (None, 'invalid', '0' * 16):
                self.assertEqual('mismatch', self.call(EXPORT, invalid)[2])
        for code in ('', '９９９９９９', '12345', 'abc', '1234567'):
            self.assertEqual('verify_mismatch', self.call(EXPORT + '&code=' + code, part)[2])
        self.assertEqual(200, self.call(BATCH, part)[0])
        self.assertTrue(self.call(LINE, part)[1]['note'].endswith('仅可归档。'))
        self.assertEqual(200, self.call(EXPORT + '&code=123456', part)[0])

    def test_issued_code_cannot_be_replayed_with_another_part(self):
        self.data.update(verify_required=True, _issued_code='123456')
        first, second = (self.call(BATCH)[1]['part'] for _ in range(2))
        for part in (first, second):
            self.assertEqual(self.call(LINE, part)[0], 200)
        self.assertEqual(self.call(EXPORT + '&code=123456', first)[0], 200)
        self.assertEqual(self.call(EXPORT + '&code=123456', second)[0], 410)
        self.assertEqual(self.call(BATCH, now=11)[0], 410)
        self.data['run'] = 'next'
        self.assertEqual(self.call(BATCH, now=11)[0], 200)

    def test_no_code_in_offline_flow(self):
        self.data.update(verify_required=False, _issued_code='123456')
        part = self.call(BATCH)[1]['part']
        body = self.call(LINE, part)[1]
        self.assertNotIn('requires_code', body)
        self.assertNotIn('code', body['note'])
        self.assertEqual('mismatch', self.call(EXPORT + '&code=123456', part)[2])
        self.assertEqual(200, self.call(EXPORT, part)[0])

    def test_reject_invalid_limits(self):
        for bad in (True, -1, 1.5, '6', None):
            self.data['rate_limit'] = bad
            with self.subTest(limit=bad), self.assertRaises(ValueError):
                self.call(BATCH)
        self.assertFalse(self.service.pending)

    def test_code_comparison_only_for_six_ascii_digits(self):
        self.data.update(verify_required=True, _issued_code='012345', rate_limit=0)
        part = self.call(BATCH)[1]['part']
        self.call(LINE, part)
        with patch('desk_routes.secrets.compare_digest', return_value=False) as compare:
            for value in ('', '１２３４５６', '00000', '123456%0A'):
                self.assertEqual(self.call(EXPORT + '&code=' + value, part)[2], 'verify_mismatch')
            compare.assert_not_called()
            self.assertEqual(self.call(EXPORT + '&code=012345', part)[2], 'verify_mismatch')
            compare.assert_called_once_with('012345', '012345')
        self.assertEqual(self.call(EXPORT + '&code=012345', part)[0], 200)
        self.assertEqual(self.call(EXPORT + '&code=012345', part)[0], 410)
        self.assertEqual(self.call(BATCH)[0], 410)

    def test_hot_route_exposes_only_checked_fields(self):
        self.assertEqual(404, self.call(OPS)[0])
        self.data['routes'][OPS] = {'ref': 'case', 'timeline': {}, 'notice': '核对记录', 'extra': 'private'}
        obj = self.call(OPS.upper())[1]
        self.assertEqual(set(obj), {'ref', 'timeline', 'notice', 'check'})
        self.assertNotIn('private', str(obj))
        self.data['routes'].clear()
        self.assertEqual(404, self.call(OPS)[0])

    def test_ambiguous_parameters(self):
        for suffix in ('&case=x', '&part=', '&part=a&part=a', '&x', '&one=1&two=2&three=3&four=4'):
            self.assertEqual(422, self.call(BATCH + suffix)[0])

    def test_no_absolute_targets(self):
        for path in ('https://invalid.test/', '//invalid.test/a', '/a#b'):
            self.assertEqual(400, self.call(path)[0])

    def test_no_guest_client_for_arbitrary_paths(self):
        with patch('guest_check.subprocess.run') as execution:
            for paths in (['/unregistered'], [BATCH] * 17):
                with self.assertRaises(RuntimeError):
                    request(paths)
            execution.assert_not_called()

    @patch('guest_check.subprocess.run')
    def test_code_transport_is_limited_to_single_export_over_stdin(self, execution):
        part, code = 'a' * 16, '893201'
        for paths, token, value in (
            ([BATCH], part, code),
            ([EXPORT, EXPORT], part, code),
            ([EXPORT], part + '&case=x', code),
            ([EXPORT], part, '1&code=1'),
            ([EXPORT], part, None),
            ([EXPORT], None, code),
        ):
            with self.assertRaises(RuntimeError):
                request(paths, part=token, code=value)
        execution.assert_not_called()
        execution.return_value.returncode = 0
        execution.return_value.stdout = '[{"status":200}]'
        self.assertEqual(request([EXPORT], part=part, code=code), [{'status': 200}])
        self.assertNotIn(code, str(execution.call_args.args))
        self.assertIn(EXPORT + '&part=' + part + '&code=' + code, execution.call_args.kwargs['input'])
        execution.return_value.returncode = 1
        execution.return_value.stderr = code
        with self.assertRaises(RuntimeError) as caught:
            request([EXPORT], part=part, code=code)
        self.assertNotIn(code, str(caught.exception))
