from __future__ import annotations

import unittest

from pact_artifact.data.delay_calibration.analyze_pilot import analyze_pilot, summarize_rows
from pact_artifact.data.delay_calibration.design import build_micro_design
from pact_artifact.data.delay_calibration.models import WorkloadSpec


def workloads():
    return [
        WorkloadSpec("cal", "org/cal", "repos/cal", "c1", ("python", "-c", "pass"), 30, "small", "short", "calibration"),
        WorkloadSpec("hold", "org/hold", "repos/hold", "c2", ("python", "-c", "pass"), 30, "medium", "medium", "held_out"),
    ]


def rows_for(kind: str):
    design = build_micro_design(workloads())
    rows = []
    for cell in design.cells:
        for index in cell.request_indices:
            if kind == "null":
                turnaround = 10.0
            elif kind == "linear":
                turnaround = 8.0 + 2.0 * cell.k_requested
            else:
                turnaround = 8.0 + float(cell.k_requested ** 2)
            rows.append({
                "workload_id": cell.workload_id, "capacity_slots": cell.capacity_slots, "k_requested": cell.k_requested,
                "status": "pass", "queue_seconds": 0.0, "service_seconds": turnaround,
                "turnaround_seconds": turnaround, "cell_id": cell.cell_id, "repetition": cell.repetition,
            })
    return rows, design


class DelayPilotAnalysisTests(unittest.TestCase):
    def test_summary_uses_workload_capacity_specific_k1_baseline(self):
        rows, _ = rows_for("linear")
        summary = summarize_rows(rows)
        baseline = {(row["workload_id"], row["capacity_slots"]): row["baseline_seconds"] for row in summary}
        self.assertEqual(baseline, {("cal", 1): 10.0, ("hold", 1): 10.0})
        self.assertEqual({row["delta_delay_seconds"] for row in summary if row["k_requested"] == 1}, {0.0})

    def test_null_and_linear_synthetic_data_are_distinguished(self):
        null_rows, null_design = rows_for("null")
        linear_rows, linear_design = rows_for("linear")
        null_result = analyze_pilot(null_rows, null_design)
        linear_result = analyze_pilot(linear_rows, linear_design)
        self.assertFalse(null_result["diagnostics"]["contention_signal"])
        self.assertTrue(linear_result["diagnostics"]["contention_signal"])
        self.assertEqual(linear_result["diagnostics"]["heldout"]["workload_count"], 1)

    def test_quadratic_data_has_diagnostic_improvement_over_affine(self):
        rows, design = rows_for("quadratic")
        result = analyze_pilot(rows, design)
        models = result["diagnostics"]["models"]
        self.assertTrue(models["quadratic"]["rmse"] < models["affine"]["rmse"])
        self.assertTrue(result["diagnostics"]["affine_systematic_residual"])


if __name__ == "__main__":
    unittest.main()
