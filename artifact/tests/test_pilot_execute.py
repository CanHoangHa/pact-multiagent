import json
import tempfile
import unittest
from pathlib import Path

from pact_artifact.data.mergebench_v2.pilot_execute import run_pilot


class PilotExecuteTests(unittest.TestCase):
    def test_pilot_enrichment_writes_incremental_stage_outputs(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            artifact = root / "repo.json"
            block = {
                "repository_uid": "r", "merge_commit": "m", "parent_1": "p1", "parent_2": "p2",
                "conflicted_file": "src/a.py", "block_index": 0, "language": "python",
                "conflict_content": "<<<<<<< ours\na\n=======\nb\n>>>>>>> theirs",
                "resolved_content": "def f():\n    return 1\n", "replay_verified": True,
            }
            artifact.write_text(json.dumps({"blocks": [block], "merges": []}), encoding="utf-8")
            raw = root / "raw.jsonl"
            raw.write_text(json.dumps({"repository_uid": "r", "raw_case_id": "case", "source_artifact_path": str(artifact), "merge_commit": "m", "conflicted_file": "src/a.py", "block_index": 0, "raw_case_eligible": True}) + "\n", encoding="utf-8")
            cohort = root / "cohort.json"
            cohort.write_text(json.dumps({"max_cases_per_repo": 8, "repositories": [{"repository_uid": "r", "ecosystem": "python", "split": "discovery", "max_cases": 8}]}), encoding="utf-8")
            result = run_pilot(raw, cohort, root / "output")

            self.assertEqual(result["selected_cases"], 1)
            self.assertTrue((root / "output" / "quality_and_integrity_audit.jsonl").exists())
            self.assertTrue((root / "output" / "history_n50.jsonl").exists())
            self.assertTrue((root / "output" / "resources.jsonl").exists())


if __name__ == "__main__":
    unittest.main()
