"""Read-only contract checks for the frozen runtime/analysis protocol audit."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from pact_artifact.coordination.methods.ilp import (
    APPROVED_HIGHS_SOLVER_IDENTITY,
    solver_identity_checksum,
)
from pact_artifact.coordination.parameters import load_parameters
from pact_artifact.coordination.protocol import (
    load_runtime_protocol,
    method_registry_checksum,
)


ROOT = Path(__file__).resolve().parents[2]
AUDIT = ROOT / "artifact/interaction_graph_v3/workload_revision_v3/runtime_protocol_freeze_audit_20260917.json"
PARAMETERS = ROOT / "artifact/configs/parameters.yaml"
CONFIRMATORY_REPORT = ROOT / (
    "artifact/interaction_graph_v2/workload_revision_v2/"
    "episode_manifests_confirmatory_v3_20260916/confirmatory_freeze_report.json"
)

pytestmark = pytest.mark.skipif(
    not AUDIT.exists() or not CONFIRMATORY_REPORT.exists(),
    reason=(
        "runtime freeze audit depends on the separately distributed protected "
        "confirmatory-v3 metadata"
    ),
)


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_freeze_audit_recomputes_protocol_and_parameters_contract() -> None:
    report = json.loads(AUDIT.read_text(encoding="utf-8"))
    protocol = load_runtime_protocol()
    parameters = load_parameters(PARAMETERS)

    assert report["schema"] == "pact.runtime-protocol-freeze-audit/v1"
    assert report["audit_mode"] == "read_only"
    assert report["status"] == "PASS"
    assert report["execution_status"] == "NOT_RUN"
    assert report["allocation_runner_invoked"] is False

    protocol_report = report["protocol"]
    assert protocol_report["path"] == "artifact/configs/runtime_protocol.yaml"
    assert protocol_report["file_sha256"] == _sha256(ROOT / protocol_report["path"])
    assert protocol_report["file_sha256"] == protocol.file_checksum
    assert protocol_report["effective_checksum"] == protocol.checksum
    assert protocol_report["protocol_version"] == "runtime-confirmatory-v2"
    assert protocol_report["seed_namespace"] == "pact/runtime/confirmatory-v2"
    assert protocol_report["seed_slots"] == [0, 1, 2, 3, 4, 5]
    assert protocol_report["repetitions"] == 6
    assert protocol_report["activation_order_policy"] == "hash_shuffle_v1"
    assert protocol_report["tie_breaking_policy"] == "task_local_sha256_v1"
    assert protocol_report["primary_gamma"] == 1.0
    assert protocol_report["gamma_sweep"] == [0.25, 1.0, 4.0]
    assert protocol_report["primary_methods"] == [
        "independent_choice",
        "fixed_order_greedy",
        "conflict_aware_greedy",
        "central_greedy",
        "ilp",
        "pact",
    ]
    assert protocol_report["ablation_methods"] == [
        "pact_no_prices",
        "pact_congestion_only",
        "pact_conflict_only",
        "pact_log_linear",
    ]

    parameters_report = report["parameters"]
    assert parameters_report["path"] == "artifact/configs/parameters.yaml"
    assert parameters_report["file_sha256"] == _sha256(PARAMETERS)
    assert parameters_report["file_sha256"] == parameters.file_checksum
    assert parameters_report["effective_checksum"] == parameters.checksum
    assert parameters_report["gamma_primary"] == 1.0
    assert parameters_report["gamma_sweep"] == [0.25, 1.0, 4.0]


def test_freeze_audit_binds_registry_solver_analysis_and_protected_release() -> None:
    report = json.loads(AUDIT.read_text(encoding="utf-8"))
    protocol = load_runtime_protocol()

    registry = report["method_registry"]
    assert registry["checksum"] == method_registry_checksum(protocol)
    assert registry["primary_methods"] == list(protocol.primary_methods)
    assert registry["ablation_methods"] == list(protocol.ablation_methods)

    assert report["ilp"] == {
        "backend": "highs",
        "solver_time_limit_seconds": 1.0,
        "process_time_limit_seconds": 2.0,
        "threads": 1,
        "relative_gap": 0.0,
        "logical_solver_seed_policy": "sha256_episode_slot_v1",
        "approved_identity": APPROVED_HIGHS_SOLVER_IDENTITY,
        "approved_identity_checksum": solver_identity_checksum(APPROVED_HIGHS_SOLVER_IDENTITY),
        "identity_policy": (
            "fail_closed_on_distribution_and_library_version_mismatch; "
            "native hash retained as provenance"
        ),
    }
    assert report["analysis"] == {
        "bootstrap_samples": 10000,
        "bootstrap_seed": 2027,
        "confidence_level": 0.95,
        "unit": "repository",
        "primary_reference": "independent_choice",
        "exact_reference_status": "optimal",
        "exact_reference_requires_verified_proof": True,
        "exact_reference_filter": [
            "solver_status=optimal",
            "solver_solution_verified=true",
            "solver_optimality_proven=true",
            "solver_allocation_is_reportable=true",
            "solver_process_gone=true",
        ],
    }

    inspected = report["inspected_manifest_scopes"]
    assert inspected["allowed_evidence_classes"] == ["candidate", "synthetic"]
    assert all("confirmatory" not in path for path in inspected["paths"])
    assert report["protected_confirmatory_release"]["execution_status"] == "NOT_RUN"
    assert report["protected_confirmatory_release"]["freeze_status"] == "FROZEN"
    assert report["protected_confirmatory_release"]["validation_status"] == "PASS"
    assert report["protected_confirmatory_release"]["path"].endswith(
        "episode_manifests_confirmatory_v3_20260916"
    )

    protected_report = json.loads(CONFIRMATORY_REPORT.read_text(encoding="utf-8"))
    assert protected_report["status"] == "PASS"
    assert protected_report["evidence_class"] == "confirmatory"
    assert report["runner_imported"] is False
