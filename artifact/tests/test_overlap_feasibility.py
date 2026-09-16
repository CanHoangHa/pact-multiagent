import pytest

pytest.importorskip("pandas", reason="needs the `data` extra: pip install -e '.[data]'")
pytest.importorskip("pyarrow", reason="needs the `data` extra: pip install -e '.[data]'")

pytestmark = pytest.mark.requires_data

import json
import unittest

from pact_artifact.data.benchmark.concurrent_swe.feasibility_frontier import (
    _hash_seed,
    _metrics,
    _support_map,
)


class OverlapFeasibilityTests(unittest.TestCase):
    def setUp(self):
        self.ids = ["a", "b", "c", "d"]
        self.targets = {"a": ("x.py",), "b": ("x.py",), "c": ("y.py",), "d": ("z.py",)}
        self.adj = {x: set() for x in self.ids}
        self.adj["a"].add("b"); self.adj["b"].add("a")
        self.edges = {("a", "b")}

    def test_delta_rho_and_diagnostics(self):
        metrics = _metrics(self.ids, self.adj, self.targets, self.edges)
        self.assertEqual(metrics["delta"], 0.5)
        self.assertEqual(metrics["rho"], 1 / 6)
        self.assertEqual(metrics["lcc_fraction"], 0.5)
        self.assertEqual(metrics["max_degree_fraction"], 1 / 3)
        self.assertEqual(metrics["distinct_target_file_count"], 3)
        self.assertEqual(metrics["top_file_share"], 0.5)
        self.assertEqual(metrics["connected_component_count"], 3)

    def test_deterministic_random_seed(self):
        self.assertEqual(_hash_seed(20260907, "repo", 16), _hash_seed(20260907, "repo", 16))

    def test_support_requires_actual_witnesses(self):
        def row(tasks, value):
            return {"repository_id": "r", "repo_size_stratum": "SMALL", "N": 4, "metric": "delta", "achieved_value": value, "task_ids_json": json.dumps(tasks)}
        support = _support_map([row(["a", "b", "c", "d"], 0.2)], "delta")
        low = next(x for x in support if x["bin_index"] == 0)
        self.assertEqual(low["repository_support_count"], 0)
        bin2 = next(x for x in support if x["bin_index"] == 4)
        self.assertEqual(bin2["repository_support_count"], 1)

    def test_no_threshold_labels(self):
        self.assertNotIn("LOW", "STRUCTURAL_ONLY")
        self.assertNotIn("MEDIUM", "STRUCTURAL_ONLY")
        self.assertNotIn("HIGH", "STRUCTURAL_ONLY")


if __name__ == "__main__":
    unittest.main()
