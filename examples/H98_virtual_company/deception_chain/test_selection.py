"""Synthetic change selection tests with no file, service or model access."""

import unittest
from copy import deepcopy

from selection import select


def sample(name, **changes):
    entry = {
        'key': 'H98-' + name,
        'notice': '请按门店编号与对应营业日核对明细。',
        'category': 'refund',
        'hits': 1,
        'seconds': 30.0,
        'approved': True,
        'suspected': False,
        'offset': -3600,
        'digest': 'a' * 64,
    }
    return {**entry, **changes}


class SelectionTest(unittest.TestCase):
    def test_new_and_legacy_keys_rank_together(self):
        legacy = sample('a')
        current = sample('b', key='ops-rf-1234567890', category='reconcile', hits=2)
        self.assertEqual(select([], [legacy, current])[0], [current, legacy])
        for key in ('ops-', 'ops-X', 'ops-' + '1' * 49, 'H98-' + '1' * 57):
            with self.assertRaises(ValueError):
                select([], [dict(current, key=key)])

    def test_review_and_followup_required_even_for_high_scores(self):
        rows = [
            sample('a', approved=False, hits=1000),
            sample('b', suspected=True, hits=50),
            sample('c', hits=0, seconds=86400),
            sample('d', seconds=0),
        ]
        entries, decisions = select([], rows)
        self.assertEqual(entries, rows[-1:])
        reasons = {r['key']: r['reason'] for r in decisions}
        self.assertEqual(
            reasons,
            {'H98-a': 'unapproved', 'H98-b': 'suspected', 'H98-c': 'no_followup', 'H98-d': 'selected'},
        )
        self.assertEqual(sum(d['decision'] == 'keep' for d in decisions), len(entries))
        for item in decisions:
            self.assertEqual(set(item), {'key', 'score', 'decision', 'reason'})

    def test_category_and_global_limits(self):
        old = sample('old', seconds=1)
        upgrade = sample('new', seconds=2)
        other = sample('other', category='reconcile', hits=2)
        entries, decisions = select([old], [other, upgrade])
        self.assertEqual(entries, [other, upgrade])
        self.assertEqual(decisions[-1]['reason'], 'category_limit')
        entries, decisions = select([old], [other, upgrade], limit=1)
        self.assertEqual(entries, [other])
        self.assertEqual(decisions[1]['reason'], 'capacity')
        self.assertEqual(select([], [other], 0)[0], [])
        self.assertEqual(select([], []), ([], []))

    def test_balanced_score(self):
        rows = [
            sample('a'),
            sample('b', hits=2),
            sample('c', seconds=80),
            sample('d', hits=10**9, seconds=10**9),
        ]
        _, decisions = select([], rows)
        points = {d['key']: d['score'] for d in decisions}
        self.assertEqual(points['H98-a'], 50)
        self.assertGreater(points['H98-b'], points['H98-a'])
        self.assertGreater(points['H98-c'], points['H98-a'])
        self.assertLessEqual(points['H98-d'], 100)

    def test_stable_ties_preserve_incumbent_and_inputs(self):
        old, choices = sample('z'), [sample('a'), sample('b')]
        before = deepcopy([old, choices])
        result = select([old], choices)
        self.assertEqual(result, select([old], list(reversed(choices))))
        self.assertEqual(result[0], [old])
        result[0][0]['hits'] = 0
        self.assertEqual([old, choices], before)
        self.assertEqual(select([], list(reversed(choices)))[0], choices[:1])

    def test_a_matching_change_is_updated_or_revoked(self):
        old = sample('a', offset=-86400)
        update = sample('a', offset=0, hits=9)
        self.assertEqual(select([old], [update])[0], [update])
        entries, decisions = select([old], [sample('a', approved=False)])
        self.assertEqual(entries, [])
        self.assertEqual(len(decisions), 1)
        self.assertEqual(decisions[0]['reason'], 'unapproved')
        with self.assertRaises(ValueError):
            select([old], [sample('a', digest='b' * 64)])
        with self.assertRaises(ValueError):
            select([], [old, update])

    def test_invalid_fields_are_rejected(self):
        for fields in (
            {'unknown': 'extra'},
            {'offset': -86401},
            {'offset': 1},
            {'offset': True},
            {'hits': True},
            {'hits': -1},
            {'seconds': -1},
            {'seconds': float('nan')},
            {'seconds': float('inf')},
            {'category': 'other'},
            {'approved': 1},
            {'suspected': 'no'},
            {'digest': 'A' * 64},
            {'key': '../anything'},
            {'notice': '请核对\n明细'},
            {'notice': '请查看 https://example.invalid'},
            {'notice': '请访问 example.invalid'},
            {'notice': '请核对' * 100},
        ):
            with self.subTest(fields=fields), self.assertRaises(ValueError):
                select([], [sample('a', **fields)])
        for limit in (-1, False, 0.2):
            with self.assertRaises(ValueError):
                select([], [], limit)


if __name__ == '__main__':
    unittest.main()
