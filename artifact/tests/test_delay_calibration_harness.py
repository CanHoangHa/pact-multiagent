from __future__ import annotations

import sys
import tempfile
import time
import unittest
from pathlib import Path

from pact_artifact.data.delay_calibration.harness import CapacityHarness, run_cell
from pact_artifact.data.delay_calibration.models import ExperimentCell, WorkloadSpec


class DelayPilotHarnessTests(unittest.TestCase):
    def test_capacity_harness_submits_exact_k_and_observes_queue(self):
        submitted = []

        def execute(request):
            submitted.append(request["request_index"])
            time.sleep(0.03)
            return {"status": "pass", "exit_code": 0}

        requests = [
            {"run_id": f"r{i}", "request_index": i, "k_requested": 2, "batch_id": "b1"}
            for i in (1, 2)
        ]
        rows = CapacityHarness(1).run(requests, execute)
        self.assertEqual(sorted(submitted), [1, 2])
        self.assertEqual(len(rows), 2)
        self.assertTrue(any(row["queued_at_enqueue"] >= 1 for row in rows))
        self.assertTrue(any(row["queue_seconds"] > 0 for row in rows))
        self.assertTrue(all(row["finish_ts"] >= row["start_ts"] >= row["enqueue_ts"] for row in rows))
        self.assertTrue(all(row["running_at_start"] <= 1 for row in rows))

    def test_run_cell_retries_failed_attempt_without_overwriting_attempt_one(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            workload = WorkloadSpec(
                workload_id="w1", repository_id="org/repo", repository_path=str(root), repository_commit="abc",
                command=(sys.executable, "-c", "import os,sys; sys.exit(1 if os.environ['PACT_PILOT_ATTEMPT']=='1' else 0)"),
                timeout_seconds=10, size_stratum="small", runtime_class="short", fold="calibration",
            )
            cell = ExperimentCell("micro:w1:C1:k1:r1", "micro:w1:C1:k1:r1", "micro", "w1", "org/repo", "abc", 1, 1, 1, "calibration", 20260911, (1,))
            rows = run_cell(cell, workload, root / "out", max_attempts=2)
        self.assertEqual([row["attempt"] for row in rows], [1, 2])
        self.assertEqual([row["status"] for row in rows], ["failed", "pass"])
        self.assertNotEqual(rows[0]["run_id"], rows[1]["run_id"])
        self.assertTrue(all("process_telemetry_available" in row for row in rows))
        self.assertTrue(all(row["process_telemetry_samples"] >= 0 for row in rows))

    def test_run_cell_uses_request_scoped_working_directory(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            workload = WorkloadSpec(
                workload_id="w1", repository_id="org/repo", repository_path=str(root), repository_commit="abc",
                command=(sys.executable, "-c", "print('isolated')"), timeout_seconds=10,
                size_stratum="small", runtime_class="short", fold="calibration",
            )
            cell = ExperimentCell("cell", "batch", "micro", "w1", "org/repo", "abc", 1, 1, 1, "calibration", 20260911, (1,))
            rows = run_cell(cell, workload, root / "out")
            self.assertNotEqual(Path(rows[0]["working_dir"]), Path(workload.repository_path))
            self.assertTrue(Path(rows[0]["working_dir"]).is_dir())


if __name__ == "__main__":
    unittest.main()
