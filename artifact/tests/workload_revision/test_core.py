import unittest

from pact_artifact.data.benchmark.concurrent_swe.workload_revision.core import (
    absolute_tier, episode_key, metrics, validate_episode, linear_quantile,
)


class CoreTests(unittest.TestCase):
    def test_exact_boundaries_and_n64(self):
        self.assertEqual(absolute_tier(0, 4), "LOW")
        self.assertEqual(absolute_tier(1, 3), "MEDIUM")
        self.assertEqual(absolute_tier(2, 3), "HIGH")
        self.assertEqual(absolute_tier(21, 64), "LOW")
        self.assertEqual(absolute_tier(22, 64), "MEDIUM")
        self.assertEqual(absolute_tier(42, 64), "MEDIUM")
        self.assertEqual(absolute_tier(43, 64), "HIGH")
        with self.assertRaises(ValueError):
            absolute_tier(0, 0)

    def test_breadth_is_not_density(self):
        sparse = metrics(["a", "b", "c", "d"],
                         {"a": {"x"}, "b": {"x"}, "c": {"y"}, "d": {"y"}})
        dense = metrics(["a", "b", "c", "d"], {x: {"x"} for x in "abcd"})
        self.assertEqual(sparse["delta"], dense["delta"])
        self.assertAlmostEqual(sparse["rho"], 1 / 3)
        self.assertEqual(dense["rho"], 1)
        self.assertEqual(sparse["component_sizes"], [2, 2])

    def test_dedup_uses_repo_and_full_base(self):
        self.assertEqual(episode_key("r", "a" * 40, ["x", "y"]),
                         episode_key("r", "a" * 40, ["y", "x"]))
        self.assertNotEqual(episode_key("r", "a" * 40, ["x", "y"]),
                            episode_key("s", "a" * 40, ["x", "y"]))
        with self.assertRaises(ValueError):
            episode_key("r", "a" * 40, ["x", "x"])

    def test_validator_fails_closed(self):
        nodes = {x: {"repository_id": "r", "base_commit_full": "a" * 40,
                     "target_files": [x]} for x in "abcd"}
        bases = {"r": "a" * 40}
        good = {"repository_id": "r", "base_commit_full": "a" * 40,
                "task_ids": list("abcd"), "N": 4, "tier": "LOW"}
        self.assertEqual(validate_episode(good, nodes, bases)["delta"], 0)
        for update in ({"base_commit_full": "HEAD"}, {"task_ids": list("abce")},
                       {"tier": "HIGH"}, {"N": 8}, {"delta": 1},
                       {"task_ids": list("abcc")}, {"repository_id": "s"}):
            with self.subTest(update=update), self.assertRaises(ValueError):
                validate_episode({**good, **update}, nodes, bases)

    def test_quantile_ties_and_empty(self):
        self.assertEqual(linear_quantile([0, 1], 1 / 3), 1 / 3)
        self.assertIsNone(linear_quantile([], 1 / 3))


if __name__ == "__main__":
    unittest.main()
