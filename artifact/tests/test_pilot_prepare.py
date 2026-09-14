import json
import tempfile
import unittest
from pathlib import Path

from pact_artifact.data.mergebench_v2.pilot_prepare import build_enrichment_manifest, select_pilot_cases


class PilotPrepareTests(unittest.TestCase):
    def test_case_selection_is_bounded_and_deterministic(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            raw = root / "raw.jsonl"
            raw.write_text("".join(json.dumps({"repository_uid": "r", "raw_case_id": f"case-{i}", "raw_case_eligible": True}) + "\n" for i in range(10)), encoding="utf-8")
            cohort = {"repositories": [{"repository_uid": "r", "ecosystem": "python", "split": "discovery", "max_cases": 8}]}
            output = root / "selected.jsonl"
            report = select_pilot_cases(raw, cohort, output)
            rows = [json.loads(line) for line in output.read_text(encoding="utf-8").splitlines()]
        self.assertEqual(report["selected_cases"], 8)
        self.assertEqual([row["raw_case_id"] for row in rows], [f"case-{i}" for i in range(8)])

    def test_manifest_lists_all_enrichment_stages_without_claiming_execution(self):
        manifest = build_enrichment_manifest("cohort.json", ["r1"], {"python_ast": True})
        self.assertEqual(manifest["execution_status"], "PLANNED")
        self.assertEqual(len(manifest["stages"]), 7)
        self.assertTrue(all(stage["status"] == "NOT_RUN" for stage in manifest["stages"]))


if __name__ == "__main__":
    unittest.main()
