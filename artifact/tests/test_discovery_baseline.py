import json
import tempfile
import unittest
from pathlib import Path

from pact_artifact.data.mergebench_v2.discovery_baseline import (
    BaselineError,
    build_discovery_bundle,
    ranking_metrics,
    run_fixed_signal_baseline,
)


class DiscoveryBaselineTests(unittest.TestCase):
    def test_ties_are_scored_as_ties_for_ap_and_auc(self):
        rows = [
            {"merge_id": "m1", "repository_uid": "r1", "label": "CONFLICT", "score": 1.0},
            {"merge_id": "m2", "repository_uid": "r1", "label": "CLEAN", "score": 1.0},
            {"merge_id": "m3", "repository_uid": "r1", "label": "CLEAN", "score": 0.0},
        ]
        metrics = ranking_metrics(rows)
        self.assertAlmostEqual(metrics["average_precision"], 0.5)
        self.assertAlmostEqual(metrics["roc_auc"], 0.75)
        self.assertEqual(metrics["tie_groups"], 1)

    def test_single_class_metric_is_null_with_reason(self):
        rows = [{"merge_id": "m1", "repository_uid": "r1", "label": "CLEAN", "score": 0.0}]
        metrics = ranking_metrics(rows)
        self.assertIsNone(metrics["average_precision"])
        self.assertIsNone(metrics["roc_auc"])
        self.assertEqual(metrics["roc_auc_reason"], "SINGLE_CLASS")

    def test_bundle_keeps_ambiguous_rows_as_exclusions_and_excludes_heldout(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            modeling = root / "modeling.jsonl"
            branches = root / "branches.jsonl"
            overlay = root / "overlay.jsonl"
            ledger = root / "ledger.jsonl"
            cohort = root / "cohort.json"
            def model(mid, repo, label):
                return {"merge_id": mid, "repository_uid": repo, "merge_commit": mid + "c", "parent_1": mid + "1", "parent_2": mid + "2", "label": label, "replay_verified": True}
            modeling.write_text("\n".join(json.dumps(x) for x in [model("m1", "r1", "CLEAN"), model("m2", "r1", "CONFLICT"), model("m3", "r2", "CONFLICT")]) + "\n", encoding="utf-8")
            branches.write_text(json.dumps({"merge_id": "m1", "branch_change_file_jaccard": 0.2, "shared_resource_count": 1, "union_resource_count": 5, "branch_change_status": "AVAILABLE"}) + "\n", encoding="utf-8")
            overlay.write_text(json.dumps({"merge_id": "m2", "branch_change_file_jaccard": None, "branch_change_status": "AMBIGUOUS_MULTI_BASE"}) + "\n", encoding="utf-8")
            ledger.write_text(json.dumps({"merge_id": "m2", "repository_uid": "r1", "audit_classification": "MULTIPLE_MERGE_BASE"}) + "\n", encoding="utf-8")
            cohort.write_text(json.dumps({"repositories": [{"repository_uid": "r1", "split": "discovery"}, {"repository_uid": "r2", "split": "held_out"}]}), encoding="utf-8")
            bundle = root / "bundle"
            result = build_discovery_bundle(modeling, branches, cohort, ledger, overlay, bundle)
            self.assertEqual(result["candidate_rows"], 2)
            self.assertEqual(result["eligible_rows"], 2)
            self.assertEqual(result["scored_rows"], 1)
            self.assertEqual(result["excluded_rows"], 1)
            self.assertEqual(result["exclusion_reasons"], {"AMBIGUOUS_MULTI_BASE": 1})
            run = root / "run"
            output = run_fixed_signal_baseline(bundle, run, seed=20260913)
            self.assertEqual(output["status"], "COMPLETE")
            scores = [json.loads(x) for x in (run / "discovery_scores.jsonl").read_text(encoding="utf-8").splitlines()]
            self.assertEqual([x["merge_id"] for x in scores], ["m1"])
            self.assertFalse((run / "heldout_scores.jsonl").exists())

    def test_bundle_rejects_nonfinite_score(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            path = root / "discovery_input.jsonl"
            path.write_text(json.dumps({"merge_id": "m1", "repository_uid": "r1", "split": "discovery", "label": "CLEAN", "branch_change_status": "AVAILABLE", "branch_change_file_jaccard": None}) + "\n", encoding="utf-8")
            (root / "exclusion_ledger.jsonl").write_text("", encoding="utf-8")
            (root / "input_manifest.json").write_text(json.dumps({"discovery_repository_uids": ["r1"]}), encoding="utf-8")
            (root / "bundle_schema.json").write_text(json.dumps({"schema": "test"}), encoding="utf-8")
            with self.assertRaises(BaselineError):
                run_fixed_signal_baseline(root, root / "run", seed=20260913)


if __name__ == "__main__":
    unittest.main()
