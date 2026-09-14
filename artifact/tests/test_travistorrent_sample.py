from __future__ import annotations

import unittest

from pact_artifact.data.sources.travistorrent.sample import allocate_counts, project_fold


class TravisTorrentSampleTests(unittest.TestCase):
    def test_largest_remainder_allocation_preserves_budget(self) -> None:
        result = allocate_counts({"a": 10, "b": 20, "c": 70}, 11)
        self.assertEqual(sum(result.values()), 11)
        self.assertEqual(result, {"a": 1, "b": 2, "c": 8})

    def test_project_fold_is_deterministic(self) -> None:
        self.assertEqual(project_fold("org/repo", "seed-v1"), project_fold("org/repo", "seed-v1"))
        self.assertIn(project_fold("org/repo", "seed-v1"), {"train", "validation", "test"})


if __name__ == "__main__":
    unittest.main()
