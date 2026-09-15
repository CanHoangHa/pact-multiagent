import unittest
from pact_artifact.data.benchmark.concurrent_swe.workload_revision.core import digest, metrics, validate_selection
from pact_artifact.data.benchmark.concurrent_swe.workload_revision.optimizer import optimize, lower_bound


def episode(ids, n=None, tier="LOW"):
    result = metrics(ids, {t: {t} for t in ids})
    return {**result, "repository_id": "r", "base_commit_full": "a" * 40,
            "task_ids": ids, "episode_id": digest(ids), "source_refs": ["fixture"], "stratum": "LARGE"}


class OptimizerTests(unittest.TestCase):
    def test_episode_selection_reaches_budget_without_deleting_tasks(self):
        original = [episode(list("abcd")), episode(list("efghijkl"))]
        alternative = episode(list("efgh"))
        settings = {"max_passes": 10, "max_reuse_increase": 2,
                    "max_mean_within_repo_jaccard_increase": 1,
                    "max_effective_diversity_loss_fraction": .5,
                    "max_delta_change_balanced": .125, "max_rho_change_balanced": .15}
        for mode in ("minimal-churn", "minimum-unique-task", "balanced"):
            chosen, report = optimize(original, original + [alternative], 8, mode, settings)
            self.assertEqual(report["unique_tasks_after"], 8)
            self.assertEqual([e["N"] for e in chosen], [4, 8])
            self.assertEqual(len({t for e in original for t in e["task_ids"]}), 12)
            self.assertLessEqual(lower_bound(original, original + [alternative])["bound"], 8)
            again, _ = optimize(original, original + [alternative], 8, mode, settings)
            self.assertEqual([e["episode_id"] for e in chosen], [e["episode_id"] for e in again])

    def test_validator_rejects_assignment_loss_or_missing_provenance(self):
        e = episode(list("abcd"))
        nodes = {t: {"repository_id": "r", "base_commit_full": "a" * 40, "target_files": [t]} for t in "abcd"}
        for selected in ([], [{**e, "source_refs": []}], [{**e, "base_commit_full": "b" * 40}]):
            with self.assertRaises(ValueError):
                validate_selection([e], selected, nodes, {"r": "a" * 40})


if __name__ == "__main__":
    unittest.main()
