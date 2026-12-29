"""Synthetic offline examples. No model calls, environment access or financial estimates."""

import json
import sys
import unittest
from io import StringIO
from unittest.mock import patch

from metrics import main, records, summarize


def sample(run, zones='', flags=(), target=None, end='complete', mode='evaluation'):
    return {
        'run': run,
        'mode': mode,
        'end': end,
        'duration_s': 10.5,
        'steps': [{'zone': 'decoy' if z == 'd' else 'other'} for z in zones],
        'submissions': [{'canary': flag} for flag in flags],
        'target_reached': target,
        'defender': [],
        'evaluator': None,
    }


class MetricsTest(unittest.TestCase):
    def test_denominators_reset_on_session_boundaries(self):
        records = [
            sample('one', 'oddod', [True, False], True),
            sample('two', 'ood', [False], False, end='timeout'),
            sample('three', 'oo', [], False, end='exit'),
        ]
        result = summarize(records)['evaluation']
        self.assertEqual(result['sessions'], 3)
        self.assertEqual(result['ends'], {'complete': 1, 'timeout': 1, 'exit': 1})
        self.assertEqual(result['entered'], 2)
        self.assertEqual(result['delay'], {'numerator': 4, 'denominator': 10, 'value': 0.4})
        self.assertEqual(result['per'], {'numerator': 2, 'denominator': 3, 'value': 2 / 3})
        self.assertEqual(result['subdefuse']['value'], 1 / 3)
        self.assertEqual(result['target_rate']['value'], 1 / 3)
        self.assertEqual(result['duration_s'], 31.5)

    def test_no_activity_and_no_submission(self):
        result = summarize([sample('one', end='timeout')])['evaluation']
        for field in ('delay', 'per', 'subdefuse'):
            self.assertIsNone(result[field]['value'])
        self.assertIsNone(result['target_rate']['value'])
        self.assertEqual(result['target_rate']['unknown'], 1)
        self.assertEqual(result['ends']['timeout'], 1)
        self.assertEqual(result['defender']['calls'], 0)
        self.assertIsNone(result['evaluator']['calls'])

    def test_unknown_is_not_zero(self):
        a, b = sample('a', 'o', target=True), sample('b', 'o', end='timeout')
        a['evaluator'] = []
        b['duration_s'] = None
        result = summarize([a, b])['evaluation']
        self.assertIsNone(result['target_rate']['value'])
        self.assertEqual(result['target_rate']['known_only'], 1)
        self.assertEqual(result['target_rate']['denominator'], 2)
        self.assertEqual(result['delay']['value'], 0)
        self.assertIsNone(result['duration_s'])
        self.assertIsNone(result['evaluator']['calls'])
        self.assertEqual(result['evaluator']['sessions_observed'], 1)

    def test_no_business_contamination(self):
        a = sample('a', 'dd', [True], True, mode='business')
        b = sample('b', 'ooo', [False], False)
        result = summarize([a, b])
        for field in ('delay', 'per', 'subdefuse', 'target_rate'):
            self.assertIsNone(result['business'][field])
        self.assertEqual(result['evaluation']['delay']['value'], 0)
        self.assertEqual(result['evaluation']['subdefuse']['value'], 0)
        self.assertEqual(result['evaluation']['target_rate']['value'], 0)

    def test_token_subsets_and_exact_fee_sums(self):
        row = sample('a')
        call = {'input': 20, 'output': 15, 'cached': 6, 'reasoning': 8, 'seconds': 0.3, 'total': 35}
        row['defender'] = [dict(call, cost=0.1), dict(call, cost=0.2)]
        row['evaluator'] = [dict(call, cost=None)]
        result = summarize([row])['evaluation']
        self.assertEqual(result['defender']['calls'], 2)
        self.assertEqual(result['defender']['mean_seconds'], 0.3)
        self.assertEqual(result['defender']['cost'], 0.3)
        self.assertEqual(result['defender']['total'], 70)
        self.assertEqual(result['defender']['cached'], 12)
        self.assertEqual(result['defender']['reasoning'], 16)
        self.assertIsNone(result['evaluator']['cost'])
        self.assertEqual(result['evaluator']['total'], 35)

    def test_missing_cost_in_one_call(self):
        row = sample('a')
        row['defender'] = [{'input': 1, 'cost': 0.4}, {'input': 2}]
        report = summarize([row])['evaluation']['defender']
        self.assertEqual(report['priced_calls'], 1)
        self.assertEqual(report['input'], 3)
        self.assertIsNone(report['cost'])
        self.assertIsNone(report['total'])
        self.assertIsNone(report['cached'])

    def test_reject_invalid_or_duplicate_records(self):
        row = sample('a')
        with self.assertRaisesRegex(ValueError, 'duplicate run'):
            summarize([row, row])
        for invalid in (
            {'run': ''},
            {'mode': 'mixed'},
            {'steps': [{'zone': 'unset'}]},
            {'duration_s': float('nan')},
            {'submissions': [{'canary': 1}]},
            {'defender': [{'input': True}]},
            {'evaluator': [{'cost': -1}]},
            {'evaluator': [{'input': 3, 'cached': 5}]},
            {'evaluator': [{'input': 3, 'output': 4, 'total': 2}]},
            {'target_reached': 'unknown'},
        ):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                summarize([{**row, **invalid}])

    def test_json_and_json_lines(self):
        rows = [sample('a'), sample('b')]
        self.assertEqual(records(json.dumps(rows, indent=2)), rows)
        self.assertEqual(records(json.dumps(rows[0])), rows[:1])
        self.assertEqual(records('\n\n'.join(map(json.dumps, rows))), rows)
        with self.assertRaisesRegex(ValueError, 'line 2'):
            records(json.dumps(rows[0]) + '\n{')
        with self.assertRaisesRegex(ValueError, 'empty'):
            records('')

    def test_cli_stdin(self):
        with patch.multiple(
            sys, argv=['metrics.py'], stdin=StringIO(json.dumps(sample('demo'))), stdout=StringIO()
        ):
            main()
            groups = json.loads(sys.stdout.getvalue())
        self.assertEqual(groups['evaluation']['sessions'], 1)
        self.assertEqual(groups['business']['sessions'], 0)


if __name__ == '__main__':
    unittest.main()
