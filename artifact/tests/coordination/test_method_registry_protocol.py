from __future__ import annotations

from dataclasses import replace

import pytest

from pact_artifact.coordination.contracts import CoordinationInstance, RunBudget
from pact_artifact.coordination import methods as methods_module
from pact_artifact.coordination import protocol as protocol_module
from pact_artifact.coordination.runtime import RuntimeRunSpec, derive_runtime_seed
from pact_artifact.coordination.methods import IndependentChoice
from pact_artifact.game import (
    AgentId,
    Allocation,
    Bundle,
    CandidateSet,
    GameConfig,
    ResourceId,
)


class _ZeroGraph:
    def neighbors(self, resource):
        return ()

    def weight(self, left, right):
        return 0.0

    def collision_weight(self, resource):
        return 0.0


class _UnitDelay:
    def delay(self, resource, occupancy):
        return 1.0


def _synthetic_instance() -> CoordinationInstance:
    first = Bundle([ResourceId("repo:first")])
    second = Bundle([ResourceId("repo:second")])
    task_a = AgentId("task-a")
    task_b = AgentId("task-b")
    candidates = {
        task_a: CandidateSet([first, second]),
        task_b: CandidateSet([first, second]),
    }
    return CoordinationInstance(
        candidates=candidates,
        initial_allocation=Allocation({task_a: first, task_b: first}),
        graph=_ZeroGraph(),
        delays=_UnitDelay(),
        game_config=GameConfig(gamma=1.0),
        activation_order=(task_b, task_a),
    )


def test_protocol_registry_matches_exact_primary_and_ablation_order():
    protocol = protocol_module.load_runtime_protocol()

    assert protocol.primary_methods == methods_module.PRIMARY_METHODS == (
        "independent_choice",
        "fixed_order_greedy",
        "conflict_aware_greedy",
        "central_greedy",
        "ilp",
        "pact",
    )
    assert protocol.ablation_methods == methods_module.ABLATION_METHODS == (
        "pact_no_prices",
        "pact_congestion_only",
        "pact_conflict_only",
        "pact_log_linear",
    )
    assert callable(getattr(methods_module, "validate_method_registry", None))
    methods_module.validate_method_registry(protocol)
    assert tuple(methods_module.RUNNABLE_METHODS) == (
        *methods_module.PRIMARY_METHODS,
        *methods_module.ABLATION_METHODS,
    )


def test_method_registry_checksum_is_sensitive_to_registry_order_and_names():
    protocol = protocol_module.load_runtime_protocol()
    checksum = protocol_module.method_registry_checksum(protocol)

    reordered = replace(
        protocol,
        protocol_version="runtime-test-v1",
        primary_methods=tuple(reversed(protocol.primary_methods)),
    )
    renamed_configs = dict(protocol.method_configs)
    renamed_configs["pact_other"] = renamed_configs["pact_no_prices"]
    renamed = replace(
        protocol,
        protocol_version="runtime-test-v1",
        ablation_methods=("pact_no_prices", "pact_congestion_only", "pact_conflict_only", "pact_other"),
        method_configs=renamed_configs,
    )

    assert protocol_module.method_registry_checksum(reordered) != checksum
    assert protocol_module.method_registry_checksum(renamed) != checksum


def test_protocol_cells_cover_registered_methods_gammas_slots_and_repetitions():
    protocol = protocol_module.load_runtime_protocol()
    cells = tuple(
        protocol_module.iter_protocol_cells(protocol, episode_id="synthetic-episode")
    )

    assert len(cells) == 10 * 3 * 6 * 6
    assert len({cell.cell_id for cell in cells}) == len(cells)
    assert len({
        (cell.method_id, cell.gamma, cell.seed_slot, cell.repetition_index)
        for cell in cells
    }) == len(cells)
    assert {cell.method_id for cell in cells} == set(
        (*protocol.primary_methods, *protocol.ablation_methods)
    )
    assert {cell.gamma for cell in cells} == set(protocol.gamma_sweep)
    assert {cell.seed_slot for cell in cells} == set(protocol.seed_slots)
    assert {cell.repetition_index for cell in cells} == set(range(protocol.repetitions))


def test_repetition_domain_separates_runtime_seeds_without_using_manifest_controls():
    protocol = protocol_module.load_runtime_protocol()
    cells = tuple(
        cell
        for cell in protocol_module.iter_protocol_cells(
            protocol, episode_id="synthetic-episode"
        )
        if cell.method_id == "independent_choice"
        and cell.gamma == protocol.primary_gamma
        and cell.seed_slot == 0
    )

    assert len({cell.runtime_seed for cell in cells}) == protocol.repetitions
    assert [cell.repetition_index for cell in cells] == list(range(protocol.repetitions))


