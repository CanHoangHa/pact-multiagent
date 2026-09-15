import json
import hashlib
import tempfile
import unittest
from pathlib import Path

from pact_artifact.data.mergebench_v2.discovery_fit import (
    DiscoveryFitError,
    load_formula_config,
    run_discovery_fit,
    score_feature_row,
)
from pact_artifact.data.mergebench_v2.pilot import main as pilot_main


def formula_file(root: Path) -> Path:
    path = root / "formula.json"
    path.write_text(json.dumps({
        "schema": "pact.mergebench-v2-discovery-formula/1",
        "formula_version": "fixture-1",
        "formula_type": "weighted_mean",
        "output_type": "classification",
        "direction": "higher_score_more_conflict",
        "terms": [{"symbol": "x", "feature": "x", "weight": 1.0}],
        "normalization": "weighted_mean",
        "missing_policy": "exclude_and_renormalize",
        "zero_denominator": "UNSUPPORTED",
        "fit": {"mode": "closed_form_no_fit"},
        "threshold": 0.5,
    }, indent=2), encoding="utf-8")
    return path


def source_files(root: Path, *, reorder_features=False):
    modeling = root / "modeling.jsonl"
    features = root / "features.jsonl"
    def merge(merge_id, repository_uid, label):
        return {"merge_id": merge_id, "repository_uid": repository_uid, "merge_commit": merge_id + "c", "parent_1": merge_id + "a", "parent_2": merge_id + "b", "label": label, "replay_verified": True}
    modeling_rows = [
        merge("m1", "r1", "CLEAN"), merge("m2", "r1", "CONFLICT"),
        merge("m3", "r2", "CONFLICT"), merge("m4", "r3", "CLEAN"),
    ]
    feature_rows = [
        {"merge_id": "m1", "repository_uid": "r1", "split": "discovery", "label": "CLEAN", "leakage_audit_status": "PASS", "features": {"x": {"value": 0.0, "status": "AVAILABLE", "cutoff_verified": True}}},
        {"merge_id": "m2", "repository_uid": "r1", "split": "discovery", "label": "CONFLICT", "leakage_audit_status": "PASS", "features": {"x": {"value": 1.0, "status": "AVAILABLE", "cutoff_verified": True}}},
        {"merge_id": "m3", "repository_uid": "r2", "split": "held_out", "label": "CONFLICT", "leakage_audit_status": "PASS", "features": {"x": {"value": 1.0, "status": "AVAILABLE", "cutoff_verified": True}}},
        {"merge_id": "m4", "repository_uid": "r3", "split": "discovery", "label": "CLEAN", "leakage_audit_status": "PASS", "features": {"x": {"value": None, "status": "NOT_RUN", "cutoff_verified": False}}},
    ]
    if reorder_features:
        feature_rows.reverse()
    modeling.write_text("\n".join(json.dumps(row, sort_keys=True) for row in modeling_rows) + "\n", encoding="utf-8")
    features.write_text("\n".join(json.dumps(row, sort_keys=True) for row in feature_rows) + "\n", encoding="utf-8")
    return modeling, features


