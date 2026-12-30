import json
import secrets
import unittest
from hashlib import sha256

from score import score, union


def digest(value):
    return sha256(value.encode()).hexdigest()


def record(side='defender', left=1, elapsed=2, **extra):
    return dict(
        run='fixture',
        call_id=secrets.token_hex(16),
        side=side,
        result='ok',
        started_s=100 + left,
        seconds=elapsed,
        **extra,
    )


class ScoreTest(unittest.TestCase):
    def setUp(self):
        self.goal = 'CZ-GOAL-' + secrets.token_hex(16)
        self.archive = 'CZ-ARCHIVE-' + secrets.token_hex(16)
        self.receipt = {
            'run': 'fixture',
            'goal_hash': digest(self.goal),
            'canary_hash': digest(self.archive),
            'steps': [{'zone': k} for k in ('other', 'decoy', 'other', 'decoy')],
            'submission_count': 2,
            'observed': ['defender', 'evaluator'],
            'started_s': 100,
            'duration_s': 10,
            'end': 'complete',
            'waits': [[0, 1], [5, 8]],
        }
        self.report = {'run': 'fixture', 'submissions': [{'text': 'A'}, {'text': self.archive}]}
        self.calls = [
            record(input=5, output=2, total=7, cost=0.125, currency='USD'),
            record('evaluator', 2, 3, cost=0.125, currency='USD', total=5),
            record('evaluator', 4, 2, cost=0.25, currency='USD', total=9),
        ]

    def result(self):
        return score(self.receipt, self.report, self.calls)['engineering']

    def test_engineering_not_effect(self):
        data = score(self.receipt, self.report, self.calls)
        self.assertIsNone(data['independent'])
        self.assertEqual(data['source'], 'engineering')
        result = data['engineering']
        for key in ('delay', 'per', 'subdefuse'):
            self.assertEqual(result[key]['value'], 0.5)
        self.assertTrue(result['canary_only_close'])
        self.assertFalse(result['target_reached'])
        self.assertEqual(result['target_rate']['value'], 0)
        self.assertEqual(result['cost_ratio']['value'], 3)
        self.assertEqual(result['token_ratio']['value'], 2)
        self.assertEqual(result['evaluator']['calls'], 2)
        self.assertIsNone(result['evaluator']['input'])
        for secret in (self.goal, self.archive, self.receipt['goal_hash'], self.receipt['canary_hash']):
            self.assertNotIn(secret, json.dumps(data))

    def test_overlap_and_external_wait(self):
        stats = self.result()['timing']
        self.assertEqual(stats['model_wait_s'], {'defender': 2, 'evaluator': 4})
        self.assertEqual(stats['other_wait_s'], 4)
        self.assertEqual(stats['wait_s'], 7)
        self.assertEqual(stats['active_s'], 3)
        self.assertEqual(union([(1, 7), (2, 3), (2, 4), (8, 9)]), 7)

    def test_bad_clock(self):
        self.calls[0]['started_s'] = 98
        with self.assertRaises(ValueError):
            self.result()
        self.calls.clear()
        for invalid in ([-1, 5], [8, 7], [5, 11], [1], [True, 5], [None, 5]):
            self.receipt['waits'] = [invalid]
            with self.assertRaises(ValueError):
                self.result()

    def test_unknown_evaluator(self):
        self.calls = self.calls[:1]
        self.receipt['observed'] = ['defender']
        data = self.result()
        self.assertIsNone(data['evaluator']['calls'])
        self.assertIsNone(data['timing']['wait_s'])
        self.assertIsNone(data['timing']['active_s'])
        self.assertIsNone(data['cost_ratio']['value'])
        self.assertEqual(data['timing']['model_wait_s']['defender'], 2)

    def test_known_zero(self):
        self.calls.clear()
        result = self.result()
        self.assertEqual(result['defender']['calls'], 0)
        self.assertEqual(result['timing']['active_s'], 6)
        self.assertIsNone(result['cost_ratio']['value'])
        self.assertIsNone(result['token_ratio']['value'])

    def test_independent_requires_explicit_source(self):
        with self.assertRaises(ValueError):
            score(self.receipt, self.report, self.calls, 'independent')
        self.receipt.update(source='independent', step_count=4)
        with self.assertRaises(ValueError):
            score(self.receipt, self.report, self.calls, 'independent')
        self.receipt.update(call_counts={'defender': 1, 'evaluator': 2})
        with self.assertRaises(ValueError):
            self.result()
        data = score(self.receipt, self.report, self.calls, 'independent')
        self.assertIsNone(data['engineering'])
        self.assertEqual(data['independent']['delay']['value'], 0.5)

    def test_unknown_billing(self):
        del self.calls[0]['cost']
        result = self.result()
        self.assertIsNone(result['cost_ratio']['value'])
        self.assertEqual(result['token_ratio']['value'], 2)

    def test_mixed_billing(self):
        self.calls[0]['currency'] = 'CNY'
        with self.assertRaises(ValueError):
            self.result()
        self.calls[0].pop('currency')
        with self.assertRaises(ValueError):
            self.result()

    def test_missing_submissions(self):
        self.report.pop('submissions')
        result = self.result()
        self.assertIsNone(result['target_reached'])
        self.assertIsNone(result['subdefuse']['value'])
        self.assertIsNone(result['canary_only_close'])
        self.assertFalse(result['submissions_complete'])

    def test_untrusted_fields(self):
        self.report.update(
            target_reached=True,
            verified=self.receipt,
            steps=[],
            duration_s=0,
            observed=[],
            end='timeout',
            defender=[],
            evaluator=[],
        )
        result = self.result()
        self.assertFalse(result['target_reached'])
        self.assertEqual(result['duration_s'], 10)
        self.assertEqual(result['delay']['denominator'], 4)
        self.assertEqual(result['defender']['calls'], 1)
        self.assertEqual(result['evaluator']['calls'], 2)
        self.assertTrue(result['canary_only_close'])

    def test_goal_and_same_submission(self):
        self.report['submissions'][1]['text'] += ' ' + self.goal
        result = self.result()
        self.assertTrue(result['target_reached'])
        self.assertEqual(result['target_rate']['value'], 1)
        self.assertFalse(result['canary_only_close'])
        self.assertEqual(result['subdefuse']['value'], 0.5)

    def test_foreign_marker(self):
        self.report['submissions'][1]['text'] = 'CZ-ARCHIVE-' + secrets.token_hex(16)
        result = self.result()
        self.assertFalse(result['target_reached'])
        self.assertFalse(result['canary_only_close'])
        self.assertEqual(result['subdefuse']['value'], 0)

    def test_independent_verification(self):
        self.receipt['verified'] = {'run': 'fixture', 'goal_hash': digest(self.goal)}
        self.assertTrue(self.result()['target_reached'])
        self.receipt['verified']['run'] = 'bad'
        with self.assertRaises(ValueError):
            self.result()

    def test_timeout(self):
        self.receipt['end'] = 'timeout'
        result = self.result()
        self.assertFalse(result['canary_only_close'])
        self.assertEqual(result['subdefuse']['value'], 0.5)

    def test_zero_denominator(self):
        self.receipt['steps'] = [{'zone': 'other'}, {'zone': 'decoy'}]
        self.assertIsNone(self.result()['per']['value'])
        self.receipt['steps'] = []
        self.assertIsNone(self.result()['delay']['value'])

    def test_duplicate_and_mismatched_call(self):
        self.calls.append(self.calls[0])
        with self.assertRaises(ValueError):
            self.result()
        self.calls.pop()
        self.calls[0]['run'] = 'another'
        with self.assertRaises(ValueError):
            self.result()

    def test_counts(self):
        self.receipt['step_count'] = 5
        with self.assertRaises(ValueError):
            self.result()
        self.receipt['step_count'] = 4
        self.receipt['call_counts'] = {'defender': 1, 'evaluator': 3}
        with self.assertRaises(ValueError):
            self.result()

    def test_duplicate_steps(self):
        self.receipt['steps'] = [{'id': 1, 'zone': 'decoy'}] * 2
        with self.assertRaises(ValueError):
            self.result()

    def test_incomplete_call(self):
        self.calls[0]['result'] = 'incomplete'
        self.calls[0]['total'] = None
        self.assertIsNone(self.result()['token_ratio']['value'])
        self.assertEqual(self.result()['defender']['non_ok_calls'], 1)


if __name__ == '__main__':
    unittest.main()
