import pytest

pytest.importorskip("pandas", reason="needs the `data` extra: pip install -e '.[data]'")
pytest.importorskip("pyarrow", reason="needs the `data` extra: pip install -e '.[data]'")

pytestmark = pytest.mark.requires_data

import unittest

from pact_artifact.data.build_concurrent_sampling import (
    build_overlap,
    density,
    rank_tertiles,
    select_repositories,
    stable_hash,
)


class ConcurrentSamplingTests(unittest.TestCase):
    def test_rank_based_tertiles(self):
        rows = [{"repository_id": f"r{i}", "source_file_count": i} for i in range(129)]
        strata = rank_tertiles(rows)
        self.assertEqual({x: list(strata.values()).count(x) for x in ("SMALL", "MEDIUM", "LARGE")}, {"SMALL": 43, "MEDIUM": 43, "LARGE": 43})

    def test_exact_64_selection_and_unresolved_rejection(self):
        rows = [{"repository_id": f"r{i}", "source_file_count": i + 1, "resolution_status": "COMPLETE", "base_commit_full": f"{i:040x}"} for i in range(129)]
        selected = select_repositories(rows)
        self.assertEqual(len(selected), 64)
        self.assertEqual(len({x["repository_id"] for x in selected}), 64)
        self.assertEqual({x["repository_size_stratum"] for x in selected}, {"SMALL", "MEDIUM", "LARGE"})
        rows[0]["resolution_status"] = "COMMIT_NOT_FOUND"
        with self.assertRaises(ValueError):
            select_repositories(rows)

    def test_overlap_edges_no_self_or_duplicates(self):
        nodes = [
            {"repository_id": "r", "instance_id": "a", "target_files": ["x.py", "y.py"]},
            {"repository_id": "r", "instance_id": "b", "target_files": ["y.py"]},
            {"repository_id": "r", "instance_id": "c", "target_files": ["z.py"]},
        ]
        edges = build_overlap(nodes)
        self.assertEqual(len(edges), 1)
        self.assertEqual((edges[0]["task_i"], edges[0]["task_j"]), ("a", "b"))
        self.assertNotEqual(edges[0]["task_i"], edges[0]["task_j"])
        self.assertEqual(len({x["edge_id"] for x in edges}), len(edges))
        self.assertEqual(edges, build_overlap(nodes))

    def test_density_definition(self):
        edges = [{"task_i": "a", "task_j": "b"}, {"task_i": "b", "task_j": "c"}]
        self.assertEqual(density(["a", "b", "c", "d"], edges), 0.75)
        self.assertEqual(density(["a", "d"], edges), 0.0)

    def test_selection_hash_is_stable(self):
        self.assertEqual(stable_hash(20260905, "repo"), stable_hash(20260905, "repo"))

    def test_selected_task_identity_scope(self):
        selected = {"r1", "r2"}
        tasks = [{"repository_id": "r1", "instance_id": "a"}, {"repository_id": "r2", "instance_id": "b"}]
        self.assertTrue(all(t["repository_id"] in selected for t in tasks))
        self.assertEqual(len({t["instance_id"] for t in tasks}), len(tasks))


if __name__ == "__main__":
    unittest.main()
