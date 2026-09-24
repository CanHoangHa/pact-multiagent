from __future__ import annotations

from pathlib import Path

import pytest
from pact_artifact.coordination import PRIMARY_METHODS
from pact_artifact.coordination.protocol import load_runtime_protocol
from pact_artifact.coordination.workload import (
    AbstractInteraction,
    CandidateGeneration,
    ReplicaTopology,
    TaskDemand,
    build_manifest,
)
from pact_artifact.data.confirmatory.pilot_gate import evaluate_pilot_gate
from pact_artifact.data.confirmatory.pilot_summary import (
    PilotSummaryError,
    summarize_pilot,
)


def decision():
    return {
        "schema": "pact.static-allocation-data-protocol/v1",
        "repository_protocol": {
            "pilot_repositories": 5,
            "initial_confirmatory_repositories": 20,
            "maximum_confirmatory_repositories": 40,
        },
        "episode_protocol": {"activation_seeds": [11, 12]},
        "power_protocol": {
            "sesoi_relative_cost_reduction": 0.1,
            "target_power": 0.8,
            "alpha": 0.05,
            "monte_carlo_error_ratio_threshold": 0.2,
            "maximum_activation_seeds": 12,
        },
    }


def pilot_rows():
    rows = []
    manifests = {}
    for repository_index in range(5):
        repository = f"example/repo-{repository_index}"
        demands = [
            TaskDemand(
                task_id=f"{repository}-task-{task_index}",
                granularity="file",
                repo_resources=(f"src/mod_{task_index}.py",),
                required_tests=(f"tests/test_{task_index}.py",),
            )
            for task_index in range(2)
        ]
        for seed_index, seed in enumerate((11, 12)):
            manifest = build_manifest(
                episode_id=f"ep-{repository_index}-{seed_index}",
                repository=repository,
                revision=str(repository_index) * 40,
                demands=demands,
                generation=CandidateGeneration(
                    generator="uniform_workspace_worker_product",
                    generator_version=1,
                    topology=ReplicaTopology(
                        workspace_replicas=2, validation_workers=2
                    ),
                ),
                interaction=AbstractInteraction(edges={}, collision={}),
                interaction_provenance="test",
                seed=seed,
                notes={"evidence_class": "pilot"},
            )
            checksum = manifest.checksum()
            manifests[checksum] = manifest
            baseline = 100.0 + 5.0 * repository_index
            pact = baseline * (0.82 + 0.025 * repository_index + 0.005 * seed_index)
            for method_index, method in enumerate(PRIMARY_METHODS):
                cost = (
                    pact
                    if method == "pact"
                    else baseline
                    if method == "independent_choice"
                    else baseline + method_index
                )
                rows.append(
                    {
                        "episode_id": manifest.episode_id,
                        "method": method,
                        "manifest_checksum": checksum,
                        "modeled_social_cost": str(cost),
                        "evidence_class": "pilot",
                    }
                )
    return rows, manifests


def test_summary_exposes_only_blinded_design_quantities():
    rows, manifests = pilot_rows()
    summary = summarize_pilot(
        rows, manifests, decision(), bootstrap_samples=200, bootstrap_seed=7
    )

    assert summary["method_blinded"] is True
    assert 0 <= summary["estimated_power_at_initial_repositories"] <= 1
    assert summary["monte_carlo_error_to_between_repository_variation"] >= 0
    assert "effect_estimate" not in summary
    assert "winner" not in summary
    assert "method" not in summary
    assert evaluate_pilot_gate(decision(), summary)["status"] == "PILOT_GATE_DECISION"


def test_summary_rejects_incomplete_method_pairing():
    rows, manifests = pilot_rows()
    rows.pop()
    with pytest.raises(PilotSummaryError, match="frozen primary methods"):
        summarize_pilot(rows, manifests, decision(), bootstrap_samples=20)


def test_summary_is_invariant_to_input_order():
    rows, manifests = pilot_rows()
    forward = summarize_pilot(
        rows, manifests, decision(), bootstrap_samples=100, bootstrap_seed=9
    )
    reverse = summarize_pilot(
        list(reversed(rows)),
        manifests,
        decision(),
        bootstrap_samples=100,
        bootstrap_seed=9,
    )
    assert forward == reverse


def test_summary_pairs_and_validates_the_complete_runtime_grid():
    legacy_rows, manifests = pilot_rows()
    protocol = load_runtime_protocol()
    rows = []
    for row in legacy_rows:
        for seed_slot in protocol.seed_slots:
            for repetition_index in range(protocol.repetitions):
                rows.append(
                    {
                        **row,
                        "gamma": str(protocol.primary_gamma),
                        "protocol_checksum": protocol.checksum,
                        "seed_slot": str(seed_slot),
                        "repetition_index": str(repetition_index),
                    }
                )

    summary = summarize_pilot(
        rows,
        manifests,
        decision(),
        runtime_protocol=protocol,
        bootstrap_samples=50,
        bootstrap_seed=11,
    )

    assert summary["runtime_protocol_checksum"] == protocol.checksum
    assert summary["runtime_cells_per_episode"] == 36

    rows.pop()
    with pytest.raises(
        PilotSummaryError,
        match="frozen primary methods|runtime grid|frozen method cell plan",
    ):
        summarize_pilot(
            rows,
            manifests,
            decision(),
            runtime_protocol=protocol,
            bootstrap_samples=20,
        )


def test_summary_accepts_registered_one_ilp_cell_per_episode():
    legacy_rows, manifests = pilot_rows()
    protocol = load_runtime_protocol(
        Path(__file__).parents[2] / "configs" / "runtime_protocol_v5.yaml"
    )
    rows = []
    for row in legacy_rows:
        for seed_slot in protocol.seed_slots:
            for repetition_index in range(protocol.repetitions):
                if row["method"] == "ilp" and (
                    seed_slot != protocol.seed_slots[0] or repetition_index != 0
                ):
                    continue
                rows.append(
                    {
                        **row,
                        "gamma": str(protocol.primary_gamma),
                        "protocol_checksum": protocol.checksum,
                        "seed_slot": str(seed_slot),
                        "repetition_index": str(repetition_index),
                    }
                )

    summary = summarize_pilot(
        rows,
        manifests,
        decision(),
        runtime_protocol=protocol,
        bootstrap_samples=50,
        bootstrap_seed=11,
    )

    assert summary["runtime_protocol_checksum"] == protocol.checksum
    assert summary["runtime_cells_per_episode"] == 36

    missing_ilp = next(index for index, row in enumerate(rows) if row["method"] == "ilp")
    rows.pop(missing_ilp)
    with pytest.raises(PilotSummaryError, match="frozen method cell plan"):
        summarize_pilot(
            rows,
            manifests,
            decision(),
            runtime_protocol=protocol,
            bootstrap_samples=20,
        )
