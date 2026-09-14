import itertools
import unittest
from pact_artifact.data.benchmark.concurrent_swe.workload_revision.core import metrics
from pact_artifact.data.benchmark.concurrent_swe.workload_revision.search import clique_cover, check_certificate, infeasibility, search_job


class SearchTests(unittest.TestCase):
    def test_certificate_exhaustive_small_population(self):
        # Every nonempty subset of three files is a task footprint.
        footprints = [set(c) for n in (1, 2, 3) for c in itertools.combinations("xyz", n)]
        targets = {str(i): f for i, f in enumerate(footprints)}
        cover = clique_cover(targets)
        self.assertTrue(check_certificate(targets, cover))
        for n in range(2, 8):
            achieved = {metrics(list(ids), targets)["tier"] for ids in itertools.combinations(targets, n)}
            for tier in ("LOW", "MEDIUM", "HIGH"):
                proof = infeasibility(targets, n, tier, cover)
                if proof["proven"]:
                    self.assertNotIn(tier, achieved)

    def test_certificate_cannot_accept_non_clique_or_missing_task(self):
        targets = {"a": {"x"}, "b": {"y"}}
        self.assertFalse(check_certificate(targets, [{"shared_file": "x", "task_ids": ["a", "b"]}]))
        self.assertFalse(check_certificate(targets, [{"shared_file": "x", "task_ids": ["a"]}]))

    def test_deterministic_bounded_search_is_not_infeasibility(self):
        job = {"targets": {str(i): ["x"] for i in range(8)}, "N": 4, "tier": "LOW",
               "repository_id": "r", "base_commit_full": "a" * 40, "seed": 42,
               "status": "PENDING", "budget": {"restarts": 2, "swap_proposals_per_restart": 3,
                   "max_candidates_per_job": 10, "max_seconds_per_repository": 10}}
        a, b = search_job(job), search_job(job)
        self.assertEqual(a["candidates"], b["candidates"])
        self.assertEqual(a["candidates_evaluated"], b["candidates_evaluated"])
        self.assertEqual(a["status"], "SEARCH_EXHAUSTED_WITHIN_BUDGET")


if __name__ == "__main__":
    unittest.main()
