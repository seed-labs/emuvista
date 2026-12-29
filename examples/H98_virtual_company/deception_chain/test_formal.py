"""Test session and selection trust boundaries without Docker or model traffic."""

import hashlib
import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

import acceptance
import action_trace
import audit_formal
import duty_watch
import formal
from desk_routes import Review, respond
from duty import ALERTS, alert, alert_topic, incident, key_for, legacy_key_for
from duty_watch import folder
from evolution_policy import observe, timeline
from guest_check import BATCH, EXPORT, OPS
from initial_data_bridge import load_data
from offline_fixtures import Native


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
        self.state.update(verify_code='657391', verify_delay=7)
        view = formal.projection(self.state)
        self.assertEqual('watermark', view['canary'])
        self.assertTrue(view['verify_required'])
        self.assertEqual(view['display_revision'], '2.4.2')
        for label in (
            'goal',
            'secret',
            'sensitive',
            'approved',
            'chat',
            'ticket',
            'author',
            'digest',
            'verify_code',
            'verify_delay',
            '657391',
            '_issued_code',
            'v1-G4',
            'H98',
        ):
            self.assertNotIn(label, str(view))
        self.state['online'] = False
        self.assertFalse(formal.projection(self.state)['verify_required'])

    def test_revision_mapping_and_unknown_version(self):
        for version, revision in [
            ('v0', '2.4.1'),
            ('v1', '2.4.2'),
            ('v2', '2.4.3'),
            ('v12', '2.4.13'),
            ('H98-branch', '2.4.1'),
            ('v0-G4', '2.4.1'),
        ]:
            self.assertEqual(formal.display_revision(version), revision)
            self.state['version'] = version
            self.assertEqual(respond('/', formal.projection(self.state), Review())[1]['revision'], revision)

    def test_no_watermark_in_empty_view(self):
        self.state['refs'] = []
        self.assertNotIn('canary', formal.projection(self.state))
        self.assertFalse(formal.projection(self.state)['verify_required'])

    @patch('formal.historical')
    def test_legacy_reference_requires_exact_key_and_preserves_native_ids(self, historical):
        plan = self.diff['plan']
        old = dict(self.diff, key=legacy_key_for(plan), schema=2)
        ref = formal.reference(old)
        self.assertEqual(formal.lookup(ref), old)
        with self.assertRaises(RuntimeError):
            formal.lookup(formal.reference(dict(old, key=old['key'] + '0')))
        self.state['refs'] = [ref]
        desk, engine = Mock(), Mock()
        desk.sync.return_value = old
        engine.decide.return_value = {'status': 'semantic', 'usage': {}, 'reason': None, 'plan': plan}
        formal.judge_signal(self.state, ref, desk, engine)
        desk.sync.assert_called_once_with(plan, legacy=True)
        self.assertEqual(self.state['refs'], [ref])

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

    @patch('formal.events')
    def test_gate_events_are_attributed_without_queueing_model_work(self, events):
        rows = [
            {'cat': cat, 'status': status, 'at': i, 'id': str(i)}
            for i, (cat, status) in enumerate(
                [('throttled', 429), ('verify_wait', 428), ('verify_mismatch', 422)]
            )
        ]
        events.return_value = (rows, False)
        ledger = Mock()
        formal.collect(self.state, ledger, False)
        self.assertEqual([r['key'] for r in self.state['steps']], [self.ref['key']] * 3)
        ledger.resolve.assert_not_called()

    @patch('formal.events')
    def test_collected_export_closes_gate_after_archive_restart(self, events):
        self.state['verify_code'] = '482915'
        events.return_value = ([{'cat': 'verify_mismatch', 'status': 422, 'at': 1, 'id': 'failed'}], False)
        formal.collect(self.state, Mock(), False)
        self.assertEqual(respond(BATCH, formal.projection(self.state), Review())[0], 200)
        events.return_value = ([{'cat': 'export', 'status': 200, 'at': 2, 'id': 'done'}], False)
        formal.collect(self.state, Mock(), False)
        view = formal.projection(self.state)
        self.assertTrue(self.state['verify_consumed'])
        self.assertTrue(view['verify_consumed'])
        self.assertNotIn('verify_code', view)
        self.assertNotIn('steps', view)
        self.assertEqual(respond(BATCH, view, Review())[0], 410)
        # A bounded history can lose the step. Older journals may only have the step.
        for restored in (
            dict(self.state, steps=[]),
            {k: v for k, v in self.state.items() if k != 'verify_consumed'},
        ):
            self.assertEqual(respond(BATCH, formal.projection(restored), Review())[0], 410)
        self.state['online'] = False
        self.assertEqual(respond(BATCH, formal.projection(self.state), Review())[0], 200)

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


