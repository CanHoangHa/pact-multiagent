from __future__ import annotations

from dataclasses import replace

import pytest

from pact_artifact.coordination import (
    AllocationRunner,
    IndependentChoice,
    adapt,
    load_parameters,
)
from pact_artifact.coordination.runtime import (
    RuntimeRunSpec,
    activation_order_checksum,
    derive_runtime_seed,
    validate_activation_order,
)
from pact_artifact.coordination.protocol import (
    load_runtime_protocol,
    require_approved_runtime_protocol,
)
from pact_artifact.coordination.confirmatory_guard import (
    ConfirmatoryExecutionBlocked,
    assert_execution_allowed,
)
from pact_artifact.coordination.workload.demand import TaskDemand
from pact_artifact.coordination.workload.manifest import build_manifest
from pact_artifact.coordination.workload.placement import (
    CandidateGeneration,
    ReplicaTopology,
)
from pact_artifact.coordination.workload.routable import AbstractInteraction


def test_runtime_protocol_v5_locks_estimand_and_separates_sensitivity():
    protocol = load_runtime_protocol("artifact/configs/runtime_protocol_v5.yaml")
    require_approved_runtime_protocol(protocol)
    assert protocol.protocol_version == "runtime-confirmatory-v5"
    assert protocol.analysis["evidence_class"] == "confirmatory"
    assert protocol.analysis["exact_reference_max_tasks"] == 16
    assert tuple(protocol.analysis["sensitivity_gammas"]) == (0.25, 4.0)
    assert protocol.analysis["sample_size_adaptation"]["allowed_actions"] == (
        "keep",
        "increase",
    )
    assert protocol.analysis["sample_size_adaptation"]["k_min"] == 20
    assert protocol.analysis["sample_size_adaptation"]["k_max"] == 40
    assert protocol.analysis["sample_size_adaptation"]["block_size"] == 20


def test_v5_runner_requires_verified_execution_context():
    protocol = load_runtime_protocol("artifact/configs/runtime_protocol_v5.yaml")
    manifest = make_manifest()
    spec = RuntimeRunSpec.from_protocol(
        protocol,
        episode_id=manifest.episode_id,
        task_ids=tuple(manifest.demands()),
        method_id="independent_choice",
        gamma=protocol.primary_gamma,
        seed_slot=protocol.seed_slots[0],
        repetition_index=0,
    )
    episode = adapt(manifest, load_parameters(), runtime_spec=spec)
    with pytest.raises(ValueError, match="execution context"):
        AllocationRunner(episode, run_id="v5-context-required", runtime_spec=spec)
    with pytest.raises(ValueError, match="execution context"):
        AllocationRunner(
            episode,
            run_id="v5-boolean-bypass-rejected",
            runtime_spec=spec,
            allow_confirmatory=True,
        )


def make_manifest():
    tasks = tuple(
        TaskDemand(
            task_id=f"task-{index}",
            granularity="file",
            repo_resources=(f"pkg/{index}.py",),
            required_tests=(),
        )
        for index in range(3)
    )
    return build_manifest(
        episode_id="runtime-episode",
        repository="example/runtime",
        revision="0" * 40,
        demands=tasks,
        generation=CandidateGeneration(
            "uniform_workspace_worker_product",
            1,
            ReplicaTopology(workspace_replicas=2, validation_workers=1),
        ),
        interaction=AbstractInteraction(),
        interaction_provenance="synthetic",
        seed=20260915,
        activation_order=("task-0", "task-1", "task-2"),
        notes={"evidence_class": "builder_smoke"},
    )


def runtime_spec(manifest, *, order=None, seed_slot=3):
    return RuntimeRunSpec(
        protocol_version="runtime-v1",
        seed_namespace="engineering-pilot",
        seed_slot=seed_slot,
        effective_seed=derive_runtime_seed(
            "engineering-pilot", manifest.episode_id, seed_slot, "method", "independent_choice"
        ),
        activation_order=tuple(order or manifest.activation_order),
        method_id="independent_choice",
        gamma=1.0,
        solver_config={},
    )


