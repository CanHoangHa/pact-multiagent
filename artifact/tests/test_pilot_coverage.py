import json
import tempfile
import unittest
from pathlib import Path

from pact_artifact.data.mergebench_v2.pilot_coverage import analyze_summary


class PilotCoverageTests(unittest.TestCase):
    def test_coverage_uses_uid_membership_and_is_memory_compact(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            summary = root / "summary.jsonl"
            rows = [
                {"repository_uid": "a", "repository": "o/a", "partition_id": "python/test", "status": "REPLAY_COMPLETE", "raw_case_count": 3, "artifact_valid": True},
                {"repository_uid": "b", "repository": "o/b", "partition_id": "python/test", "status": "REPLAY_PARTIAL", "raw_case_count": 1, "artifact_valid": True},
                {"repository_uid": "c", "repository": "o/c", "partition_id": "java/test", "status": "NO_MERGES_FOUND", "raw_case_count": 0, "artifact_valid": False},
            ]
            summary.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
            selections = {
                100: {"repositories": [{"repository_uid": "a"}]},
                200: {"repositories": [{"repository_uid": "a"}, {"repository_uid": "b"}]},
                400: {"repositories": [{"repository_uid": row["repository_uid"]} for row in rows]},
            }

            result = analyze_summary(summary, selections, bootstrap_replicates=20, bootstrap_seed=7)

        self.assertEqual(result["metrics"]["100"]["raw_cases"], 3)
        self.assertEqual(result["metrics"]["200"]["raw_cases"], 4)
        self.assertEqual(result["metrics"]["400"]["repositories"], 3)
        self.assertEqual(result["metrics"]["400"]["statuses"]["REPLAY_PARTIAL"], 1)
        self.assertEqual(result["new_201_400"]["raw_cases"], 0)
        self.assertIn("top10_concentration", result["bootstrap"]) 


if __name__ == "__main__":
    unittest.main()
