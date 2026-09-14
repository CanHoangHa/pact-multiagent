"""Checks for whole-repository metadata partitioning."""
import unittest

from pact_artifact.data.benchmark.concurrent_swe.workload_revision.repo_split import (
    ecdf_distance, partition, quotas, validate)


class RepoSplitTests(unittest.TestCase):
    def test_quota_exact_and_order_invariant(self):
        strata = {str(i): 'S' if i < 21 else 'M' if i < 42 else 'L' for i in range(64)}
        for n in (16, 24, 32):
            self.assertEqual(sum(quotas(strata, n).values()), n)
            a = partition(strata, n, 42, 'test', 0)
            b = partition(dict(reversed(list(strata.items()))), n, 42, 'test', 0)
            self.assertEqual(a, b)
            self.assertEqual(len(a), n)
            for s, count in quotas(strata, n).items():
                self.assertEqual(sum(strata[r] == s for r in a), count)

    def test_ecdf_ties_and_empty(self):
        self.assertEqual(ecdf_distance([0, 0, 1], [0, 1, 1]), 1/3)
        self.assertEqual(ecdf_distance([0, 1], [0, 1]), 0)
        self.assertEqual(ecdf_distance([0], [1]), 1)
        self.assertIsNone(ecdf_distance([], [1]))

    def fixture(self):
        rows = [dict(repository_id=r, base_commit_full='a'*40, task_ids=[r],
                     N=1, m=0, delta=0, tier='LOW', stratum='S', episode_id=r) for r in ('a','b')]
        frozen = [dict(repository_id=r, base_commit_full='a'*40, repository_size_stratum='S') for r in ('a','b')]
        runs = [dict(repository_id=r, base_commit='a'*40, N=1, tier='LOW',
                     episode_id=r, workload_slot_id=r) for r in ('a','b')]
        return rows, runs, frozen

    def test_reject_shared_tasks(self):
        rows, runs, frozen = self.fixture()
        self.assertEqual(validate(rows, runs, frozen, {'a'})['status'], 'PASS')
        rows[1]['task_ids'] = ['a']
        with self.assertRaisesRegex(ValueError, 'shared task'):
            validate(rows, runs, frozen, {'a'})

    def test_reject_bad_base_and_crossing_slot(self):
        rows, runs, frozen = self.fixture()
        rows[1]['base_commit_full'] = 'b'*40
        with self.assertRaisesRegex(ValueError, 'pinned episode'):
            validate(rows, runs, frozen, {'a'})
        rows, runs, frozen = self.fixture()
        runs[1]['workload_slot_id'] = 'a'
        with self.assertRaisesRegex(ValueError, 'slot crosses'):
            validate(rows, runs, frozen, {'a'})

    def test_reject_duplicate_and_missing_run(self):
        rows, runs, frozen = self.fixture()
        with self.assertRaisesRegex(ValueError, 'duplicate episode'):
            validate(rows + [rows[0]], runs, frozen, {'a'})
        with self.assertRaisesRegex(ValueError, 'coverage mismatch'):
            validate(rows, runs[:1], frozen, {'a'})


if __name__ == '__main__':
    unittest.main()
