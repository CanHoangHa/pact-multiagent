import hashlib
import unittest
from dataclasses import replace

from pact_artifact.coordination.provenance import (
    ArtifactLifecycle,
    BlindedVarianceInputs,
    CellKey,
    CellPlanLock,
    ConfirmatoryEstimandLock,
    ExecutionEnvironmentIdentity,
    SampleSizeAdaptationRule,
    SupersessionRecord,
    canonical_json_sha256,
    reject_duplicate_cell_keys,
)


CHECKSUM = "a" * 64


def environment() -> ExecutionEnvironmentIdentity:
    return ExecutionEnvironmentIdentity(
        execution_commit="0123456789abcdef0123456789abcdef01234567",
        repo_tree_sha256=CHECKSUM,
        image_digest="sha256:" + CHECKSUM,
        python_version="3.12.1",
        package_lock_sha256=CHECKSUM,
        package_set_sha256=CHECKSUM,
        solver_identity="highs",
        solver_version="1.7.2",
        protocol_checksum=CHECKSUM,
        parameters_checksum=CHECKSUM,
        parameters_file_checksum=CHECKSUM,
        method_registry_checksum=CHECKSUM,
        bundle_checksum=CHECKSUM,
        manifest_list_checksum=CHECKSUM,
    )


class ProvenanceTests(unittest.TestCase):
    def test_canonical_json_is_order_independent(self) -> None:
        left = canonical_json_sha256({"b": 2, "a": [True, "x"]})
        right = canonical_json_sha256({"a": [True, "x"], "b": 2})
        self.assertEqual(left, right)
        self.assertEqual(left, hashlib.sha256(b'{"a":[true,"x"],"b":2}').hexdigest())

    def test_environment_identity_is_immutable_and_validated(self) -> None:
        value = environment()
        with self.assertRaises(AttributeError):
            value.solver_version = "other"  # type: ignore[misc]
        with self.assertRaises(ValueError):
            replace(value, bundle_checksum="bad")

    def test_cell_plan_has_one_primary_gamma_and_rejects_duplicates(self) -> None:
        first = CellKey("m1", "ilp", 1.0)
        with self.assertRaises(ValueError):
            reject_duplicate_cell_keys((first, first))
        lock = CellPlanLock(
            cell_plan_id="primary-1",
            cell_plan_family="primary_gamma",
            cell_plan_checksum=CellPlanLock.checksum_for((first,)),
            gamma_values=(1.0,),
            bundle_checksum=CHECKSUM,
            manifest_list_checksum=CHECKSUM,
            protocol_checksum=CHECKSUM,
            parameters_checksum=CHECKSUM,
            method_registry_checksum=CHECKSUM,
            cell_keys=(first,),
        )
        self.assertEqual(lock.cell_plan_family, "primary_gamma")
        with self.assertRaises(ValueError):
            CellPlanLock(
                cell_plan_id="bad",
                cell_plan_family="primary_gamma",
                cell_plan_checksum=CellPlanLock.checksum_for(()),
                gamma_values=(1.0, 2.0),
                bundle_checksum=CHECKSUM,
                manifest_list_checksum=CHECKSUM,
                protocol_checksum=CHECKSUM,
                parameters_checksum=CHECKSUM,
                method_registry_checksum=CHECKSUM,
            )
        with self.assertRaisesRegex(ValueError, "canonical cell keys"):
            replace(lock, cell_plan_checksum=CHECKSUM)

    def test_lifecycle_is_separate_from_evidence_class(self) -> None:
        active = ArtifactLifecycle()
        self.assertEqual(active.artifact_status, "active")
        with self.assertRaises(ValueError):
            ArtifactLifecycle(
                artifact_status="superseded",
                analysis_eligibility="eligible",
                resume_eligible=False,
            )
        with self.assertRaises(ValueError):
            ArtifactLifecycle(
                artifact_status="superseded",
                analysis_eligibility="audit_only",
                resume_eligible=True,
            )

    def test_estimand_lock_is_pre_pilot_and_exact_is_n_le_16_only(self) -> None:
        lock = ConfirmatoryEstimandLock.create(
            endpoint_metric="modeled_social_cost",
            comparator_reference="independent_choice",
            primary_gamma=1.0,
            manifest_collapse_rule="mean_within_manifest",
            repository_aggregation_rule="mean_then_repository_bootstrap",
            missing_data_rule="complete_registered_pairs",
        )
        self.assertEqual(
            lock.reference_class(
                task_count=16,
                solution_verified=True,
                optimality_proven=True,
                process_gone=True,
            ),
            "exact",
        )
        self.assertEqual(
            lock.reference_class(
                task_count=32,
                solution_verified=True,
                optimality_proven=True,
            ),
            "budgeted",
        )
        self.assertEqual(
            lock.reference_class(
                task_count=16,
                solution_verified=True,
                optimality_proven=False,
            ),
            "no_solution",
        )
        with self.assertRaises(ValueError):
            replace(lock, comparator_reference="changed")

    def test_supersession_is_never_resumable(self) -> None:
        record = SupersessionRecord("old-run", "schema migration", CHECKSUM)
        self.assertEqual(record.artifact_status, "superseded")
        self.assertEqual(record.analysis_eligibility, "audit_only")
        self.assertFalse(record.resume_eligible)
        with self.assertRaises(ValueError):
            SupersessionRecord("old-run", "bad", CHECKSUM, resume_eligible=True)

    def test_sample_size_rule_only_keeps_or_increases(self) -> None:
        rule = SampleSizeAdaptationRule(4, 20, 2, 1.0, 1.96, 0.84)
        kept = rule.decide(BlindedVarianceInputs(6, 0.1, 20))
        increased = rule.decide(BlindedVarianceInputs(6, 4.0, 20))
        insufficient = rule.decide(BlindedVarianceInputs(6, 100.0, 20))
        self.assertEqual(kept.status, "keep")
        self.assertGreaterEqual(increased.final_repository_count, kept.final_repository_count)
        self.assertEqual(insufficient.status, "insufficient")
        self.assertEqual(insufficient.final_repository_count, 6)


if __name__ == "__main__":
    unittest.main()
    ConfirmatoryEstimandLock,
