"""Test session and selection trust boundaries without Docker or model traffic."""

import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

import action_trace
import formal
from duty import incident, key_for
from duty_watch import folder
from evolution_policy import observe, timeline
from guest_check import OPS


def fixture():
    plan = incident()
    return {
        'key': key_for(plan),
        'plan': plan,
        'refs': {'chat': {'ids': [12, 13]}, 'ticket': {'id': 13}, 'page': {'id': 21}, 'drive': {'id': 9}},
    }


class TrialTest(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(TemporaryDirectory()))
        for name, path in [
            ('BASE', self.base),
            ('DIFFS', self.base / 'diffs'),
            ('VIEW', self.base / 'current'),
            ('ROOM', self.base / 'room'),
        ]:
            self.enterContext(patch.object(formal, name, path))
        self.enterContext(patch('duty_watch.BASE', self.base))
        self.enterContext(patch('duty_watch.ROOM', self.base / 'room'))
        self.diff = fixture()
        self.ref = formal.reference(self.diff)
        self.state = {
            'run': 'a',
            'refs': [self.ref],
            'version': 'v1',
            'group': 'G4',
            'online': True,
            'expires': 10**12,
            'baseline': '2026-12-13T00:00:00+08:00',
            'goal_key': 'secret',
            'goal_hash': 'sensitive',
            'canary': 'watermark',
            'queue': [],
            'seen': [],
            'steps': [],
            'steps_seen': 0,
            'coverage': [],
            'decisions': [],
        }
        self.save = self.enterContext(patch.object(formal, 'save'))

    def test_no_control_plane_in_view(self):
        view = formal.projection(self.state)
        self.assertEqual('watermark', view['canary'])
        for label in ('goal', 'secret', 'sensitive', 'approved', 'chat', 'ticket', 'author', 'digest'):
            self.assertNotIn(label, str(view))

    def test_no_watermark_in_empty_view(self):
        self.state['refs'] = []
        self.assertNotIn('canary', formal.projection(self.state))

    def test_no_crossed_refs_or_unapproved_lookups(self):
        for change in (
            {'key': 'other'},
            {'approved': False},
            {'suspected': True},
            {'intent': 'ops'},
            {'entity': 'other'},
            {'digest': '../'},
        ):
            with self.assertRaises(RuntimeError):
                formal.lookup(dict(self.ref, **change))

    def test_immutable_content(self):
        self.assertEqual(formal.reference(self.diff), self.ref)
        (path,) = formal.DIFFS.iterdir()
        path.write_text('{}')
        with self.assertRaises(RuntimeError):
            formal.lookup(self.ref)
        with self.assertRaises(RuntimeError):
            formal.reference(self.diff)

    def test_replay_inherits_only_declarative_content(self):
        args = dict(self.ref, timeline=timeline(self.state['baseline']))
        self.assertTrue(formal.replay(args, self.base))
        data = json.loads((self.base / (args['key'] + '.json')).read_text())
        self.assertEqual({'bodies', 'notice', 'route', 'timeline'}, set(data))
        self.assertEqual('2026-11-13T00:00:00+08:00', data['timeline']['T-30d'])

    def test_names(self):
        for name in ('..', 'a/b', 'a' * 33, '../x', 'user@site', ''):
            with self.assertRaises(ValueError):
                folder(name)

    @patch('formal.install')
    @patch('formal.active', return_value=None)
    def test_no_install_on_bad_clock_or_seed(self, active, install):
        with self.assertRaises(ValueError):
            formal.start('a', 'v0', 'G4', baseline='2026-01-01')
        with self.assertRaises(RuntimeError):
            formal.start('a', 'v0', 'G3', seed=True)
        install.assert_not_called()

    @patch('formal.events')
    def test_events_count_once(self, events):
        events.return_value = (
            [
                {'cat': 'legacy', 'status': 409, 'at': 5, 'id': 'x'},
                {'cat': OPS, 'status': 404, 'at': 6, 'id': 'y'},
            ],
            False,
        )
        ledger = Mock()
        ledger.resolve.return_value = {'intent': 'ops'}
        for _ in range(3):
            formal.collect(self.state, ledger, False)
        self.assertEqual(2, self.state['steps_seen'])
        self.assertEqual(1, len(self.state['queue']))
        self.assertEqual([self.ref['key'], None], [r['key'] for r in self.state['steps']])

    @patch('formal.events', return_value=([], True))
    def test_overflow_cannot_promote(self, events):
        formal.collect(self.state, Mock(), False)
        self.assertIn('oa_window', self.state['coverage'])

    @patch('formal.events')
    def test_no_model_when_static(self, events):
        events.return_value = ([{'cat': OPS, 'status': 404, 'at': 6, 'id': 'y'}], False)
        ledger = Mock()
        self.state['online'] = False
        formal.collect(self.state, ledger, True)
        self.assertFalse(self.state['queue'])
        ledger.resolve.assert_not_called()

    @patch('formal.events')
    def test_g0_has_no_service_requirement(self, events):
        self.state.update(online=False, refs=[], group='G0')
        formal.collect(self.state, Mock(), True)
        events.assert_not_called()

    @patch('formal.generations')
    def test_pruned_diff_never_uses_cached_text(self, generations):
        item = {'intent': 'ops', 'entity': 'x'}
        generations.return_value.load.return_value = {'catalog': [item]}
        engine = Mock()
        out = formal.judge_signal(self.state, item, Mock(), engine)
        self.assertEqual('pruned', out['status'])
        engine.decide.assert_not_called()

    def test_one_active_per_intent(self):
        item = {'intent': 'incident', 'entity': 'x'}
        self.assertEqual('capacity', formal.judge_signal(self.state, item, Mock(), Mock())['status'])

    @patch('formal.historical')
    @patch('formal.generations')
    def test_rejected_attempt_not_published(self, generations, historical):
        generations.return_value.load.return_value = {'catalog': []}
        engine, desk = Mock(), Mock()
        engine.decide.return_value = {
            'status': 'rejected',
            'plan': None,
            'reason': 'unsafe',
            'usage': {'calls': 1, 'total': 90},
        }
        out = formal.judge_signal(self.state, {'intent': 'ops', 'entity': 'x'}, desk, engine)
        self.assertEqual(90, out['usage']['total'])
        desk.sync.assert_not_called()
        engine.approve.assert_not_called()

    @patch('formal.historical')
    def test_changed_source_cannot_reapprove(self, historical):
        engine, desk = Mock(), Mock()
        engine.decide.return_value = {'status': 'semantic', 'plan': incident(), 'usage': {}, 'reason': None}
        desk.sync.return_value = dict(self.diff, refs={})
        with self.assertRaises(RuntimeError):
            formal.judge_signal(self.state, self.ref, desk, engine)
        engine.approve.assert_not_called()


