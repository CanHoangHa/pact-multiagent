from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

from pact_artifact.data.common import sha256_file
from pact_artifact.data.delay_calibration.capacity import (
    derive_capacity_evidence,
    production_capacity_levels,
)
from pact_artifact.data.delay_calibration.class_aware import (
    bootstrap_parameter_intervals,
    fit_delay_models,
    predict_delay,
)
from pact_artifact.data.delay_calibration.finalize import freeze_parameters
from pact_artifact.data.delay_calibration.historical_profile import build_profile, weighted_quantile


class TravisHistoricalProfileTests(unittest.TestCase):
    def test_weighted_profile_filters_invalid_rows_and_preserves_fold_isolation(self):
        with tempfile.TemporaryDirectory() as directory:
            sample = Path(directory) / "sample.parquet"
            rows = [
                {
                    "build_id": "b1", "project": "org/a", "project_fold": "train", "language": "python",
                    "eligible": True, "duration_seconds_max": 10.0, "sampling_weight": 1.0,
                    "project_size_stratum": "small", "era": "recent", "status": "passed",
                    "job_count": 1, "source_version": "v1", "sample_seed": "7",
                },
                {
                    "build_id": "b2", "project": "org/b", "project_fold": "test", "language": "python",
                    "eligible": True, "duration_seconds_max": 40.0, "sampling_weight": 3.0,
                    "project_size_stratum": "large", "era": "recent", "status": "failed",
                    "job_count": 2, "source_version": "v1", "sample_seed": "7",
                },
                {
                    "build_id": "b3", "project": "org/c", "project_fold": "train", "language": "python",
                    "eligible": False, "duration_seconds_max": -1.0, "sampling_weight": 1.0,
                    "project_size_stratum": "medium", "era": "older", "status": "passed",
                    "job_count": 1, "source_version": "v1", "sample_seed": "7",
                },
            ]
            pq.write_table(pa.Table.from_pylist(rows), sample)
            profile = build_profile(sample)

        self.assertEqual(weighted_quantile([10, 40], [1, 3], 0.5), 40)
        self.assertEqual(profile["selection"]["eligible_positive_duration_rows"], 2)
        self.assertEqual(profile["selection"]["excluded_from_profile_rows"], 1)
        self.assertFalse(profile["selection"]["project_fold_leakage"])
        self.assertEqual(set(profile["strata"]), {"small|recent", "large|recent"})


