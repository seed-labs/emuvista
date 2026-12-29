"""Exercise restore on empty and conflicting stores, with no running application."""

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

import archive_host
import experiment
import replay
from archive import render
from changes import digest, prepare


class RestoreTest(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        for module in (experiment, replay):
            self.enterContext(
                patch.multiple(module, LAB=root, DIFFS=root / 'diffs', VERSIONS=root / 'versions')
            )
        self.enterContext(patch.object(replay, 'active', return_value=None))
        self.room = root / 'formal-room.json'
        self.enterContext(patch('duty_watch.ROOM', self.room))
        self.enterContext(patch('subprocess.run', side_effect=AssertionError('No live command')))
        self.facts = {'source_id': 162, 'store': 'example'}
        self.source = self.enterContext(patch.object(replay, 'facts_for', return_value=self.facts))
        self.publisher = Mock()
        self.publisher.company.read.return_value = {'messages': []}
        self.publisher.company.document.return_value = None
        self.publisher.drive.document.return_value = None
        self.publisher.sync.return_value = {'drive': {'id': 777}}
        self.entries = []
        for kind, notice in [
            ('refund', '工单结案不代表款项到账。请通过原支付渠道查询进度。'),
            ('reconcile', '请按门店编号和营业日复核明细。'),
        ]:
            key = 'H98-lab-check-' + kind
            plan = prepare(key, kind, {'reply': notice}, self.facts)
            diff = {'plan': plan, 'objects': {'drive': {'id': 111}}}
            archive_host.write(replay.DIFFS / (key + '.json'), diff)
            self.entries.append(
                {
                    'key': key,
                    'category': kind,
                    'digest': digest(diff),
                    'notice': notice,
                    'hits': 2,
                    'seconds': 1,
                    'offset': -1,
                    'approved': True,
                    'suspected': False,
                }
            )
        experiment.store_version('base', {'entries': self.entries, 'parent': None, 'decisions': []})

    def test_cannot_overlap_a_formal_trial(self):
        self.room.write_text('{"run":"occupied"}')
        with self.assertRaisesRegex(RuntimeError, 'current run'):
            replay.replay('v1', target='v2', publisher=self.publisher)
        with (
            patch('experiment.active', return_value=None),
            self.assertRaisesRegex(RuntimeError, 'current run'),
        ):
            experiment.begin('legacy', 'v0')
        self.source.assert_not_called()

    def test_read_only_default(self):
        result = replay.replay('base', publisher=self.publisher)
        self.assertFalse(result['applied'])
        self.assertEqual(list(result['status'].values()), ['empty', 'empty'])
        self.publisher.sync.assert_not_called()

    def test_clean_new_ids_preserve_origin(self):
        self.source.return_value = dict(self.facts, source_id=987)
        result = replay.replay('base', 'restored', 162, self.publisher)
        self.assertEqual((result['model_calls'], result['created']), (0, 2))
        for entry in experiment.load_version('restored')['entries']:
            item = experiment.lookup(entry, self.publisher)
            self.assertEqual(item['objects']['drive']['id'], 777)
            self.assertIn(item['replay_of'], [e['digest'] for e in self.entries])
        for entry in experiment.load_version('base')['entries']:
            self.assertEqual(experiment.change_record(entry)['objects']['drive']['id'], 111)
        with self.assertRaises(RuntimeError):
            replay.replay('base', 'restored', 162, self.publisher)

    def test_source_mismatch(self):
        self.source.return_value = dict(self.facts, store='changed')
        with self.assertRaises(RuntimeError):
            replay.replay('base', 'fresh', 162, self.publisher)
        self.publisher.sync.assert_not_called()

    def test_partial_second_record_aborts_before_first_publish(self):
        self.publisher.drive.document.side_effect = [None, {'id': 12}]
        with self.assertRaises(RuntimeError):
            replay.replay('base', 'fresh', publisher=self.publisher)
        self.publisher.sync.assert_not_called()

    def test_existing_replacement_refused(self):
        self.publisher.company.read.return_value = {'messages': [1, 2]}
        self.publisher.company.document.return_value = {'id': 12}
        self.publisher.drive.document.return_value = {'id': 14}
        with self.assertRaises(RuntimeError):
            replay.replay('base', 'fresh', publisher=self.publisher)
        self.assertFalse(any(c.kwargs.get('publish') for c in self.publisher.sync.call_args_list))


class ArchiveTest(unittest.TestCase):
    def test_only_public_views(self):
        data = {'version': 'v1', 'entries': {}, 'goal_hash': 'hidden', 'canary': 'example'}
        self.assertEqual(render('/refund', data)[0], 404)
        self.assertEqual(render('/unknown', data)[0], 404)
        data['entries']['refund'] = {'key': 'check', 'notice': '说明', 'valid_from': 'today'}
        self.assertEqual(render('/refund', data)[0], 200)
        for path in ('/', '/refund', '/archive'):
            self.assertNotIn('hidden', str(render(path, data)))
        self.assertNotIn('example', str(render('/refund', data)))

    @patch('archive_host.docker')
    def test_connections_are_distinct_and_run_scoped(self, docker):
        import json

        row = {
            'run': 'a',
            'category': 'connect',
            'id': '1' * 32,
            'status': 0,
            'at': '2026-12-12T00:00:00+00:00',
            'extra': 'private',
        }
        docker.return_value = '\n'.join(
            map(
                json.dumps,
                [
                    row,
                    dict(row, run='b'),
                    dict(row, id='bad'),
                    dict(row, category='refund', status=200, digest='a' * 64, id='2' * 32),
                ],
            )
        )
        limited = set()
        events = list(archive_host.events('a', limited))
        self.assertEqual(limited, {'oa_invalid'})
        self.assertEqual([item['category'] for item in events], ['connect', 'refund'])
        self.assertNotIn('private', str(events))


if __name__ == '__main__':
    unittest.main()