def manually_constructed_production_spec(manifest, *, protocol_version, protocol_checksum):
    return RuntimeRunSpec(
        protocol_version=protocol_version,
        seed_namespace="pact/runtime/confirmatory-v1",
        seed_slot=0,
        effective_seed=17,
        activation_order=tuple(manifest.activation_order),
        method_id="independent_choice",
        gamma=1.0,
        solver_config={},
        protocol_checksum=protocol_checksum,
        repetition_index=0,
    )


def test_seed_derivation_is_stable_and_domain_separated():
    base = derive_runtime_seed("ns", "episode", 0, "method", "pact")
    assert base == derive_runtime_seed("ns", "episode", 0, "method", "pact")
    assert base != derive_runtime_seed("ns", "episode", 0, "activation")
    assert base != derive_runtime_seed("ns", "episode", 1, "method", "pact")
    assert base != derive_runtime_seed("ns", "other", 0, "method", "pact")
    assert base != derive_runtime_seed("ns", "episode", 0, "method", "ilp")


def test_runtime_spec_rejects_invalid_activation_orders():
    manifest = make_manifest()
    with pytest.raises(ValueError, match="permutation"):
        validate_activation_order(
            ("task-0", "task-0", "task-1"), tuple(manifest.demands())
        )


def test_runtime_seed_and_order_override_legacy_manifest_controls(tmp_path):
    manifest = make_manifest()
    original_checksum = manifest.checksum()
    order = tuple(reversed(manifest.activation_order))
    spec = runtime_spec(manifest, order=order, seed_slot=7)
    parameters = load_parameters()
    episode = adapt(manifest, parameters, runtime_spec=spec)

    assert episode.instance.activation_order == tuple(
        __import__("pact_artifact").game.AgentId(task_id) for task_id in order
    )
    assert episode.manifest.seed == 20260915
    assert episode.manifest.activation_order == ("task-0", "task-1", "task-2")
    assert episode.manifest.checksum() == original_checksum

    outcome = AllocationRunner(
        episode, run_id="runtime-test", runtime_spec=spec
    ).run(IndependentChoice(), tmp_path / "events.jsonl")
    assert outcome.identity.seed == spec.effective_seed
    assert outcome.identity.runtime_seed == spec.effective_seed
    assert outcome.identity.seed_slot == spec.seed_slot
    event = next(iter(__import__("pact_artifact.coordination.trace", fromlist=["read_trace"]).read_trace(outcome.trace_path)))
    assert event.seed_namespace == spec.seed_namespace
    assert event.seed_slot == spec.seed_slot
    assert event.runtime_protocol_version == spec.protocol_version
    assert event.construction_seed == manifest.seed
    assert event.activation_order_checksum == spec.order_checksum
    assert event.construction_activation_order_checksum != spec.order_checksum


def test_runtime_spec_serialization_and_order_checksum_are_canonical():
    manifest = make_manifest()
    spec = runtime_spec(manifest)
    assert spec.from_json(spec.to_json()) == spec
    assert activation_order_checksum(spec.activation_order) == activation_order_checksum(
        list(spec.activation_order)
    )


def test_runtime_spec_from_protocol_derives_runtime_controls_and_identity():
    protocol = load_runtime_protocol()
    task_ids = ("task-0", "task-1", "task-2")

    spec = RuntimeRunSpec.from_protocol(
        protocol,
        episode_id="runtime-episode",
        task_ids=task_ids,
        method_id="ilp",
        gamma=1.0,
        seed_slot=3,
        repetition_index=4,
    )

    assert spec.protocol_version == protocol.protocol_version
    assert spec.protocol_checksum == protocol.checksum
    assert spec.repetition_index == 4
    assert spec.seed_namespace == protocol.seed_namespace
    assert spec.effective_seed == protocol.runtime_seed_for(
        "runtime-episode", 3, "ilp", 4
    )
    assert spec.activation_order == protocol.activation_order(
        "runtime-episode", task_ids, 3
    )
    assert dict(spec.solver_config) == {
        "backend": "highs",
        "solver_time_limit_seconds": 1.0,
        "process_time_limit_seconds": 2.0,
        "threads": 1,
        "relative_gap": 0.0,
            "logical_solver_seed": protocol.seed_for(
                "runtime-episode", 3, "solver", repetition_index=4
            ),
    }


