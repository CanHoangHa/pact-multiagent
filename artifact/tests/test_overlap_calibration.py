import pytest

pytest.importorskip("pandas", reason="needs the `data` extra: pip install -e '.[data]'")
pytest.importorskip("pyarrow", reason="needs the `data` extra: pip install -e '.[data]'")

pytestmark = pytest.mark.requires_data

import unittest

from pact_artifact.data.benchmark.concurrent_swe.overlap_calibration import (
    _episode_targets,
    _make_episode,
)


class OverlapCalibrationTests(unittest.TestCase):
    def test_episode_targets_are_n_dependent_and_discrete(self):
        self.assertEqual(_episode_targets(4), [0, 1, 2, 3, 4])
        self.assertEqual(_episode_targets(8), [0, 2, 4, 6, 8])

    def test_episode_construction_is_reproducible(self):
        ids = [f"t{i}" for i in range(8)]
        adj = {x: set() for x in ids}
        for a, b in (("t0", "t1"), ("t1", "t2"), ("t2", "t3")):
            adj[a].add(b); adj[b].add(a)
        first = _make_episode(ids, adj, {}, target_k=4, n=4, seed=123)
        second = _make_episode(ids, adj, {}, target_k=4, n=4, seed=123)
        self.assertEqual(first, second)
        self.assertEqual(first["delta"], first["achieved_k"] / 4)
        self.assertEqual(len(first["task_ids"]), 4)

    def test_no_threshold_is_encoded_by_structural_episode_builder(self):
        self.assertEqual(_episode_targets(16), [0, 4, 8, 12, 16])


if __name__ == "__main__":
    unittest.main()