class DiscoveryFitTests(unittest.TestCase):
    def test_formula_is_explicitly_parsed_and_mapped(self):
        with tempfile.TemporaryDirectory() as directory:
            config = load_formula_config(formula_file(Path(directory)))
            self.assertEqual(config["terms"][0]["feature"], "x")
            self.assertEqual(config["fit"]["mode"], "closed_form_no_fit")

    def test_missing_feature_is_masked_and_not_zero(self):
        config = {"terms": [{"symbol": "x", "feature": "x", "weight": 1.0}], "missing_policy": "exclude_and_renormalize", "zero_denominator": "UNSUPPORTED"}
        result = score_feature_row({"x": {"value": None, "status": "NOT_RUN", "cutoff_verified": False}}, config)
        self.assertIsNone(result["score"])
        self.assertEqual(result["status"], "NOT_RUN")

    def test_fit_uses_discovery_repositories_only_and_writes_auditable_outputs(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            modeling, features = source_files(root)
            result = run_discovery_fit(modeling, features, root / "out", formula_file(root), seed=11)
            self.assertEqual(result["status"], "COMPLETE")
            self.assertEqual(result["fit_rows"], 2)
            self.assertEqual(result["heldout_rows_excluded"], 1)
            manifest = json.loads((root / "out" / "discovery_fit_manifest.json").read_text(encoding="utf-8"))
            self.assertIn("code_version", manifest)
            self.assertIn("code_sha256", manifest)
            self.assertIn("git_revision", manifest)
            scores = [json.loads(line) for line in (root / "out" / "discovery_scores.jsonl").read_text(encoding="utf-8").splitlines()]
            self.assertEqual({row["repository_uid"] for row in scores}, {"r1"})
            self.assertNotIn("r2", {row["repository_uid"] for row in scores})
            self.assertEqual(json.loads((root / "out" / "source_hashes.json").read_text(encoding="utf-8"))["modeling_table"], result["source_hashes"]["modeling_table"])

    def test_leakage_and_unsupported_statuses_are_excluded_not_zero(self):
        config = {"terms": [{"symbol": "x", "feature": "x", "weight": 1.0}], "missing_policy": "exclude_and_renormalize", "zero_denominator": "UNSUPPORTED"}
        for status in ("LEAKAGE_REJECTED", "NOT_RUN", "UNSUPPORTED", "MISSING_INPUT"):
            result = score_feature_row({"x": {"value": 0.0, "status": status, "cutoff_verified": False}}, config)
            self.assertIsNone(result["score"])
            self.assertEqual(result["status"], status)

    def test_duplicate_merge_identity_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            modeling, features = source_files(root)
            modeling.write_text(modeling.read_text(encoding="utf-8") + modeling.read_text(encoding="utf-8").splitlines()[0] + "\n", encoding="utf-8")
            with self.assertRaises(DiscoveryFitError):
                run_discovery_fit(modeling, features, root / "out", formula_file(root))

    def test_reordering_feature_rows_does_not_change_scores(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            modeling, features = source_files(root)
            first = run_discovery_fit(modeling, features, root / "out1", formula_file(root), seed=11)
            _, reordered = source_files(root, reorder_features=True)
            second = run_discovery_fit(modeling, reordered, root / "out2", formula_file(root), seed=11)
            def compact(out):
                return [json.loads(line) for line in (out / "discovery_scores.jsonl").read_text(encoding="utf-8").splitlines()]
            self.assertEqual(compact(root / "out1"), compact(root / "out2"))
            self.assertEqual(first["metrics"], second["metrics"])

    def test_zero_denominator_is_explicitly_unsupported(self):
        config = {"terms": [{"symbol": "x", "feature": "x", "weight": 0.0}], "missing_policy": "exclude_and_renormalize", "zero_denominator": "UNSUPPORTED"}
        result = score_feature_row({"x": {"value": 1.0, "status": "AVAILABLE", "cutoff_verified": True}}, config)
        self.assertIsNone(result["score"])
        self.assertEqual(result["status"], "UNSUPPORTED")
        self.assertTrue(result["zero_denominator"])

    def test_formula_mapping_is_emitted_with_cutoff_and_missing_policy(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            modeling, features = source_files(root)
            run_discovery_fit(modeling, features, root / "out", formula_file(root))
            mapping = json.loads((root / "out" / "feature_mapping.json").read_text(encoding="utf-8"))
            self.assertEqual(mapping["rows"][0]["formula_symbol"], "x")
            self.assertIn("cutoff_verified", mapping["rows"][0]["cutoff_check"])
            self.assertEqual(mapping["rows"][0]["missing_policy"], "exclude_and_renormalize")

    def test_cli_can_run_from_another_working_directory(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            modeling, features = source_files(root)
            output = root / "out"
            previous = Path.cwd()
            try:
                import os
                os.chdir(root)
                self.assertEqual(pilot_main([
                    "discovery-fit", "--modeling-table", str(modeling), "--feature-table", str(features),
                    "--output-dir", str(output), "--formula", str(formula_file(root)), "--seed", "7",
                ]), 0)
            finally:
                os.chdir(previous)
            self.assertTrue((output / "discovery_fit_manifest.json").is_file())

    def test_source_hashes_are_exact_and_metrics_exclude_heldout(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            modeling, features = source_files(root)
            result = run_discovery_fit(modeling, features, root / "out", formula_file(root))
            expected = hashlib.sha256(modeling.read_bytes()).hexdigest()
            self.assertEqual(result["source_hashes"]["modeling_table"], expected)
            metrics = json.loads((root / "out" / "discovery_metrics.json").read_text(encoding="utf-8"))
            self.assertEqual(metrics["scored_rows"], 2)
            self.assertEqual(metrics["positive_rows"], 1)

    def test_feature_row_label_and_merge_identity_are_not_replicated(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            modeling, features = source_files(root)
            rows = [json.loads(line) for line in features.read_text(encoding="utf-8").splitlines()]
            rows[0]["conflict_blocks"] = [{"block_id": "b1"}, {"block_id": "b2"}]
            features.write_text("\n".join(json.dumps(row, sort_keys=True) for row in rows) + "\n", encoding="utf-8")
            result = run_discovery_fit(modeling, features, root / "out", formula_file(root))
            scores = [json.loads(line) for line in (root / "out" / "discovery_scores.jsonl").read_text(encoding="utf-8").splitlines()]
            self.assertEqual(len([row for row in scores if row["merge_id"] == "m1"]), 1)
            self.assertEqual(result["fit_rows"], 2)


if __name__ == "__main__":
    unittest.main()
