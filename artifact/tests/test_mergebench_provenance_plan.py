from __future__ import annotations

import tempfile
import unittest
from dataclasses import dataclass
from pathlib import Path

from pact_artifact.data.mergebench_v2 import SOURCE_CASE_COUNT
from pact_artifact.data.mergebench_v2.provenance_pipeline import (
    CheckpointStore,
    SourceLedger,
    build_provenance_plan,
    load_repository_candidates,
)
from pact_artifact.data.mergebench_v2.partition_finalizer import validate_partition_accounting
from pact_artifact.data.mergebench_v2.resource_guard import GuardAction, ResourceGuard
from pact_artifact.data.mergebench_v2.supervisor import SupervisorConfig


@dataclass(frozen=True)
class PartitionFixture:
    partition_id: str
    language: str
    official_case_count: int


class MergeBenchProvenancePlanTests(unittest.TestCase):
    def test_provenance_profile_is_bounded_for_16_gib_machine(self):
        config = SupervisorConfig.provenance_pass(Path("/tmp/mergebench-cache"))

        self.assertEqual(config.max_logical_workers, 4)
        self.assertEqual(config.max_active_repositories, 2)
        self.assertEqual(config.max_git_network_slots, 2)
        self.assertEqual(config.max_cpu_analysis_slots, 2)
        self.assertEqual(config.max_heavy_filesystem_slots, 1)
        self.assertEqual(config.max_build_test_slots, 0)
        self.assertEqual(config.ram_soft_limit_bytes, 12 * 1024**3)
        self.assertEqual(config.ram_hard_limit_bytes, 14 * 1024**3)
        self.assertEqual(config.disk_safety_floor_bytes, 25 * 1024**3)
        self.assertEqual(config.cache_policy.ceiling_bytes, 60 * 1024**3)
        self.assertEqual(config.cache_policy.safety_floor_bytes, 25 * 1024**3)

    def test_resource_guard_stops_scheduling_at_soft_or_disk_floor(self):
        config = SupervisorConfig.provenance_pass(Path("/tmp/mergebench-cache"))
        guard = ResourceGuard(
            config,
            rss_reader=lambda: 12 * 1024**3,
            disk_reader=lambda: 100 * 1024**3,
        )
        self.assertEqual(guard.check().action, GuardAction.STOP_SCHEDULING)

        guard = ResourceGuard(
            config,
            rss_reader=lambda: 11 * 1024**3,
            disk_reader=lambda: 25 * 1024**3,
        )
        self.assertEqual(guard.check().action, GuardAction.STOP_SCHEDULING)

    def test_resource_guard_pauses_at_hard_ram_limit(self):
        config = SupervisorConfig.provenance_pass(Path("/tmp/mergebench-cache"))
        guard = ResourceGuard(
            config,
            rss_reader=lambda: 14 * 1024**3,
            disk_reader=lambda: 100 * 1024**3,
        )
        self.assertEqual(guard.check().action, GuardAction.PAUSE_ACTIVE)

    def _rows(self):
        return [
            {"case_id": "case-a", "language": "python", "split": "test"},
            {"case_id": "case-b", "language": "java", "split": "train"},
        ]

    def test_source_ledger_requires_exactly_one_terminal_status_per_case(self):
        ledger = SourceLedger.from_rows(self._rows(), expected_count=2)
        ledger.record("case-a", "COMPLETE", repository_uid="repo-a")
        ledger.record("case-b", "REPLAY_MISMATCH", failure_class="REPLAY_MISMATCH")

        summary = ledger.assert_complete()
        self.assertEqual(summary["accounted_cases"], 2)
        self.assertTrue(summary["accounting_passed"])
        self.assertEqual(summary["status_counts"], {"COMPLETE": 1, "REPLAY_MISMATCH": 1})

        with self.assertRaises(ValueError):
            ledger.record("case-a", "COMPLETE")

    def test_source_ledger_rejects_unknown_and_incomplete_cases(self):
        ledger = SourceLedger.from_rows(self._rows(), expected_count=2)
        with self.assertRaises(ValueError):
            ledger.record("not-in-source", "COMPLETE")
        ledger.record("case-a", "COMPLETE")
        with self.assertRaises(ValueError):
            ledger.assert_complete()

    def test_checkpoint_store_round_trips_atomically(self):
        with tempfile.TemporaryDirectory() as directory:
            store = CheckpointStore(Path(directory))
            checkpoint = {"run_id": "run-1", "partition_id": "python", "next_repository_index": 3}
            path = store.save(checkpoint)
            self.assertTrue(path.exists())
            self.assertEqual(store.load("run-1", "python"), checkpoint)
            self.assertFalse(path.with_suffix(path.suffix + ".tmp").exists())

    def test_repository_input_rejects_http_placeholder_instead_of_zero_rows(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "builder_input.csv"
            path.write_text("404: Not Found", encoding="utf-8")
            with self.assertRaises(ValueError):
                load_repository_candidates(path)

            path.write_text("idx,repository,language\n1,o/r,python\n1,o/r,python\n", encoding="utf-8")
            self.assertEqual(load_repository_candidates(path), ["o/r"])

    def test_plan_has_all_official_partitions_and_is_non_executing(self):
        specs = tuple(
            PartitionFixture(partition_id, language, count)
            for partition_id, language, count in (
                ("c", "c", 630),
                ("cpp", "cpp", 787),
                ("csharp", "csharp", 889),
                ("go", "go", 676),
                ("javascript", "javascript", 759),
                ("typescript", "typescript", 799),
                ("java_train", "java", 3424),
                ("java_test", "java", 1663),
                ("php", "php", 574),
                ("python", "python", 761),
                ("ruby", "ruby", 653),
                ("rust", "rust", 716),
            )
        )
        plan = build_provenance_plan(
            run_id="plan-1",
            partition_specs=specs,
            repository_counts={spec.partition_id: 1 for spec in specs},
            config=SupervisorConfig.provenance_pass(Path("/tmp/mergebench-cache")),
        )

        self.assertEqual(plan["source_cases"], SOURCE_CASE_COUNT)
        self.assertEqual(plan["partition_count"], 12)
        self.assertEqual(plan["official_case_count"], SOURCE_CASE_COUNT)
        self.assertEqual(plan["execution"], "PLAN_ONLY")
        self.assertFalse(plan["production_run_started"])
        self.assertEqual(sum(row["official_case_count"] for row in plan["partitions"]), SOURCE_CASE_COUNT)

    def test_partition_accounting_counts_complete_cases(self):
        result = validate_partition_accounting(
            [{
                "partition_id": "python",
                "official_target": SOURCE_CASE_COUNT,
                "complete": SOURCE_CASE_COUNT,
                "exact_recovered": 0,
                "ambiguous": 0,
                "unresolved": 0,
                "terminal_failure": 0,
                "state": "FULL_COMPLETE",
            }],
            {"python": SOURCE_CASE_COUNT},
        )
        self.assertEqual(result["accounted"], SOURCE_CASE_COUNT)


if __name__ == "__main__":
    unittest.main()