@pytest.mark.parametrize(
    ("field", "value", "message"),
    (
        ("seed_slot", 6, "seed_slot"),
        ("gamma", 2.0, "gamma"),
        ("repetition_index", 6, "repetition_index"),
    ),
)
def test_runtime_spec_from_protocol_rejects_unregistered_cells(
    field, value, message
):
    protocol = load_runtime_protocol()
    values = {
        "episode_id": "runtime-episode",
        "task_ids": ("task-0", "task-1", "task-2"),
        "method_id": "independent_choice",
        "gamma": 1.0,
        "seed_slot": 0,
        "repetition_index": 0,
    }
    values[field] = value
    with pytest.raises(ValueError, match=message):
        RuntimeRunSpec.from_protocol(protocol, **values)


def test_protocol_identity_is_recorded_alongside_manifest_provenance(tmp_path):
    manifest = make_manifest()
    protocol = load_runtime_protocol()
    spec = RuntimeRunSpec.from_protocol(
        protocol,
        episode_id=manifest.episode_id,
        task_ids=tuple(manifest.demands()),
        method_id="independent_choice",
        gamma=1.0,
        seed_slot=0,
        repetition_index=2,
    )
    episode = adapt(manifest, load_parameters(), runtime_spec=spec)

    outcome = AllocationRunner(
        episode, run_id="protocol-identity", runtime_spec=spec
    ).run(IndependentChoice(), tmp_path / "events.jsonl")
    event = next(
        iter(
            __import__(
                "pact_artifact.coordination.trace", fromlist=["read_trace"]
            ).read_trace(outcome.trace_path)
        )
    )

    assert event.runtime_protocol_version == protocol.protocol_version
    assert event.protocol_checksum == protocol.checksum
    assert event.repetition_index == 2
    assert event.seed == spec.effective_seed
    assert event.construction_seed == manifest.seed
    assert event.activation_order_checksum == spec.order_checksum
    assert event.construction_activation_order_checksum == activation_order_checksum(
        manifest.activation_order
    )


def test_runner_rejects_a_runtime_spec_different_from_adapted_episode(tmp_path):
    manifest = make_manifest()
    protocol = load_runtime_protocol()
    spec = RuntimeRunSpec.from_protocol(
        protocol,
        episode_id=manifest.episode_id,
        task_ids=tuple(manifest.demands()),
        method_id="independent_choice",
        gamma=1.0,
        seed_slot=0,
        repetition_index=0,
    )
    episode = adapt(manifest, load_parameters(), runtime_spec=spec)
    mismatched = replace(spec, repetition_index=1)

    with pytest.raises(ValueError, match="does not match adapted episode"):
        AllocationRunner(
            episode,
            run_id="mismatched-spec",
            runtime_spec=mismatched,
        )
    assert not (tmp_path / "events.jsonl").exists()


def test_runner_rejects_method_mismatch_before_invocation(tmp_path):
    manifest = make_manifest()
    protocol = load_runtime_protocol()
    spec = RuntimeRunSpec.from_protocol(
        protocol,
        episode_id=manifest.episode_id,
        task_ids=tuple(manifest.demands()),
        method_id="independent_choice",
        gamma=1.0,
        seed_slot=0,
        repetition_index=0,
    )
    episode = adapt(manifest, load_parameters(), runtime_spec=spec)

    class WrongMethod:
        name = "pact"

        def __init__(self):
            self.called = False

        def run(self, instance, budget):
            self.called = True
            raise AssertionError("method must not run after a preflight mismatch")

    method = WrongMethod()
    with pytest.raises(ValueError, match="does not match method"):
        AllocationRunner(
            episode,
            run_id="mismatched-method",
            runtime_spec=spec,
        ).run(method, tmp_path / "events.jsonl")
    assert method.called is False
    assert not (tmp_path / "events.jsonl").exists()


