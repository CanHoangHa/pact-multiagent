"""Cross-module invariants and small exact oracles for reported bounds."""
import itertools
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from pact_artifact.data.benchmark.concurrent_swe.workload_revision.analysis import quantiles, actual_delta_sensitivity
from pact_artifact.data.benchmark.concurrent_swe.workload_revision.audit import normalized_source
from pact_artifact.data.benchmark.concurrent_swe.workload_revision.core import (digest, metrics, read_rows,
    validate_episode, write_json, read_json, write_rows, reuse_audit)
from pact_artifact.data.benchmark.concurrent_swe.workload_revision.optimizer import lower_bound, remap_runs


def make(ids, repo="r"):
    return {**metrics(ids, {t: {t} for t in ids}), "task_ids": ids,
            "repository_id": repo, "base_commit_full": "a" * 40,
            "episode_id": digest(ids), "source_refs": ["fixture"],
            "stratum": "LARGE", "source_weight": 1}


class IntegrationTests(unittest.TestCase):
    def test_finite_pool_lower_bound_against_exhaustive_optimum(self):
        group1 = [make(list("abcd")), make(list("efgh")), make(list("ijkl"))]
        group2 = [make(list("abcdefgh")), make(list("efghijkl"))]
        original = [group1[0], group2[0]]
        pool = group1 + group2
        exact = min(len(set(a["task_ids"]) | set(b["task_ids"])) for a, b in itertools.product(group1, group2))
        self.assertLessEqual(lower_bound(original, pool)["bound"], exact)

    def test_parquet_roundtrip_and_slot_multiplicity(self):
        a, b = make(list("abcd")), make(list("cdefghij"))
        episodes = [a, b]
        slots = [{"episode_id": e["episode_id"], "seed_slot": seed} for e in episodes for seed in range(6)]
        summary, tasks, _ = reuse_audit(episodes, slots)
        self.assertEqual(summary["unique_tasks"], 10)
        self.assertEqual(summary["tasks_multiple_seed_slots"], 10)
        self.assertEqual(next(r for r in tasks if r["task_id"] == "c")["workload_slot_reuse"], 12)
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "episodes.parquet"
            write_rows(path, episodes)
            self.assertEqual(read_rows(path), episodes)
            write_json(Path(temp) / "checkpoint.json", {"identity": digest(episodes), "rows": episodes})
            self.assertEqual(read_json(Path(temp) / "checkpoint.json")["identity"], digest(episodes))

    def test_raw_target_tier_and_achieved_tier_are_distinct(self):
        nodes = {t: {"repository_id": "r", "base_commit_full": "a" * 40, "target_files": ["same"]} for t in "abcd"}
        ctx = SimpleNamespace(nodes=nodes, bases={"r": "a" * 40}, repos={"r": {"repository_size_stratum": "LARGE"}})
        raw = {"repository_id": "r", "task_ids": list("abcd"), "N": 4, "tier": "LOW"}
        result = normalized_source(raw, ctx, "fixture", requested_tier=True)
        self.assertEqual(result["tier"], "HIGH")
        with self.assertRaises(ValueError):
            normalized_source(raw, ctx, "fixture", requested_tier=False)
        with self.assertRaises(ValueError):
            normalized_source({**raw, "base_commit_full": "b" * 40}, ctx, "fixture", requested_tier=True)

    def test_frequency_weighted_quantile_can_empty_high(self):
        episodes = [{**make(list("abcd")), "delta": d, "source_weight": w} for d, w in [(0., 1), (.5, 1), (.75, 1), (1., 8)]]
        thresholds, labeled, weighted = quantiles(episodes, None, "test")
        self.assertEqual(thresholds[0]["q2_frequency_weighted"], 1.)
        self.assertFalse(any(e["quantile_tier"] == "HIGH" for e in weighted))

    def test_exact_delta_sensitivity_preserves_empty_groups(self):
        summary, matched = actual_delta_sensitivity([make(list("abcd"))], "test")
        self.assertEqual(len(summary), 30)
        self.assertEqual(matched, [])
        self.assertTrue(all(r["exact_delta_matched_repositories"] == 0 for r in summary))

    def test_scenario_remap_preserves_seed_and_capacity(self):
        a, b = make(list("abcd")), make(list("efgh"))
        run = {"episode_id": a["episode_id"], "design_id": "old", "scenario_id": "s", "workload_slot_id": "w", "execution_seed": 17, "seed_slot": 0, "ci_capacity_factor": .5}
        ctx = SimpleNamespace(original=[a], runs=[run], design_id="revision")
        rows, design = remap_runs(ctx, [b], "balanced")
        self.assertEqual(rows[0]["episode_id"], b["episode_id"])
        self.assertEqual(rows[0]["execution_seed"], 17)
        self.assertEqual(rows[0]["ci_capacity_factor"], .5)
        self.assertEqual(rows[0]["scenario_id"], "s")
        self.assertNotEqual(design, "old")


if __name__ == "__main__":
    unittest.main()