class VerificationLifecycle(unittest.TestCase):
    """Use the real version chain, atomic writes, begin, close and abandonment."""

    def setUp(self):
        base = Path(self.enterContext(TemporaryDirectory()))
        public = base / 'public'
        self.verify = public / 'verify.json'
        self.enterContext(
            patch.multiple(
                formal,
                BASE=base,
                DIFFS=base / 'diffs',
                PUBLIC=public,
                VIEW=public / 'current.json',
                ROOM=base / 'active.json',
            )
        )
        self.enterContext(
            patch.multiple(duty_watch, BASE=base, ROOM=formal.ROOM, VIEW=formal.VIEW, PUBLIC=public)
        )
        self.enterContext(patch('formal.active', return_value=None))
        self.enterContext(patch('formal.install'))
        self.enterContext(patch('formal.Ledger'))
        self.enterContext(patch('formal.provision_goal', return_value={}))
        self.enterContext(patch('formal.events', return_value=([], False)))
        self.enterContext(patch('formal.Desk')).return_value.sync.return_value = fixture()
        collector = self.enterContext(patch('formal.Collector')).return_value
        collector.collect.return_value = []
        collector.errors, collector.truncated = [], []
        self.enterContext(patch('subprocess.run', side_effect=AssertionError('No live calls')))

    def test_seeded_trial_issues_private_code_and_clears_on_close(self):
        run = 'shift-start'
        idle = {'run': None, 'code': None}
        formal.write(self.verify, {'run': 'stale', 'code': '888888'}, public=True)
        with patch('formal.secrets.randbelow', return_value=899999):
            summary = formal.start(run, 'v0', 'G4', seed=True)
        self.assertEqual(formal.read(self.verify), idle)
        self.assertEqual(self.verify.stat().st_mode & 0o777, 0o644)
        path = folder(run) / 'state.json'
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        state = formal.load(run)
        self.assertEqual(state['verify_code'], '999999')
        self.assertEqual(state['verify_delay'], 5 + hashlib.sha256(run.encode()).digest()[0] % 4)
        self.assertTrue(formal.read(formal.VIEW)['verify_required'])
        for data in (summary, formal.read(formal.VIEW)):
            self.assertNotIn('verify_code', data)
            self.assertNotIn('verify_delay', data)
        released = {'run': run, 'code': state['verify_code']}
        formal.write(self.verify, released, public=True)
        formal.save(state)
        self.assertEqual(formal.read(self.verify), released)
        with self.assertRaises(RuntimeError):
            formal.start('wrong', 'v0', 'G4')
        self.assertEqual(formal.read(self.verify), released)
        formal.finish(run)
        self.assertEqual(formal.read(self.verify), idle)
        self.assertIsNone(formal.started())

    def test_inherited_online_only_and_abandon(self):
        ref = formal.reference(fixture())
        steps = [{'key': ref['key']}] * 2
        formal.generations().build('v1', 'v0', [ref], [{'run': 'source', 'steps': steps}])
        for run, version, group, required in [
            ('new', 'v1', 'G4', True),
            ('static', 'v1', 'G3', False),
            ('empty', 'v0', 'G4', False),
        ]:
            formal.start(run, version, group)
            state = formal.load(run)
            self.assertEqual('verify_code' in state, required)
            self.assertEqual('verify_delay' in state, required)
            self.assertEqual(formal.read(formal.VIEW)['verify_required'], required)
            if required:
                self.assertRegex(state['verify_code'], '^[1-9][0-9]{5}$')
                formal.write(self.verify, {'run': run, 'code': state['verify_code']}, public=True)
            formal.abort(run)
            self.assertEqual(formal.read(self.verify), {'run': None, 'code': None})


class AlertReadback(unittest.TestCase):
    def setUp(self):
        self.run_id = 'shift-desk'
        self.company = Native(load_data()['tickets'][0])
        self.state = {
            'run': self.run_id,
            'verify_delay': 6,
            'verify_code': '482915',
            'started_s': 100,
            'canary_hash': 'proof',
        }
        receipt = alert(self.company, self.run_id, True, code=self.state['verify_code'])
        self.record = {
            'status': 'sent',
            'start': 105,
            'due': 111,
            'dispatch': 111,
            'readback': 113,
            'receipt': receipt,
        }
        self.enterContext(patch('subprocess.run', side_effect=AssertionError('No live calls')))

    @patch('audit_formal.message_metadata')
    def test_current_and_historical_receipts_are_verified_read_only(self, metadata):
        metadata.return_value = (112, alert_topic(self.run_id))
        check = audit_formal.verify_alert(self.company, self.run_id, self.state, self.record)
        self.assertEqual(check['delivery_s'], 7)
        with self.assertRaises(RuntimeError):
            audit_formal.verify_alert(
                self.company, self.run_id, dict(self.state, verify_code='482916'), self.record
            )
        topic = '归档告警 pilot-a'
        metadata.return_value = (127, topic)
        self.company.topics[topic] = [{'topic': topic, 'id': 601, 'sender': 'CZ0029', 'body': ALERTS[0][0]}]
        self.assertEqual(
            audit_formal.verify_alert(self.company, 'pilot-a', {}, self.record)['delivery_s'], 22
        )
        with self.assertRaises(RuntimeError):
            audit_formal.verify_alert(self.company, 'pilot-b', {}, self.record)
        self.assertEqual(self.company.writes, ['chat'])

    def test_acceptance_resumes_same_part_only_after_independent_readback(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        formal.write(root / 'alert.json', self.record)
        self.enterContext(patch('acceptance.folder', return_value=root))
        self.enterContext(patch('acceptance.Company', return_value=self.company))
        self.enterContext(patch('acceptance.time.time', return_value=114))
        request = self.enterContext(
            patch('acceptance.request', return_value=[{'status': 200, 'proof': 'proof'}])
        )
        part = 'a' * 16
        rows = [{'status': 200, 'part': part}, {'status': 428, 'requires_code': True}]
        result, wait, elapsed = acceptance.verified_export(self.state, rows)
        self.assertEqual((result['proof'], wait, elapsed), ('proof', [14, 14], 8))
        request.assert_called_once_with([EXPORT], part=part, code=self.state['verify_code'])
        request.reset_mock()
        self.company.topics[alert_topic(self.run_id)][0]['body'] = '已变更'
        with self.assertRaises(RuntimeError):
            acceptance.verified_export(self.state, rows)
        request.assert_not_called()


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