@pytest.mark.parametrize(
    "protocol_version",
    ("runtime-confirmatory-v1", "runtime-unknown-v99"),
)
def test_runner_rejects_manually_constructed_production_protocols(
    tmp_path, protocol_version
):
    manifest = make_manifest()
    spec = manually_constructed_production_spec(
        manifest,
        protocol_version=protocol_version,
        protocol_checksum="f" * 64,
    )
    episode = adapt(manifest, load_parameters(), runtime_spec=spec)

    with pytest.raises(ValueError, match="loaded RuntimeProtocol"):
        AllocationRunner(
            episode,
            run_id="manual-production",
            runtime_spec=spec,
        )
    assert not (tmp_path / "events.jsonl").exists()


@pytest.mark.parametrize("variant", ("unknown-version", "alternate-namespace"))
def test_runner_rejects_self_consistent_unapproved_protocol_object(tmp_path, variant):
    approved = load_runtime_protocol()
    if variant == "unknown-version":
        fabricated = replace(
            approved,
            protocol_version="runtime-unknown-v99",
            _file_checksum="a" * 64,
        )
    else:
        fabricated = replace(
            approved,
            seed_namespace="pact/runtime/fabricated-v1",
            _file_checksum="b" * 64,
        )
    manifest = make_manifest()
    spec = RuntimeRunSpec.from_protocol(
        fabricated,
        episode_id=manifest.episode_id,
        task_ids=tuple(manifest.demands()),
        method_id="independent_choice",
        gamma=1.0,
        seed_slot=0,
        repetition_index=0,
    )
    episode = adapt(manifest, load_parameters(), runtime_spec=spec)

    with pytest.raises(ValueError, match="approved checked-in protocol"):
        AllocationRunner(
            episode,
            run_id="unapproved-protocol",
            runtime_spec=spec,
        )
    assert not (tmp_path / "events.jsonl").exists()


def test_runner_accepts_the_checked_in_runtime_protocol_v3():
    protocol = load_runtime_protocol("artifact/configs/runtime_protocol_v3.yaml")
    manifest = make_manifest()
    spec = RuntimeRunSpec.from_protocol(
        protocol,
        episode_id=manifest.episode_id,
        task_ids=tuple(manifest.demands()),
        method_id="independent_choice",
        gamma=protocol.primary_gamma,
        seed_slot=protocol.seed_slots[0],
        repetition_index=0,
    )
    episode = adapt(manifest, load_parameters(), runtime_spec=spec)

    runner = AllocationRunner(
        episode,
        run_id="approved-runtime-v3",
        runtime_spec=spec,
    )

    assert runner.runtime_spec.protocol_version == "runtime-confirmatory-v3"


def test_runner_accepts_the_checked_in_runtime_protocol_v4():
    protocol = load_runtime_protocol("artifact/configs/runtime_protocol_v4.yaml")
    manifest = make_manifest()
    spec = RuntimeRunSpec.from_protocol(
        protocol,
        episode_id=manifest.episode_id,
        task_ids=tuple(manifest.demands()),
        method_id="ilp",
        gamma=protocol.primary_gamma,
        seed_slot=protocol.seed_slots[0],
        repetition_index=0,
    )
    episode = adapt(manifest, load_parameters(), runtime_spec=spec)

    runner = AllocationRunner(
        episode,
        run_id="approved-runtime-v4",
        runtime_spec=spec,
    )

    assert runner.runtime_spec.protocol_version == "runtime-confirmatory-v4"
    assert runner.runtime_spec.solver_config["solver_time_limit_seconds"] == 5.0
    assert runner.runtime_spec.solver_config["process_time_limit_seconds"] == 6.0