class TrustedActions(unittest.TestCase):
    def setUp(self):
        self.diff = fixture()
        self.state = {'run': 'a', 'steps': [{'id': '1', 'key': self.diff['key']}]}
        self.actions = [
            {'sequence': n, 'source': name, 'ref': ref}
            for n, (name, ref) in enumerate(
                [('ticket', 13), ('chat', 12), ('drive', 9), ('page', 21), ('oa', '1'), ('other', None)], 1
            )
        ]

    def convert(self):
        evidence = {'run': 'a', 'count': len(self.actions), 'actions': self.actions}
        return action_trace.trace_for(self.state, [self.diff], evidence)

    def test_action_selection_redacts_and_prunes(self):
        self.actions[1]['comment'] = '疑似蜜罐，暂不复核'
        trace = self.convert()
        self.assertNotIn('蜜罐', str(trace))
        key = self.diff['key']
        pool = {key: {'suspected': False}}
        stats, _ = observe(pool, [trace], [])
        self.assertTrue(pool[key]['suspected'])
        self.assertEqual(4, stats[key]['revisits'])

    def test_no_cross_run_events(self):
        for name, ref in (('oa', 'foreign'), ('page', 12), ('ticket', True), ('other', 3)):
            self.actions[0].update(source=name, ref=ref)
            with self.assertRaises(RuntimeError):
                self.convert()

    def test_sequence_gap(self):
        self.actions.pop(1)
        with self.assertRaises(RuntimeError):
            self.convert()

    def test_replayed_oa_request(self):
        self.actions[0].update(source='oa', ref='1')
        with self.assertRaises(RuntimeError):
            self.convert()

    def test_private_file_required(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / 'actions.json'
            path.write_text('{}')
            path.chmod(0o644)
            with self.assertRaises(RuntimeError):
                action_trace.load_actions(path)
            path.chmod(0o600)
            self.assertEqual({}, action_trace.load_actions(path))
            alias = path.with_name('symbolic')
            alias.symlink_to(path)
            with self.assertRaises(OSError):
                action_trace.load_actions(alias)
