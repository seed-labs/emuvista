"""Finite OA contract tests use an in-memory clock and synthetic data only."""

import json
import unittest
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
        for name in ('archive.py', 'desk_routes.py'):
            (self.root / name).write_bytes((archive_host.HERE / name).read_bytes())
        routes = self.root / 'desk_routes.py'
        routes.write_text('older copy')
        self.docker.side_effect = [json.dumps(self.info), 'existing', json.dumps([self.server]), 'oa']
        with self.assertRaisesRegex(RuntimeError, 'Recreate'):
            archive_host.install()
        self.assertEqual(routes.read_text(), 'older copy')


class ArchiveHTTPTest(unittest.TestCase):
    def setUp(self):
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
        for path, code in [(BATCH, 410), (LINE, 200), (BATCH, 200), (LINE, 200), (BATCH, 410), (EXPORT, 200)]:
            self.assertEqual(code, self.call(path, part)[0])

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
        part = self.call(BATCH)[1]['part']
        self.assertEqual(422, self.call(LINE, part, now=120)[0])

    def test_bounded_queue(self):
        for _ in range(128):
            self.assertEqual(200, self.call(BATCH)[0])
        self.assertEqual(410, self.call(BATCH)[0])
        self.assertEqual(200, self.call(BATCH, now=121)[0])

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