def test_runner_accepts_exploratory_selection_provenance():
    manifest = make_manifest()
    spec = runtime_spec(manifest)
    episode = adapt(manifest, load_parameters(), runtime_spec=spec)

    runner = AllocationRunner(
        episode,
        run_id="exploratory-selection",
        runtime_spec=spec,
        environment_identity={
            "selection_identity_sha256": "8" * 64,
            "selection_lock_checksum": "9" * 64,
        },
    )

    assert runner.environment_identity == {
        "selection_identity_sha256": "8" * 64,
        "selection_lock_checksum": "9" * 64,
    }


def test_adapter_requires_explicit_runtime_spec():
    with pytest.raises(TypeError, match="runtime_spec is required"):
        adapt(make_manifest(), load_parameters())


def test_runtime_spec_freezes_solver_config():
    solver_config = {"backend": "test"}
    spec = runtime_spec(make_manifest())
    frozen = RuntimeRunSpec(
        protocol_version=spec.protocol_version,
        seed_namespace=spec.seed_namespace,
        seed_slot=spec.seed_slot,
        effective_seed=spec.effective_seed,
        activation_order=spec.activation_order,
        method_id=spec.method_id,
        gamma=spec.gamma,
        solver_config=solver_config,
    )
    solver_config["timeout"] = 10
    assert dict(frozen.solver_config) == {"backend": "test"}
    with pytest.raises(TypeError):
        frozen.solver_config["timeout"] = 10


def test_runner_guard_rejects_confirmatory_identity_before_method(tmp_path):
    manifest = make_manifest()
    spec = runtime_spec(manifest)
    episode = adapt(manifest, load_parameters(), runtime_spec=spec)
    index = tmp_path / "index.json"
    index.write_text(
        '{"manifest_id":"runtime-episode","sha256":"'
        + manifest.checksum()
        + '"}\n',
        encoding="utf-8",
    )
    with pytest.raises(ConfirmatoryExecutionBlocked):
        AllocationRunner(
            episode,
            run_id="blocked",
            runtime_spec=spec,
            confirmatory_index=index,
        ).run(IndependentChoice(), tmp_path / "blocked.jsonl")
    assert not (tmp_path / "blocked.jsonl").exists()


def test_confirmatory_guard_blocks_matching_manifest_identity(tmp_path):
    index = tmp_path / "index.json"
    index.write_text(
        '{"manifest_id":"episode-primary","sha256":"' + "a" * 64 + '"}\n',
        encoding="utf-8",
    )
    with pytest.raises(ConfirmatoryExecutionBlocked, match="confirmatory"):
        assert_execution_allowed("episode-primary", "a" * 64, index)


def test_confirmatory_guard_allows_non_confirmatory_identity(tmp_path):
    index = tmp_path / "index.json"
    index.write_text(
        '{"manifest_id":"episode-primary","sha256":"' + "a" * 64 + '"}\n',
        encoding="utf-8",
    )
    assert_execution_allowed("synthetic", "b" * 64, index)


def test_confirmatory_validator_is_not_an_execution_entrypoint():
    from pact_artifact.data.benchmark.concurrent_swe.validate_confirmatory_manifests import (
        ConfirmatoryValidationConfig,
        validate_confirmatory_manifests,
    )

    config = ConfirmatoryValidationConfig(
        index_path=None,
        manifest_root=None,
        task_pool_path=None,
        h_nodes_path=None,
        h_edges_path=None,
        graph_edges_path=None,
        demands_path=None,
        candidates_path=None,
        parameters_path=None,
        temporal_report_path=None,
    )
    with pytest.raises(ValueError, match="index_path"):
        validate_confirmatory_manifests(config)


def test_provenance_report_preserves_historical_identity(tmp_path):
    from pact_artifact.data.benchmark.concurrent_swe.write_provenance_discrepancy import (
        write_provenance_discrepancy,
    )

    original = tmp_path / "historical.json"
    original.write_text(
        '{"git_identity":{"head":"old","merge_head":"merge","merge_in_progress":true}}',
        encoding="utf-8",
    )
    report = write_provenance_discrepancy(original, tmp_path / "audit.json", tmp_path)
    assert report["historical"]["git_identity"]["head"] == "old"
    assert report["historical_artifact_modified"] is False
    assert (tmp_path / "audit.json").exists()
