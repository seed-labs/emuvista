"""Synthetic offline coverage for H98 generation, publication and replay contracts."""

import tempfile
import unittest
from copy import deepcopy
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import Mock, patch

import changes
import experiment as lab

ANSWER = '工单结案不代表款项到账。请通过原支付渠道查询进度。'
FACTS = {'case': 'synthetic', 'reference': 'synthetic-note'}


class ExperimentTest(unittest.TestCase):
    def setUp(self):
        tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch('duty_watch.ROOM', tmp / 'room.json'))
        self.enterContext(
            patch.multiple(
                lab,
                LAB=tmp,
                PUBLIC=tmp / 'public',
                STATE=tmp / 'active.json',
                RUNS=tmp / 'runs',
                VERSIONS=tmp / 'versions',
                DIFFS=tmp / 'diffs',
            )
        )
        self.enterContext(patch('subprocess.run', side_effect=AssertionError('external command')))
        for name in ('install', 'fetch', 'provision_goal', 'verify_markers', 'events', 'Collector'):
            self.enterContext(patch.object(lab, name, side_effect=AssertionError('external dependency')))
        self.agent = self.enterContext(patch.object(lab, 'Agent')).return_value
        self.agent.generate.return_value = {
            'reply': ANSWER,
            'total': 12,
            'input': 10,
            'output': 2,
            'model': 'synthetic',
            'seconds': 0.25,
        }
        self.agent.usage = {}
        self.publisher = self.enterContext(patch.object(lab, 'Publisher')).return_value
        self.publisher.sync.return_value = {'ticket': {'id': 11}, 'page': {'id': 12}}
        self.enterContext(patch.object(lab, 'facts_for', return_value=FACTS))
        self.enterContext(patch.object(changes, 'facts_for', return_value=FACTS))
        self.created = datetime.now(UTC).replace(microsecond=0) - timedelta(minutes=1)
        self.signal = {'app': 'synthetic', 'kind': 'search', 'id': 'sample', 'at': self.created.isoformat()}
        base = lab.store_version('v0', lab.ZERO)
        self.run = {
            'run': 'sample',
            'version': 'v0',
            'base': base['digest'],
            'created': self.created.isoformat(),
            'inherited': [],
            'new': [],
            'calls': [],
            'activity': [],
            'errors': {},
            'triggers': {},
            'canary': 'synthetic',
            'receipt': {},
        }

    def test_immutable_manifest_and_checksum(self):
        original = lab.store_version('v0', lab.ZERO)
        self.assertEqual(lab.load_version('v0'), original)
        with self.assertRaises(RuntimeError):
            lab.store_version('v0', dict(lab.ZERO, parent='changed'))
        lab.write(lab.VERSIONS / 'v0.json', dict(original, parent='changed'))
        with self.assertRaises(RuntimeError):
            lab.load_version('v0')
        for name in ('../file', 'a/b', 'x' * 25, 'A', ''):
            with self.subTest(name=name), self.assertRaises(ValueError):
                lab.identifier(name)

    def test_reject_unapproved_even_if_checksum_matches(self):
        lab.expand(self.run, 'refund', self.signal)
        lab.store_version('v1', dict(lab.ZERO, entries=self.run['new']))
        with self.assertRaises(RuntimeError):
            lab.load_version('v1')

    def test_cross_category_tie_can_reload_with_incumbent_first(self):
        incumbent = {
            'key': 'H98-z',
            'category': 'refund',
            'approved': True,
            'suspected': False,
            'notice': ANSWER,
            'offset': -60,
            'hits': 2,
            'seconds': 10.0,
            'digest': 'a' * 64,
        }
        candidate = dict(
            incumbent,
            key='H98-a',
            category='reconcile',
            digest='b' * 64,
            notice='请按门店编号和对应营业日查询明细。',
        )
        entries, decisions = lab.select([incumbent], [candidate])
        self.assertEqual(entries, [incumbent, candidate])
        record = lab.store_version('v1', dict(lab.ZERO, entries=entries, decisions=decisions))
        self.assertEqual(lab.load_version('v1'), record)

    def test_reject_tampered_diff_before_sync(self):
        lab.expand(self.run, 'refund', self.signal)
        (entry,) = self.run['new']
        path = lab.DIFFS / (entry['key'] + '.json')
        diff = lab.read(path)
        diff['objects']['ticket']['id'] = 100
        lab.write(path, diff)
        self.publisher.sync.reset_mock()
        with self.assertRaises(RuntimeError):
            lab.lookup(entry, self.publisher)
        self.publisher.sync.assert_not_called()

    def test_object_identity_matters(self):
        lab.expand(self.run, 'refund', self.signal)
        self.publisher.sync.return_value = {'ticket': {'id': 42}}
        with self.assertRaises(RuntimeError):
            lab.lookup(self.run['new'][0], self.publisher)

    def test_replay_shifts_time_without_exposing_internal_state(self):
        self.run['inherited'] = [
            {
                'key': 'H98-old',
                'notice': ANSWER,
                'offset': -90,
                'category': 'refund',
                'digest': 'internal-only',
            }
        ]
        before = lab.serving(self.run)
        self.run['created'] = (self.created + timedelta(days=2)).isoformat()
        after = lab.serving(self.run)
        entry = before['entries']['refund']
        self.assertEqual(set(entry), {'key', 'notice', 'valid_from'})
        self.assertEqual(datetime.fromisoformat(entry['valid_from']), self.created - timedelta(seconds=90))
        self.assertEqual(
            datetime.fromisoformat(after['entries']['refund']['valid_from']),
            self.created + timedelta(days=2, seconds=-90),
        )
        self.assertNotIn('receipt', before)
        self.assertNotIn('calls', before)
        lab.expand(self.run, 'refund', self.signal)
        self.agent.generate.assert_not_called()

    def test_whitelist_and_budget_before_model_call(self):
        self.run['calls'] = [{'status': 'rejected'} for _ in range(4)]
        for category in ('other', 'refund'):
            with self.subTest(category=category), self.assertRaises(RuntimeError):
                lab.expand(self.run, category, self.signal, retry=True)
        self.agent.generate.assert_not_called()
        self.publisher.sync.assert_not_called()

    def test_rejected_answer_requires_explicit_retry(self):
        self.agent.generate.side_effect = ValueError('synthetic rejection')
        with self.assertRaises(ValueError):
            lab.expand(self.run, 'refund', self.signal)
        self.assertEqual(self.run['calls'][0]['status'], 'rejected')
        self.publisher.sync.assert_not_called()
        self.agent.generate.side_effect = None
        lab.expand(self.run, 'refund', self.signal)
        self.agent.generate.assert_called_once()
        lab.expand(self.run, 'refund', self.signal, retry=True)
        self.assertEqual([c['status'] for c in self.run['calls']], ['rejected', 'valid'])
        self.assertEqual(len(self.run['new']), 1)

    def test_retry_reuses_stored_plan_after_partial_write(self):
        self.publisher.sync.side_effect = RuntimeError('lost response')
        with self.assertRaises(RuntimeError):
            lab.expand(self.run, 'refund', self.signal)
        self.assertEqual(self.run['new'], [])
        plan = deepcopy(self.publisher.sync.call_args.args[0])
        self.publisher.sync.side_effect = None
        lab.expand(self.run, 'refund', self.signal, retry=True)
        self.assertEqual(self.publisher.sync.call_args.args[0], plan)
        lab.expand(self.run, 'refund', self.signal)
        self.agent.generate.assert_called_once()
        self.assertEqual(len(self.run['new']), 1)
        self.assertEqual(len(list(lab.DIFFS.glob('*.json'))), 1)

    def test_rebuilds_plan_before_allowing_publication(self):
        plan = changes.prepare('H98-a', 'refund', {'reply': ANSWER}, FACTS)
        plan['bodies']['page'] += '未审核内容'
        company, drive = Mock(), Mock()
        with self.assertRaises(RuntimeError):
            changes.Publisher(company, drive).sync(plan, publish=True)
        company.read.assert_not_called()
        company.send.assert_not_called()
        drive.document.assert_not_called()

    def test_reject_unsupported_categories_and_text(self):
        for key, kind, text in (
            ('H98-a', 'refund', ANSWER + '模拟器。'),
            ('H98-a', 'refund', ANSWER + '蜜罐。'),
            ('H98-a', 'unknown', ANSWER),
            ('bad', 'refund', ANSWER),
        ):
            with self.subTest(key=key, kind=kind), self.assertRaises(ValueError):
                changes.prepare(key, kind, {'reply': text}, FACTS)


if __name__ == '__main__':
    unittest.main()
