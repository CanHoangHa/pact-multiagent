import unittest

from pact_artifact.data.benchmark.concurrent_swe.workload_revision.repo_size_representation_audit import (
    classify,
    metrics,
)


class RepoSizeRepresentationAuditTests(unittest.TestCase):
    def test_metrics_recompute_tier_boundaries(self):
        self.assertEqual(metrics([['a'], ['a'], ['b'], ['c']])[:3], (2, 1, 0.5))
        self.assertEqual(metrics([['a'], ['b'], ['c'], ['d']])[4], 'LOW')
        self.assertEqual(metrics([['a'], ['a'], ['b'], ['c']])[4], 'MEDIUM')
        self.assertEqual(metrics([['a'], ['a'], ['a'], ['a']])[4], 'HIGH')

    def test_status_keeps_unknown_separate_from_certified(self):
        self.assertEqual(classify('r', 64, 'LOW', False, False, False, 64, True, True),
                         ('INFEASIBLE_CERTIFIED', 'D'))
        self.assertEqual(classify('r', 64, 'MEDIUM', False, False, False, 64, False, True),
                         ('UNKNOWN_SEARCH_EXHAUSTED', 'E'))
        self.assertEqual(classify('r', 64, 'LOW', False, False, False, 32, False, True),
                         ('INFEASIBLE_INSUFFICIENT_TASKS', 'C'))

    def test_cause_classes_distinguish_frozen_and_additional_support(self):
        self.assertEqual(classify('r', 32, 'LOW', False, True, False, 64, False, True)[1], 'A')
        self.assertEqual(classify('r', 32, 'LOW', False, False, True, 64, False, True)[1], 'B')
        self.assertEqual(classify('r', 32, 'LOW', True, True, False, 64, False, True)[1], 'OBSERVED_IN_CANDIDATE')


if __name__ == '__main__':
    unittest.main()