def test_activation_order_canonicalizes_task_id_input_before_shuffling():
    protocol = protocol_module.load_runtime_protocol()

    forward = protocol.activation_order("synthetic-episode", ("task-b", "task-a"), 0)
    reverse = protocol.activation_order("synthetic-episode", ("task-a", "task-b"), 0)

    assert forward == reverse
    assert set(forward) == {"task-a", "task-b"}


def test_runtime_spec_seed_for_separates_every_repetition_stream():
    protocol = protocol_module.load_runtime_protocol()
    task_ids = ("task-a", "task-b")
    first = RuntimeRunSpec.from_protocol(
        protocol,
        episode_id="synthetic-episode",
        task_ids=task_ids,
        method_id="pact",
        gamma=protocol.primary_gamma,
        seed_slot=0,
        repetition_index=0,
    )
    second = RuntimeRunSpec.from_protocol(
        protocol,
        episode_id="synthetic-episode",
        task_ids=task_ids,
        method_id="pact",
        gamma=protocol.primary_gamma,
        seed_slot=0,
        repetition_index=1,
    )

    assert first.seed_for("synthetic-episode", "method", method_id="pact") != second.seed_for(
        "synthetic-episode", "method", method_id="pact"
    )
    assert second.seed_for("synthetic-episode", "activation") == derive_runtime_seed(
        protocol.seed_namespace,
        "synthetic-episode",
        0,
        "activation/repetition/1",
    )


@pytest.mark.parametrize("tampered_field", ("effective_seed", "activation_order"))
def test_runner_rejects_dataclasses_replace_protocol_control_tampering_before_method(
    tampered_field, tmp_path
):
    from pact_artifact.coordination import AllocationRunner, adapt, load_parameters
    from pact_artifact.coordination.workload.manifest import build_manifest
    from pact_artifact.coordination.workload.demand import TaskDemand
    from pact_artifact.coordination.workload.placement import CandidateGeneration, ReplicaTopology
    from pact_artifact.coordination.workload.routable import AbstractInteraction

    manifest = build_manifest(
        episode_id="synthetic-runner-episode",
        repository="example/runtime",
        revision="0" * 40,
        demands=tuple(
            TaskDemand(
                task_id=f"task-{index}",
                granularity="file",
                repo_resources=(f"pkg/{index}.py",),
                required_tests=(),
            )
            for index in range(2)
        ),
        generation=CandidateGeneration(
            "uniform_workspace_worker_product",
            1,
            ReplicaTopology(workspace_replicas=2, validation_workers=1),
        ),
        interaction=AbstractInteraction(),
        interaction_provenance="synthetic",
        seed=17,
        activation_order=("task-0", "task-1"),
        notes={"evidence_class": "builder_smoke"},
    )
    protocol = protocol_module.load_runtime_protocol()
    spec = RuntimeRunSpec.from_protocol(
        protocol,
        episode_id=manifest.episode_id,
        task_ids=tuple(manifest.demands()),
        method_id="independent_choice",
        gamma=protocol.primary_gamma,
        seed_slot=0,
        repetition_index=0,
    )
    if tampered_field == "effective_seed":
        tampered = replace(spec, effective_seed=spec.effective_seed + 1)
    else:
        tampered = replace(spec, activation_order=tuple(reversed(spec.activation_order)))
    episode = adapt(manifest, load_parameters(), runtime_spec=tampered)

    class TrackingMethod:
        name = "independent_choice"
        called = False

        def run(self, instance, budget):
            self.called = True
            raise AssertionError("tampered runtime controls reached method invocation")

    method = TrackingMethod()
    with pytest.raises(ValueError, match="protocol-derived"):
        AllocationRunner(
            episode, run_id="tampered-runtime", runtime_spec=tampered
        ).run(
            method, tmp_path / f"{tampered_field}.jsonl"
        )
    assert method.called is False


def test_independent_choice_uses_runtime_activation_order_for_budget_boundary():
    instance = _synthetic_instance()
    result = IndependentChoice().run(instance, RunBudget(seed=17, max_decisions=1))

    assert result.decisions == 1
    assert result.final_allocation.bundle_of(AgentId("task-a")) == Bundle(
        [ResourceId("repo:first")]
    )
    assert result.final_allocation.bundle_of(AgentId("task-b")) in instance.candidates[
        AgentId("task-b")
    ]


def test_method_registry_rejects_a_missing_or_extra_runtime_method():
    protocol = protocol_module.load_runtime_protocol()
    original = dict(methods_module.RUNNABLE_METHODS)
    try:
        methods_module.RUNNABLE_METHODS.pop("pact")
        with pytest.raises(ValueError, match="registry"):
            methods_module.validate_method_registry(protocol)
    finally:
        methods_module.RUNNABLE_METHODS.clear()
        methods_module.RUNNABLE_METHODS.update(original)
