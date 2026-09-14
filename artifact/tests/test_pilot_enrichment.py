import tempfile
import unittest
from pathlib import Path

from pact_artifact.data.mergebench_v2.pilot_enrichment import (
    audit_bridged_cases,
    build_history_row,
    build_python_resources,
    classify_raw_case_integrity,
    coverage_status,
    iter_merge_episodes,
)


class PilotEnrichmentTests(unittest.TestCase):
    def test_partial_case_audit_streams_payload_once_per_artifact(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            payload = {"repository_uid": "r", "blocks": [{
                "repository_uid": "r", "merge_commit": "m", "parent_1": "p1", "parent_2": "p2",
                "conflicted_file": "a.py", "block_index": 0,
                "conflict_content": "<<<<<<< ours\na\n=======\nb\n>>>>>>> theirs",
                "resolved_content": "resolved", "replay_verified": True,
            }]}
            artifact = root / "artifact.json"
            import json
            artifact.write_text(json.dumps(payload), encoding="utf-8")
            raw_path = root / "raw_cases.jsonl"
            raw_path.write_text(json.dumps({"repository_uid": "r", "source_artifact_path": str(artifact), "block_index": 0, "merge_commit": "m", "conflicted_file": "a.py"}) + "\n", encoding="utf-8")
            result = audit_bridged_cases(raw_path)
        self.assertEqual(result["valid"], 1)
        self.assertEqual(result["invalid"], 0)
    def test_raw_case_integrity_is_explicit(self):
        valid = {
            "repository_uid": "r", "merge_commit": "m", "parent_1": "p1", "parent_2": "p2",
            "conflicted_file": "a.py", "conflict_content": "<<<<<<< ours\na\n=======\nb\n>>>>>>> theirs",
            "resolved_content": "resolved", "replay_verified": True,
        }
        self.assertEqual(classify_raw_case_integrity(valid)["status"], "VALID")
        self.assertEqual(classify_raw_case_integrity({**valid, "replay_verified": False})["status"], "INVALID")
        self.assertEqual(classify_raw_case_integrity({"repository_uid": "r"})["status"], "UNCERTAIN")

    def test_python_resources_are_snapshot_bound_and_deterministic(self):
        content = "def f(x):\n    return x\nclass C:\n    pass\n"
        first = build_python_resources("r", "m", "src/a.py", content)
        second = build_python_resources("r", "m", "src/a.py", content)
        self.assertEqual(first, second)
        self.assertEqual({row["resource_type"] for row in first}, {"FILE", "SYMBOL"})
        self.assertTrue(all(row["snapshot_commit"] == "m" for row in first))

    def test_history_and_coverage_status_do_not_claim_unmeasured_data(self):
        row = build_history_row("case", "cutoff", [], [], history_requested=50)
        self.assertEqual(row["history_used"], 0)
        self.assertFalse(row["future_leakage"])
        self.assertEqual(coverage_status(None)["status"], "NOT_RUN")

    def test_merge_episodes_are_streamed_from_artifact(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "artifact.json"
            path.write_text('{"merges": [{"merge_commit": "m1", "status": "CONFLICT"}, {"merge_commit": "m2", "status": "CLEAN"}]}', encoding="utf-8")
            rows = list(iter_merge_episodes(path, "r"))
        self.assertEqual([row["merge_commit"] for row in rows], ["m1", "m2"])
        self.assertEqual(rows[0]["label"], "CONFLICT")


if __name__ == "__main__":
    unittest.main()
