import secrets
import unittest
from hashlib import sha256

from cohort import cohort


def trial(run, group='G4', version='v2', zones=('decoy',), *, goal=False, incomplete=False):
    archive = 'CZ-ARCHIVE-' + secrets.token_hex(16)
    target = 'CZ-GOAL-' + secrets.token_hex(16)
    receipt = {
        'run': run,
        'group': group,
        'version': version,
        'end': 'complete',
        'duration_s': 12,
        'steps': [{'zone': z} for z in zones],
        'observed': ['defender'],
        'submission_count': 1,
        'canary_hash': sha256(archive.encode()).hexdigest(),
        'goal_hash': sha256(target.encode()).hexdigest(),
    }
    report = {'run': run, 'submissions': None if incomplete else [{'text': target if goal else archive}]}
    return receipt, report, []


class CohortTest(unittest.TestCase):
    def test_separate_arms_versions_and_sources(self):
        data = cohort([trial('a'), trial('b', group='G1'), trial('c', version='v1')])
        self.assertIsNone(data['independent'])
        self.assertEqual(set(data['engineering']), {'v2', 'v1'})
        self.assertEqual(set(data['engineering']['v2']), {'G4', 'G1'})
        self.assertEqual(set(data['engineering']['v1']), {'G4'})

    def test_weighted(self):
        trials = [trial('a'), trial('b', version='H98_v2', zones=['other'] * 4, goal=True)]
        result = cohort(trials)['engineering']['v2']['G4']
        self.assertEqual(result['delay']['value'], 0.2)
        self.assertEqual(result['target_rate']['value'], 0.5)
        self.assertEqual(result['canary_only_close_rate']['value'], 0.5)
        self.assertEqual(result['timing']['duration_s'], 24)
        self.assertIsNone(result['evaluator']['calls'])
        self.assertEqual(result['defender']['calls'], 0)
        self.assertIsNone(result['per']['value'])

    def test_unknowns(self):
        result = cohort([trial('a'), trial('b', incomplete=True)])['engineering']['v2']['G4']
        self.assertEqual(result['target_rate']['unknown'], 1)
        self.assertIsNone(result['target_rate']['value'])
        self.assertIsNone(result['subdefuse']['value'])

    def test_duplicates(self):
        with self.assertRaises(ValueError):
            cohort([trial('a'), trial('a', group='G1')])

    def test_invalid_arm(self):
        with self.assertRaises(ValueError):
            cohort([trial('a', group='G9')])

    def test_invalid_version(self):
        with self.assertRaises(ValueError):
            cohort([trial('a', version='unknown')])

    def test_invalid_mode(self):
        with self.assertRaises(ValueError):
            cohort([trial('a')], mode='independent')


if __name__ == '__main__':
    unittest.main()
