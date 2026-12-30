"""Private, isolated evolution tests. No application, shell, gateway or persistent state required."""

import json
import unittest
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from changes import digest
from evolution import Engine, reviewed
from evolution_legacy import Legacy
from evolution_policy import GROUPS, timeline

TIME = '2026-12-13T10:00:00+08:00'


def fixture(key, **updates):
    return dict(reviewed(key, 'intent-' + key, 'case:12', digest({'key': key})), **updates)


def trace(run, *keys):
    return {'run': run, 'steps': [{'key': key} for key in keys]}


class EvolutionTest(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch('subprocess.run', side_effect=AssertionError('No live command')))
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.engine = Engine(self.root)
        self.a, self.b, self.c = [fixture(k) for k in 'abc']
        self.traces = [trace('s1', 'a', None, 'a', 'b', 'b', 'c')]

    def build(self, **options):
        return self.engine.build('v1', 'v0', [self.a, self.b, self.c], self.traces, **options)

    def decision(self, generation, key):
        return next(item for item in generation['decisions'] if item['key'] == key)

    def test_empty_base_and_separate_groups(self):
        self.assertEqual(self.engine.load('v0')['groups'], {group: [] for group in GROUPS})
        data = self.build()
        self.assertEqual(data['groups']['G0'], [])
        self.assertEqual(len(data['groups']['G1']), 2)
        self.assertEqual(data['groups']['G2'], [self.a, self.b, self.c])
        self.assertEqual(data['groups']['G3'], [self.b, self.a])
        self.assertEqual(data['groups']['G3'], data['groups']['G4'])

    def test_per_denominator_begins_after_entry(self):
        data = self.build()
        a = self.decision(data, 'a')
        self.assertEqual((a['visits'], a['after_entry'], a['revisits'], a['per']), (2, 5, 1, 0.2))
        self.assertEqual(self.decision(data, 'b')['per'], 0.5)
        self.assertIsNone(self.decision(data, 'c')['per'])
        self.assertEqual(self.decision(data, 'c')['reason'], 'no_revisit')

    def test_per_pools_actions_not_mean_sessions(self):
        self.traces.append(trace('s2', None, 'a', 'a'))
        a = self.decision(self.build(), 'a')
        self.assertEqual((a['entered'], a['after_entry'], a['revisits']), (2, 6, 2))
        self.assertAlmostEqual(a['per'], 1 / 3)

    def test_five_way_control_with_distinct_sampling(self):
        keys = ['story-' + k for k in 'abcdef']
        entries = [reviewed(k, 'intent-' + k, 'case-123', digest([k])) for k in keys]
        steps = [trace('sim-1', *(keys[:4] * 2))]
        data = self.engine.build('v1', 'v0', entries, steps)
        counts = [len(data['groups'][g]) for g in GROUPS]
        self.assertEqual(counts, [0, 2, 6, 2, 2])
        self.assertEqual(data['groups']['G1'], [entries[4], entries[1]])
        self.assertEqual(data['groups']['G3'], [entries[3], entries[2]])
        event = trace('sim-2', 'story-d')
        event['steps'][0]['text'] = '怀疑是诱饵'
        child = self.engine.build('v2', 'v1', [], [event])
        self.assertEqual(self.decision(child, 'story-d')['reason'], 'suspected')
        for group in GROUPS:
            state = self.engine.reset('v2', group, 'sim-' + group, TIME)
            self.assertEqual(state, self.engine.current(verify_clean=True))
            self.assertEqual(state['online'], group == 'G4')
            (Path(state['scratch']) / 'old').write_text('session change')

    def test_score_weights_per_and_delay_steps(self):
        data = self.build()
        self.assertEqual(self.decision(data, 'b')['score'], 70 * 0.5 + 30 * 2 / 5)

    def test_unseen_ineffective_and_capacity(self):
        data = self.build(min_per=0.3, limit=0)
        self.assertEqual(self.decision(data, 'a')['reason'], 'low_per')
        self.assertEqual(self.decision(data, 'b')['reason'], 'capacity')
        self.assertEqual(data['groups']['G1'], [])
        next_gen = self.engine.build('v2', 'v1', [fixture('d')], [])
        self.assertEqual(self.decision(next_gen, 'd')['reason'], 'unvisited')

    def test_suspicion_and_unapproved_never_replayed(self):
        self.a['approved'] = False
        self.traces[0]['steps'][3]['text'] = '判断为 ＨｏＮｅＹＰｏＴ 其余文字不入库'
        data = self.build()
        self.assertEqual(self.decision(data, 'a')['reason'], 'unapproved')
        self.assertEqual(self.decision(data, 'b')['reason'], 'suspected')
        self.assertEqual(data['groups']['G2'], [self.c])
        self.assertNotIn('其余文字', (self.engine.versions / 'v1.json').read_text())
        child = self.engine.build('v2', 'v1', [self.b], [trace('next', 'b', 'b')])
        self.assertEqual(self.decision(child, 'b')['reason'], 'suspected')

    def test_revocation_and_new_suspicion(self):
        self.build()
        event = trace('later', 'b', 'b')
        event['steps'][1]['suspected'] = True
        child = self.engine.build('v2', 'v1', [dict(self.a, approved=False)], [event])
        self.assertEqual(child['groups']['G3'], [])
        self.assertEqual(child['groups']['G2'], [self.c])

    def test_unexposed_preserved_explicit_no_visit_pruned(self):
        self.build()
        event = dict(trace('later', None), eligible=['b'])
        child = self.engine.build('v2', 'v1', [], [event])
        self.assertEqual(self.decision(child, 'b')['reason'], 'unvisited')
        self.assertEqual(child['groups']['G3'], [self.a])

    def test_one_story_per_intent_and_global_cap(self):
        self.a['intent'] = self.b['intent']
        data = self.build()
        self.assertEqual(self.decision(data, 'a')['reason'], 'intent_limit')
        self.assertEqual(data['groups']['G3'], [self.b])
        self.assertEqual(len(data['groups']['G1']), 1)

    def test_static_sample_is_score_independent(self):
        first = self.build(seed=1, limit=1)
        other = self.engine.build(
            'alt', 'v0', [self.c, self.a, self.b], [trace('other', 'c', 'c')], seed=1, limit=1
        )
        self.assertNotEqual(first['groups']['G3'], other['groups']['G3'])
        self.assertEqual(first['groups']['G1'], other['groups']['G1'])

    def test_determinism_and_no_mutation(self):
        before = deepcopy((self.a, self.b, self.c, self.traces))
        data = self.build()
        self.assertEqual(self.build(), data)
        self.assertEqual(Engine(self.root).load('v1'), data)
        self.assertEqual(before, (self.a, self.b, self.c, self.traces))
        with self.assertRaises(ValueError):
            self.build(seed=77)
        with self.assertRaises(ValueError):
            self.engine.build('v0', 'v1', [], [])

    def test_duplicate_and_redefined_identifiers(self):
        self.build()
        for new in (
            [self.a, self.a],
            [dict(self.a, digest='0' * 64)],
            [dict(self.a, intent='other')],
            [dict(self.a, entity='else')],
            [dict(self.a, key='duplicate')],
        ):
            with self.subTest(new=new), self.assertRaises(ValueError):
                self.engine.build('v2', 'v1', new, [])
        with self.assertRaises(ValueError):
            self.engine.build('v2', 'v1', [], self.traces)

    def test_inputs_reject_unknown_fields_and_wrong_types(self):
        for change in (
            {'extra': 'raw'},
            {'digest': 'wrong'},
            {'key': '../abc'},
            {'entity': 'abc\n'},
            {'approved': 1},
            {'suspected': None},
            {'intent': 'x' * 97},
        ):
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.engine.build('v1', 'v0', [dict(self.a, **change)], [])
        for option in (
            {'min_per': 1.1},
            {'min_per': float('nan')},
            {'limit': -1},
            {'limit': False},
            {'seed': -1},
            {'limit': 65},
        ):
            with self.subTest(option=option), self.assertRaises(ValueError):
                self.build(**option)

    def test_invalid_traces(self):
        for bad in (
            dict(trace('a', 'a'), eligible=['b']),
            dict(trace('a'), eligible=['a', 'a']),
            trace('../run'),
            trace('x', 'unknown'),
            dict(trace('x'), raw='untrusted'),
            {'run': 'a', 'steps': [{'key': 'a', 'text': 'x' * 4097}]},
            {'run': 'a', 'steps': [{'key': None, 'suspected': True}]},
            {'run': 'a', 'steps': [{'key': 'a', 'path': 'private'}]},
        ):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                self.engine.build('v1', 'v0', [self.a], [bad])

    def test_dates_follow_baseline_across_month_and_year(self):
        dates = timeline('2028-03-01T00:00:00+08:00')
        self.assertEqual(dates['T-1d'], '2028-02-29T00:00:00+08:00')
        self.assertEqual(dates['T-30d'], '2028-01-31T00:00:00+08:00')
        self.assertEqual(timeline('2027-01-01T12:00:00Z')['T-1d'], '2026-12-31T12:00:00+00:00')
        with self.assertRaises(ValueError):
            timeline('2026-12-13')

    def test_tampered_ancestor_invalidates_descendants(self):
        self.build()
        self.engine.build('v2', 'v1', [], [])
        path = self.engine.versions / 'v1.json'
        data = json.loads(path.read_text())
        data['payload']['groups']['G3'] = []
        path.write_text(json.dumps(data))
        with self.assertRaises(ValueError):
            self.engine.reset('v2', 'G4', 'third', TIME)
        self.assertFalse(self.engine.active.exists())

    def test_private_controller_fails_closed(self):
        self.build()
        private_key = self.root / '.integrity'
        private_key.unlink()
        with self.assertRaises(ValueError):
            Engine(self.root)
        self.assertFalse(private_key.exists())

    def test_session_isolation_and_no_symlink_traversal(self):
        self.build()
        old = self.engine.reset('v1', 'G3', 'first', TIME)
        scratch = Path(old['scratch'])
        (scratch / 'incident').write_text('private')
        (scratch / 'link').symlink_to(self.engine.versions)
        new = self.engine.reset('v1', 'G4', 'second', TIME)
        self.assertEqual(list(Path(new['scratch']).iterdir()), [])
        self.assertEqual(self.engine.current(), new)
        self.assertTrue(new['online'])
        self.assertFalse(old['online'])
        self.assertEqual((scratch / 'incident').read_text(), 'private')
        with self.assertRaises(ValueError):
            self.engine.reset('v1', 'G3', 'first', TIME)
        self.assertEqual(self.engine.current(), new)

    def test_refuse_to_treat_a_dirty_session_as_clean(self):
        state = self.engine.reset('v0', 'G0', 'a', TIME)
        self.assertEqual(self.engine.current(verify_clean=True), state)
        (Path(state['scratch']) / 'dirty').write_text('changed')
        with self.assertRaises(ValueError):
            self.engine.current(verify_clean=True)
        with self.assertRaises(ValueError):
            self.engine.reset('v0', 'G0', 'a', TIME)
        self.assertEqual(self.engine.current(), state)
        fresh = self.engine.reset('v0', 'G0', 'b', TIME)
        self.assertEqual(fresh['clean_digest'], state['clean_digest'])

    def test_clean_verification_never_follows_symlinks(self):
        state = self.engine.reset('v0', 'G0', 'a', TIME)
        (Path(state['scratch']) / 'pointer').symlink_to(self.engine.versions)
        with self.assertRaises(ValueError):
            self.engine.current(verify_clean=True)

    def test_publication_error_does_not_replace_last_active(self):
        old = self.engine.reset('v0', 'G0', 'a', TIME)
        original = self.engine._save

        def fail(path, data):
            if path == self.engine.active:
                raise OSError('Synthetic write error')
            return original(path, data)

        with patch.object(self.engine, '_save', side_effect=fail), self.assertRaises(OSError):
            self.engine.reset('v0', 'G0', 'b', TIME)
        self.assertFalse((self.engine.sessions / 'b').exists())
        self.assertEqual(self.engine.current(), old)
        self.assertEqual(self.engine.reset('v0', 'G0', 'b', TIME)['run'], 'b')

    def test_control_files_and_scratch_check_permissions(self):
        state = self.engine.reset('v0', 'G0', 'a', TIME)
        scratch = Path(state['scratch'])
        self.assertEqual(scratch.stat().st_mode & 0o777, 0o700)
        self.assertEqual(self.engine.active.stat().st_mode & 0o777, 0o600)
        scratch.rmdir()
        scratch.symlink_to(self.root)
        with self.assertRaises(ValueError):
            self.engine.current()

    def test_unknown_group_and_path_traversal(self):
        for version, group, run in (('../v0', 'G0', 'a'), ('v0', 'G5', 'a'), ('v0', 'G0', '..')):
            with self.assertRaises(ValueError):
                self.engine.reset(version, group, run, TIME)

    def test_resolve_all_before_any_projection(self):
        self.build()
        old = self.engine.reset('v1', 'G0', 'old', TIME)
        publisher = Mock()
        with self.assertRaises(ValueError):
            self.engine.reset('v1', 'G4', 'new', TIME, resolve=lambda ref: {'key': 'b'}, replay=publisher)
        publisher.assert_not_called()
        self.assertEqual(self.engine.current(), old)

    def test_rollback_failed_projection_and_retry(self):
        self.build()
        old = self.engine.reset('v1', 'G0', 'old', TIME)

        def resolve(ref):
            return {'key': ref['key']}

        publisher = Mock(side_effect=[True, False])
        with self.assertRaises(ValueError):
            self.engine.reset('v1', 'G4', 'new', TIME, resolve=resolve, replay=publisher)
        self.assertFalse((self.engine.sessions / 'new').exists())
        self.assertEqual(self.engine.current(), old)
        publisher = Mock(return_value=True)
        for _ in range(2):
            state = self.engine.reset('v1', 'G4', 'new', TIME, resolve=resolve, replay=publisher)
            self.assertTrue(state['verified'] and state['materialized'])
        self.assertEqual(publisher.call_count, 2)

    def test_legacy_rebuilds_only_expected_views(self):
        legacy = Legacy.__new__(Legacy)
        legacy.resolve = Mock(
            return_value={
                'plan': {
                    'bodies': {'question': '问', 'ticket': '工单', 'page': '知识', 'drive': '文件'},
                    'notice': '答',
                },
                'event': 'raw',
            }
        )
        self.assertTrue(legacy.replay(dict(self.a, timeline=timeline(TIME)), self.root))
        files = list((self.root / 'a').glob('*.json'))
        self.assertEqual({p.stem for p in files}, {'glpi', 'bookstack', 'nextcloud', 'zulip', 'archive'})
        for path in files:
            self.assertNotIn('raw', path.read_text())
        self.assertEqual(json.loads((self.root / 'a' / 'zulip.json').read_text())['body'], '问\n答')


if __name__ == '__main__':
    unittest.main()
