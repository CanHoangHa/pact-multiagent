from __future__ import annotations

import unittest

from pact_artifact.data.delay_calibration.design import build_micro_design
from pact_artifact.data.delay_calibration.models import WorkloadSpec
from pact_artifact.data.delay_calibration.validate import instrumentation_gate, validate_attempt_rows, validate_cells


def workloads():
    return [
        WorkloadSpec(f"w{i}", f"org/r{i}", f"repos/r{i}", f"c{i}", ("python", "-c", "pass"), 30, "small", "short", "calibration" if i == 0 else "held_out")
        for i in range(2)
    ]


def rows_for(design):
    rows = []
    for cell in design.cells:
        for index in cell.request_indices:
            rows.append({
                "run_id": f"{cell.cell_id}:{index}", "logical_request_id": f"{cell.batch_id}:{index}",
                "batch_id": cell.batch_id, "cell_id": cell.cell_id, "phase": cell.phase,
                "workload_id": cell.workload_id, "repository_id": cell.repository_id, "repository_commit": cell.repository_commit,
                "k_requested": cell.k_requested, "capacity_slots": cell.capacity_slots, "request_index": index,
                "repetition": cell.repetition, "attempt": 1, "fold": cell.fold, "seed": cell.seed,
                "enqueue_ts": 10.0, "start_ts": 11.0, "finish_ts": 13.0,
                "queue_seconds": 1.0, "service_seconds": 2.0, "turnaround_seconds": 3.0,
                "running_at_enqueue": min(cell.capacity_slots, cell.k_requested), "queued_at_enqueue": max(0, index - cell.capacity_slots),
                "running_at_start": min(cell.capacity_slots, cell.k_requested), "queued_at_start": max(0, cell.k_requested - cell.capacity_slots - 1),
                "output_dir": f"out/{cell.batch_id}/{index}", "status": "pass", "exit_code": 0,
                "timeout": False, "cancellation": False, "stale_process_detected": False,
            })
    return rows


class DelayPilotValidationTests(unittest.TestCase):
    def test_duplicate_run_id_is_rejected_without_dropping_rows(self):
        design = build_micro_design(workloads())
        rows = rows_for(design)
        rows.append(dict(rows[0]))
        result = validate_attempt_rows(rows, design)
        self.assertFalse(result.valid)
        self.assertTrue(any("duplicate run_id" in error for error in result.errors))
        self.assertEqual(result.row_count, len(rows))

    def test_wrong_request_count_and_missing_cell_are_rejected(self):
        design = build_micro_design(workloads())
        rows = rows_for(design)[:-1]
        result = validate_cells(rows, design)
        self.assertFalse(result.valid)
        self.assertTrue(any("request count" in error or "missing cell" in error for error in result.errors))

    def test_invalid_timing_is_rejected(self):
        design = build_micro_design(workloads())
        rows = rows_for(design)
        rows[0]["finish_ts"] = 9.0
        result = validate_attempt_rows(rows, design)
        self.assertFalse(result.valid)
        self.assertTrue(any("timestamps" in error for error in result.errors))

    def test_cell_identity_mismatch_and_exhausted_failure_are_rejected(self):
        design = build_micro_design(workloads())
        rows = rows_for(design)
        rows[0]["repository_commit"] = "wrong"
        self.assertFalse(validate_cells(rows, design).valid)
        rows[0]["repository_commit"] = design.cells[0].repository_commit
        rows[0]["status"] = "failed"
        gate = instrumentation_gate(
            rows, design, {"w0": {"stable": True}, "w1": {"stable": True}}
        )
        self.assertEqual(gate["INSTRUMENTATION_GATE"], "FAIL")
        self.assertFalse(gate["checks"]["all_logical_requests_succeeded"])

    def test_gate_reports_explicit_pass_and_main_readiness(self):
        design = build_micro_design(workloads())
        result = instrumentation_gate(rows_for(design), design, {"w0": {"stable": True}, "w1": {"stable": True}})
        self.assertEqual(result["EXECUTION_STATUS"], "COMPLETED")
        self.assertIsNone(result["BLOCK_REASON"])
        self.assertEqual(result["INSTRUMENTATION_GATE"], "PASS")
        self.assertEqual(result["MAIN_PILOT_READY"], "YES")
        self.assertEqual(result["expected_cells"], 16)
        self.assertEqual(result["request_rows"], 60)


if __name__ == "__main__":
    unittest.main()
