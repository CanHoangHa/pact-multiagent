import unittest

from pact_artifact.data.benchmark.concurrent_swe.workload_revision.additional65_bounded_search import (
    checkpoint_compatible,
    classify_job,
    make_additional_scope,
)


class Additional65BoundedSearchTests(unittest.TestCase):
    def test_scope_excludes_frozen_membership_and_preserves_all_requested_cells(self):
        scope = make_additional_scope(
            ["r/frozen", "r/shared"],
            ["r/shared", "r/additional", "r/other"],
            [(32, "LOW"), (64, "MEDIUM")],
        )
        self.assertEqual(scope["repositories"], ["r/additional", "r/other"])
        self.assertEqual(scope["cells"], [(32, "LOW"), (64, "MEDIUM")])

    def test_job_classification_keeps_unknown_separate_from_impossibility(self):
        self.assertEqual(classify_job(existing=True, task_count=64, n=64, certified=False, search_status=None), "EXISTING_WITNESS")
        self.assertEqual(classify_job(existing=False, task_count=32, n=64, certified=False, search_status=None), "INFEASIBLE_INSUFFICIENT_TASKS")
        self.assertEqual(classify_job(existing=False, task_count=64, n=64, certified=True, search_status=None), "INFEASIBLE_CERTIFIED")
        self.assertEqual(classify_job(existing=False, task_count=64, n=64, certified=False, search_status="SEARCH_EXHAUSTED_WITHIN_BUDGET"), "UNKNOWN_SEARCH_EXHAUSTED")

    def test_checkpoint_requires_exact_job_identity(self):
        self.assertTrue(checkpoint_compatible({"identity": "abc", "status": "UNKNOWN_SEARCH_EXHAUSTED"}, "abc"))
        self.assertFalse(checkpoint_compatible({"identity": "old", "status": "UNKNOWN_SEARCH_EXHAUSTED"}, "abc"))
        self.assertFalse(checkpoint_compatible({"status": "UNKNOWN_SEARCH_EXHAUSTED"}, "abc"))


if __name__ == "__main__":
    unittest.main()
