from __future__ import annotations

import json
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path

from pact_artifact.data.delay_calibration.run_pilot import main


def manifest(path: Path, count: int, root: Path | None = None):
    root = root or path.parent
    workloads = []
    for index in range(count):
        repo = root / f"repo{index}"
        repo.mkdir()
        workloads.append({
            "workload_id": f"w{index}", "repository_id": f"org/r{index}", "repository_path": str(repo),
            "repository_commit": f"commit{index}", "command": ["python", "-c", "print('ok')"],
            "timeout_seconds": 30, "size_stratum": "small", "runtime_class": "short",
            "fold": "calibration" if index < 6 else "held_out", "network_required": False,
        })
    path.write_text(json.dumps({"workloads": workloads}), encoding="utf-8")


def capacity_evidence(path: Path, cmax: int = 2):
    path.write_text(json.dumps({
        "schema": "pact.delay-calibration.capacity-evidence/v1",
        "status": "MEASURED",
        "C_max": cmax,
        "cmax_mode": "measured",
        "heldout_rows_used": False,
        "tested_capacity_levels": [1, 2, 4, 8],
        "production_capacity_levels": [cmax // 2, cmax, cmax * 2],
    }), encoding="utf-8")


class DelayPilotCliTests(unittest.TestCase):
    def test_dry_run_writes_design_without_executing_commands(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            manifest_path = root / "manifest.json"
            manifest(manifest_path, 2, root)
            output = root / "output"
            self.assertEqual(main(["dry-run", "--manifest", str(manifest_path), "--phase", "micro", "--output-root", str(output)]), 0)
            design = json.loads((output / "pilot_design_micro.json").read_text(encoding="utf-8"))
        self.assertEqual(design["cell_count"], 16)
        self.assertEqual(design["request_row_count"], 60)
        self.assertTrue(design["code_commit_sha"])
        self.assertEqual(design["seed"], 20260911)

    def test_micro_rejects_manifest_without_two_workloads(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            manifest_path = root / "manifest.json"
            manifest_path.write_text('{"workloads": []}', encoding="utf-8")
            self.assertEqual(main(["micro", "--manifest", str(manifest_path), "--output-root", str(root / "output")]), 2)
            gate = json.loads((root / "output" / "micro_pilot_validation.json").read_text(encoding="utf-8"))
        self.assertEqual(gate["EXECUTION_STATUS"], "BLOCKED")
        self.assertEqual(gate["BLOCK_REASON"], "MICRO_REQUIRES_TWO_WORKLOADS")
        self.assertEqual(gate["INSTRUMENTATION_GATE"], "NOT_EVALUATED")
        self.assertEqual(gate["MAIN_PILOT_READY"], "NOT_EVALUATED")
        self.assertEqual(gate["expected_cells"], 16)

    def test_capacity_design_is_non_executing_and_excludes_heldout(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            manifest_path = root / "manifest.json"
            manifest(manifest_path, 8, root)
            output = root / "output"
            self.assertEqual(main(["capacity-design", "--manifest", str(manifest_path), "--output-root", str(output)]), 0)
            design = json.loads((output / "pilot_design_capacity_sweep.json").read_text(encoding="utf-8"))
        self.assertEqual(design["cell_count"], 288)
        self.assertEqual(design["request_row_count"], 1080)
        self.assertEqual({cell["fold"] for cell in design["cells"]}, {"calibration"})

    def test_main_design_is_non_executing_and_has_288_cells(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            manifest_path = root / "manifest.json"
            manifest(manifest_path, 8, root)
            evidence_path = root / "capacity-evidence.json"
            capacity_evidence(evidence_path)
            output = root / "output"
            self.assertEqual(main(["main-design", "--manifest", str(manifest_path), "--capacity-evidence", str(evidence_path), "--output-root", str(output)]), 0)
            design = json.loads((output / "pilot_design_main.json").read_text(encoding="utf-8"))
        self.assertEqual(design["cell_count"], 288)
        self.assertEqual(design["request_row_count"], 1080)
        self.assertEqual(design["capacities"], [1, 2, 4])

    def test_screen_blocks_non_git_checkout_before_subprocess(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            manifest_path = root / "manifest.json"
            manifest(manifest_path, 1, root)
            output = root / "screen"
            self.assertEqual(main(["screen", "--manifest", str(manifest_path), "--output-root", str(output)]), 2)
            result = json.loads((output / "phase0_screening.json").read_text(encoding="utf-8"))
        self.assertFalse(result["subprocesses_started"])
        self.assertIn("Git checkout", result["reason"])

    def test_screen_blocks_active_mergebench_before_subprocess(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            manifest_path = root / "manifest.json"
            manifest(manifest_path, 1, root)
            output = root / "screen"
            resources = {
                "safe": True,
                "measured_execution_allowed": False,
                "mergebench_load_warning": True,
                "reason": "Merge-Bench process detected",
            }
            with patch("pact_artifact.data.delay_calibration.run_pilot.check_workload_environment", return_value=[]), patch(
                "pact_artifact.data.delay_calibration.run_pilot.inspect_resources", return_value=resources
            ):
                self.assertEqual(main(["screen", "--manifest", str(manifest_path), "--output-root", str(output)]), 2)
            result = json.loads((output / "phase0_screening.json").read_text(encoding="utf-8"))
        self.assertFalse(result["subprocesses_started"])
        self.assertIn("Merge-Bench", result["reason"])
        self.assertEqual(result["EXECUTION_STATUS"], "BLOCKED")
        self.assertEqual(result["BLOCK_REASON"], "MERGEBENCH_CONTAMINATION")
        self.assertEqual(result["INSTRUMENTATION_GATE"], "NOT_EVALUATED")
        self.assertEqual(result["MAIN_PILOT_READY"], "NOT_EVALUATED")

    def test_micro_reports_mergebench_block_before_baseline_state(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            manifest_path = root / "manifest.json"
            manifest(manifest_path, 2, root)
            screening = root / "screening.json"
            screening.write_text(json.dumps({"workloads": {}}), encoding="utf-8")
            output = root / "micro"
            resources = {
                "safe": True,
                "measured_execution_allowed": False,
                "mergebench_load_warning": True,
                "reason": "Merge-Bench process detected",
            }
            with patch("pact_artifact.data.delay_calibration.run_pilot.check_workload_environment", return_value=[]), patch(
                "pact_artifact.data.delay_calibration.run_pilot.inspect_resources", return_value=resources
            ):
                self.assertEqual(main(["micro", "--manifest", str(manifest_path), "--screening", str(screening), "--output-root", str(output)]), 2)
            result = json.loads((output / "micro_pilot_validation.json").read_text(encoding="utf-8"))
        self.assertEqual(result["EXECUTION_STATUS"], "BLOCKED")
        self.assertEqual(result["BLOCK_REASON"], "MERGEBENCH_CONTAMINATION")
        self.assertEqual(result["INSTRUMENTATION_GATE"], "NOT_EVALUATED")
        self.assertEqual(result["MAIN_PILOT_READY"], "NOT_EVALUATED")


if __name__ == "__main__":
    unittest.main()
