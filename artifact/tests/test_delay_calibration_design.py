from __future__ import annotations

import unittest

from pact_artifact.data.delay_calibration.design import (
    build_capacity_sweep_design,
    build_main_design,
    build_micro_design,
    randomized_execution_order,
)
from pact_artifact.data.delay_calibration.models import WorkloadSpec


def workload(index: int, fold: str) -> WorkloadSpec:
    return WorkloadSpec(
        workload_id=f"w{index}",
        repository_id=f"org/repo{index}",
        repository_path=f"repos/repo{index}",
        repository_commit=f"commit{index}",
        command=("python", "-c", "print('ok')"),
        timeout_seconds=30,
        size_stratum="small" if index < 3 else "medium" if index < 6 else "large",
        runtime_class="short",
        fold=fold,
    )


class DelayPilotDesignTests(unittest.TestCase):
    def test_micro_design_has_16_cells_and_k_request_slots(self):
        design = build_micro_design([workload(0, "calibration"), workload(1, "held_out")])
        self.assertEqual(len(design.cells), 16)
        self.assertEqual(sum(len(cell.request_indices) for cell in design.cells), 60)
        self.assertTrue(all(cell.request_indices == tuple(range(1, cell.k_requested + 1)) for cell in design.cells))

    def test_capacity_sweep_has_288_cells_and_never_uses_heldout(self):
        workloads = [workload(i, "calibration") for i in range(6)]
        design = build_capacity_sweep_design(workloads)
        self.assertEqual(len(design.cells), 288)
        self.assertEqual(sum(len(cell.request_indices) for cell in design.cells), 1080)
        self.assertEqual({cell.capacity_slots for cell in design.cells}, {1, 2, 4, 8})
        self.assertEqual({cell.fold for cell in design.cells}, {"calibration"})

    def test_main_design_has_288_cells_and_six_two_fold_split(self):
        workloads = [workload(i, "calibration" if i < 6 else "held_out") for i in range(8)]
        design = build_main_design(workloads)
        self.assertEqual(len(design.cells), 288)
        self.assertEqual(sum(len(cell.request_indices) for cell in design.cells), 1080)
        self.assertEqual({cell.capacity_slots for cell in design.cells}, {1, 2, 4})
        self.assertEqual({cell.fold for cell in design.cells}, {"calibration", "held_out"})
        self.assertEqual({cell.workload_id for cell in design.cells if cell.fold == "calibration"}, {f"w{i}" for i in range(6)})
        self.assertEqual({cell.workload_id for cell in design.cells if cell.fold == "held_out"}, {"w6", "w7"})

    def test_order_is_deterministic_and_randomizes_within_blocks(self):
        workloads = [workload(i, "calibration" if i < 6 else "held_out") for i in range(8)]
        first = randomized_execution_order(build_main_design(workloads, seed=20260911))
        second = randomized_execution_order(build_main_design(workloads, seed=20260911))
        self.assertEqual([cell.cell_id for cell in first], [cell.cell_id for cell in second])
        block = [cell for cell in first if cell.workload_id == "w0" and cell.capacity_slots == 1]
        self.assertNotEqual([(cell.k_requested, cell.repetition) for cell in block], sorted((cell.k_requested, cell.repetition) for cell in block))

    def test_main_design_rejects_wrong_fold_counts(self):
        with self.assertRaises(ValueError):
            build_main_design([workload(i, "calibration") for i in range(8)])


if __name__ == "__main__":
    unittest.main()