class DelayParameterFinalizationTests(unittest.TestCase):
    @staticmethod
    def _summary_rows(
        workloads: list[tuple[str, str]], slope: float = 2.0, cmax: int = 4
    ):
        rows = []
        for workload_id, repository_id in workloads:
            for capacity in production_capacity_levels(cmax):
                for k in (1, 2, 4, 8):
                    q = max(0.0, k / capacity - 1.0)
                    rows.append({
                        "workload_id": workload_id,
                        "repository_id": repository_id,
                        "resource_class": "TEST_CI",
                        "capacity_slots": capacity,
                        "k_requested": k,
                        "baseline_seconds": 10.0,
                        "delta_delay_seconds": slope * q,
                        "median_turnaround_seconds": 10.0 + slope * q,
                    })
        return rows

    def test_finalize_uses_frozen_calibration_model_and_preregistered_threshold(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            calibration_path = root / "calibration.parquet"
            heldout_path = root / "heldout.parquet"
            lock_path = root / "lock.json"
            heldout_validation_path = root / "heldout-validation.json"
            capacity_evidence_path = root / "capacity-evidence.json"
            output_path = root / "parameters.json"
            calibration_workloads = [(f"cal{i}", f"org/cal{i}") for i in range(6)]
            heldout_workloads = [(f"hold{i}", f"org/hold{i}") for i in range(2)]
            calibration = self._summary_rows(calibration_workloads)
            heldout = self._summary_rows(heldout_workloads)
            pq.write_table(pa.Table.from_pylist(calibration), calibration_path)
            pq.write_table(pa.Table.from_pylist(heldout), heldout_path)
            heldout_validation_path.write_text(json.dumps({
                "INSTRUMENTATION_GATE": "PASS",
                "summary_sha256": sha256_file(heldout_path),
            }), encoding="utf-8")
            model = fit_delay_models(calibration)
            uncertainty = bootstrap_parameter_intervals(calibration, iterations=50, seed=7)
            capacity_evidence_path.write_text(json.dumps({
                "schema": "pact.delay-calibration.capacity-evidence/v1",
                "status": "MEASURED",
                "C_max": 4,
                "cmax_mode": "measured",
                "heldout_rows_used": False,
                "tested_capacity_levels": [1, 2, 4, 8],
                "production_capacity_levels": [2, 4, 8],
            }), encoding="utf-8")
            lock_path.write_text(json.dumps({
                "schema": "pact.delay-calibration.model-lock/v1",
                "locked": True,
                "model": model,
                "parameter_uncertainty": uncertainty,
                "summary_sha256": sha256_file(calibration_path),
                "preregistration": {
                    "C_max": 4,
                    "cmax_mode": "measured",
                    "max_heldout_relative_mae": 0.1,
                    "capacity_evidence_sha256": sha256_file(capacity_evidence_path),
                    "heldout_workload_ids": ["hold0", "hold1"],
                    "heldout_repository_ids": ["org/hold0", "org/hold1"],
                },
            }), encoding="utf-8")

            result = freeze_parameters(
                calibration_path, heldout_path, output_path,
                cmax=4, cmax_mode="measured", max_heldout_relative_mae=0.1,
                calibration_lock_path=lock_path,
                heldout_validation_path=heldout_validation_path,
                capacity_evidence_path=capacity_evidence_path,
            )

            self.assertEqual(result["status"], "FINAL")
            self.assertEqual(result["heldout_validation"]["relative_mae"], 0.0)
            self.assertTrue(result["capacity"]["frozen_before_heldout"])
            self.assertEqual(
                predict_delay(
                    result["model"], "TEST_CI", 8, 2, baseline_seconds=10.0
                ),
                16.0,
            )
            self.assertEqual(
                result["parameter_uncertainty"]["classes"]["TEST_CI"]
                ["alpha_relative_per_q_95_interval"],
                [0.2, 0.2],
            )
            self.assertEqual(
                len(result["proposal_affine_parameters"]["parameters"]), 24
            )

            with self.assertRaisesRegex(ValueError, "threshold"):
                freeze_parameters(
                    calibration_path, heldout_path, output_path,
                    cmax=4, cmax_mode="measured", max_heldout_relative_mae=0.2,
                    calibration_lock_path=lock_path,
                    heldout_validation_path=heldout_validation_path,
                    capacity_evidence_path=capacity_evidence_path,
                )

    def test_normalized_model_does_not_pool_workload_baselines(self):
        rows = []
        for workload_id, baseline in (("fast", 0.1), ("slow", 10.0)):
            for capacity in (2, 4, 8):
                for k in (1, 2, 4, 8):
                    q = max(0.0, k / capacity - 1.0)
                    rows.append({
                        "workload_id": workload_id,
                        "resource_class": "TEST_CI",
                        "capacity_slots": capacity,
                        "k_requested": k,
                        "baseline_seconds": baseline,
                        "median_turnaround_seconds": baseline * (1.0 + 0.5 * q),
                    })

        model = fit_delay_models(rows)

        self.assertEqual(model["schema"], "pact.delay-calibration.class-aware/v3")
        self.assertAlmostEqual(
            model["classes"]["TEST_CI"]["affine_primary"]["alpha_relative_per_q"],
            0.5,
        )
        self.assertAlmostEqual(
            predict_delay(model, "TEST_CI", 8, 2, baseline_seconds=0.1),
            0.25,
        )
        self.assertAlmostEqual(
            predict_delay(model, "TEST_CI", 8, 2, baseline_seconds=10.0),
            25.0,
        )

    def test_capacity_evidence_selects_first_saturated_even_capacity(self):
        rows = []
        for workload_index in range(6):
            for capacity in (1, 2, 4, 8):
                for k_requested in (1, 2, 4, 8):
                    if capacity == 1:
                        turnaround = 20.0
                    elif capacity == 2:
                        turnaround = 10.0
                    elif capacity == 4:
                        turnaround = 9.5
                    else:
                        turnaround = 9.4
                    rows.append({
                        "workload_id": f"cal{workload_index}",
                        "capacity_slots": capacity,
                        "k_requested": k_requested,
                        "median_turnaround_seconds": turnaround,
                    })

        evidence = derive_capacity_evidence(rows)

        self.assertEqual(evidence["status"], "MEASURED")
        self.assertEqual(evidence["C_max"], 2)
        self.assertEqual(evidence["production_capacity_levels"], [1, 2, 4])
        self.assertFalse(evidence["heldout_rows_used"])


if __name__ == "__main__":
    unittest.main()
