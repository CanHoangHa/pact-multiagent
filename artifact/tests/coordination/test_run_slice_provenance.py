from __future__ import annotations

import importlib.util
import json
from argparse import Namespace
from pathlib import Path
from types import SimpleNamespace

import pytest

from pact_artifact.coordination.execution_context import (
    _FrozenMapping,
    ExecutionPlanSnapshot,
    VerifiedExecutionContext,
)
from pact_artifact.coordination.protocol import (
    iter_protocol_cells,
    load_runtime_protocol,
)
from pact_artifact.coordination.provenance import CellKey
from pact_artifact.coordination.trace import JsonlTraceWriter, RunIdentity, read_trace
from pact_artifact.coordination.workload import (
    AbstractInteraction,
    CandidateGeneration,
    ReplicaTopology,
    TaskDemand,
    build_manifest,
)


REPO_ROOT = Path(__file__).resolve().parents[3]


def _load_run_slice():
    spec = importlib.util.spec_from_file_location(
        "run_slice_provenance_test", REPO_ROOT / "artifact" / "scripts" / "run_slice.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


run_slice = _load_run_slice()
CHECKSUM = "a" * 64


def test_protocol_cell_is_canonicalized_for_snapshot_membership():
    protocol = load_runtime_protocol(
        REPO_ROOT / "artifact" / "configs" / "runtime_protocol_v5.yaml"
    )
    cell = next(iter_protocol_cells(protocol, "m1"))
    key = run_slice._protocol_cell_key(cell)

    assert isinstance(key, CellKey)
    assert key == CellKey(
        cell.episode_id,
        cell.method_id,
        cell.gamma,
        cell.seed_slot,
        cell.repetition_index,
    )
    assert key in {key}


def _load_materializer_test_module():
    spec = importlib.util.spec_from_file_location(
        "materialize_cell_plan_lock_provenance_test",
        REPO_ROOT / "artifact" / "tests" / "coordination" / "test_materialize_cell_plan_lock.py",
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _args(tmp_path: Path, **overrides):
    values = {
        "cell_plan_lock": None,
        "cell_plan_family": None,
        "provenance_ledger": None,
        "run_id": "primary-run",
        "output": str(tmp_path / "primary.csv"),
        "journal": str(tmp_path / "primary.journal.jsonl"),
    }
    values.update(overrides)
    return Namespace(**values)


def _lock(tmp_path: Path, **overrides):
    payload = {
        "schema_version": "cell-plan-lock-1",
        "cell_plan_id": "primary-v5",
        "cell_plan_family": "primary_gamma",
        "cell_plan_checksum": CHECKSUM,
        "run_id": "primary-run",
        "output": str(tmp_path / "primary.csv"),
        "journal": str(tmp_path / "primary.journal.jsonl"),
        "gamma_values": [1.0],
        "method_ids": ["independent_choice"],
        "manifest_ids": ["m-1"],
        "execution_revision": "exec-v5",
        "trace_schema_version": "2.0.0",
    }
    payload.update(overrides)
    path = tmp_path / "cell-plan-lock.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


def test_lock_requires_a_single_gamma_for_primary(tmp_path):
    path = _lock(tmp_path, gamma_values=[0.25, 1.0])
    with pytest.raises(ValueError, match="exactly one gamma"):
        run_slice._load_cell_plan_lock(_args(tmp_path, cell_plan_lock=str(path)))


def test_lock_binds_run_output_journal_and_family(tmp_path):
    path = _lock(tmp_path)
    args = _args(tmp_path, cell_plan_lock=str(path), cell_plan_family="primary_gamma")
    lock = run_slice._load_cell_plan_lock(args)
    assert run_slice._lock_binding(args, lock)["cell_plan_family"] == "primary_gamma"

    with pytest.raises(ValueError, match="run-id"):
        run_slice._lock_binding(
            _args(tmp_path, cell_plan_lock=str(path), run_id="old-run"), lock
        )
    with pytest.raises(ValueError, match="family"):
        run_slice._lock_binding(
            _args(tmp_path, cell_plan_lock=str(path), cell_plan_family="preregistered_sensitivity"),
            lock,
        )


def test_ledger_blocks_superseded_run_even_before_resume(tmp_path):
    ledger = tmp_path / "provenance.json"
    ledger.write_text(
        json.dumps(
            {
                "runs": [
                    {
                        "run_id": "old-run",
                        "artifact_status": "superseded",
                        "analysis_eligibility": "audit_only",
                        "resume_eligible": False,
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="blocked by provenance ledger"):
        run_slice._reject_ledger_run(
            _args(tmp_path, run_id="old-run", provenance_ledger=str(ledger))
        )


def test_checked_in_pilot_v9_ledger_quarantines_historical_v4_runs(tmp_path):
    ledger = REPO_ROOT / "artifact" / "configs" / "supersession_ledger_v5.json"
    records = {
        record["run_id"]: record
        for record in run_slice._ledger_records(ledger)
    }
    for run_id in ("pilot-v9-khang-shard-01-fresh2", "pilot-v9-nam-shard-02"):
        historical = records[run_id]
        assert historical["protocol_version"] == "runtime-confirmatory-v4"
        assert historical["artifact_status"] == "superseded"
        assert historical["analysis_eligibility"] == "audit_only"
        assert historical["resume_eligible"] is False
        with pytest.raises(ValueError, match="blocked by provenance ledger"):
            run_slice._reject_ledger_run(
                _args(
                    tmp_path,
                    run_id=run_id,
                    provenance_ledger=str(ledger),
                )
            )

    # A run not present in the ledger, including an active-v5 run, is unaffected.
    run_slice._reject_ledger_run(
        _args(tmp_path, run_id="golden-vertical-active-v5", provenance_ledger=str(ledger))
    )


def test_checked_in_ledger_blocks_all_superseded_ablation_r1_shards_without_flag(
    tmp_path,
):
    ledger = REPO_ROOT / "artifact" / "configs" / "supersession_ledger_v5.json"
    records = {
        record["run_id"]: record
        for record in run_slice._ledger_records(ledger)
    }
    for shard in range(1, 5):
        run_id = f"confirmatory-v6-active-v5-ablation-r1-shard-{shard:02d}"
        record = records[run_id]
        assert record["artifact_status"] == "superseded"
        assert record["analysis_eligibility"] == "audit_only"
        assert record["resume_eligible"] is False
        with pytest.raises(ValueError, match="blocked by provenance ledger"):
            run_slice._reject_ledger_run(
                _args(tmp_path, run_id=run_id, provenance_ledger=None)
            )


def test_checked_in_ledger_blocks_broken_log_linear_r1_shards(tmp_path):
    ledger = REPO_ROOT / "artifact" / "configs" / "supersession_ledger_v5.json"
    records = {
        record["run_id"]: record
        for record in run_slice._ledger_records(ledger)
    }
    for shard in range(1, 5):
        run_id = (
            "confirmatory-v6-active-v5-log-linear-sensitivity-r1-"
            f"shard-{shard:02d}"
        )
        record = records[run_id]
        assert record["artifact_status"] == "superseded"
        assert record["analysis_eligibility"] == "audit_only"
        assert record["resume_eligible"] is False
        with pytest.raises(ValueError, match="blocked by provenance ledger"):
            run_slice._reject_ledger_run(
                _args(tmp_path, run_id=run_id, provenance_ledger=None)
            )


def test_duplicate_cell_fails_before_any_runner_call(monkeypatch, tmp_path):
    manifest = type("Manifest", (), {"episode_id": "m-1", "checksum": lambda self: CHECKSUM})()
    episode = object()
    spec = type("Spec", (), {"gamma": 1.0, "seed_slot": 0, "repetition_index": 0})()
    planned = [
        (manifest, episode, "independent_choice", tmp_path / "one.jsonl", spec),
        (manifest, episode, "independent_choice", tmp_path / "two.jsonl", spec),
    ]
    monkeypatch.setattr(run_slice, "iter_execution_plan", lambda args: iter(planned))
    args = _args(tmp_path)
    args.runs_root = str(tmp_path / "runs")
    with pytest.raises(ValueError, match="duplicate execution cell"):
        run_slice._preflight_streaming_plan(args)


def test_active_preflight_revalidates_full_plan_once_and_caches_snapshot(
    monkeypatch, tmp_path
):
    manifest_path = "pilot/manifests/m-1.json.gz"
    manifest_file_checksum = "d" * 64
    manifest = type(
        "Manifest",
        (),
        {
            "episode_id": "m-1",
            "evidence_class": "pilot",
            "checksum": lambda self: (_ for _ in ()).throw(
                AssertionError("preflight must not hash manifest content per cell")
            ),
        },
    )()
    spec = type(
        "Spec",
        (),
        {"gamma": 1.0, "seed_slot": 0, "repetition_index": 0},
    )()
    planned = [
        (manifest, object(), "independent_choice", tmp_path / "events.jsonl", spec)
    ]
    binding = object()
    context = SimpleNamespace(
        authorized_manifest_records=(
            {"manifest_id": "m-1", "path": manifest_path, "sha256": manifest_file_checksum},
        )
    )
    snapshot = object()
    calls = []
    monkeypatch.setattr(run_slice, "_active_release_binding", lambda args: binding)
    monkeypatch.setattr(
        run_slice,
        "_active_lock_projection",
        lambda value: {
            "cell_plan_family": "primary_gamma",
            "manifest_checksums": {manifest_path: manifest_file_checksum},
        },
    )
    monkeypatch.setattr(run_slice, "_lock_binding", lambda args, lock: lock)
    monkeypatch.setattr(run_slice, "_reject_ledger_run", lambda args: None)
    monkeypatch.setattr(run_slice, "iter_execution_plan", lambda args: iter(planned))
    monkeypatch.setattr(run_slice, "_validate_locked_cells", lambda *args: None)
    monkeypatch.setattr(
        run_slice,
        "create_verified_execution_context",
        lambda *args, **kwargs: context,
    )

    def revalidate(value):
        calls.append(value)
        return snapshot

    monkeypatch.setattr(run_slice, "revalidate_execution_plan", revalidate)
    args = _args(tmp_path, release="release.json")
    args.manifest = ["m-1.json"]
    args.parameters = "parameters.yaml"
    args.runs_root = str(tmp_path / "runs")

    run_slice._preflight_streaming_plan(args)

    assert calls == [context]
    assert args._verified_execution_snapshot is snapshot


def test_active_ilp_worker_uses_snapshot_without_revalidation(monkeypatch):
    class Snapshot:
        pass

    snapshot = Snapshot()
    captured = {}

    class Runner:
        def __init__(self, *args, **kwargs):
            captured.update(kwargs)

        def run(self, method, path):
            return None

    class Connection:
        def __init__(self):
            self.payloads = []

        def send(self, value):
            self.payloads.append(value)

        def close(self):
            pass

    monkeypatch.setattr(run_slice, "ExecutionPlanSnapshot", Snapshot)
    monkeypatch.setattr(
        run_slice,
        "revalidate_execution_plan",
        lambda value: (_ for _ in ()).throw(AssertionError("revalidated in worker")),
    )
    monkeypatch.setattr(run_slice, "verify_execution_cell", lambda *args, **kwargs: None)
    monkeypatch.setattr(run_slice, "validate_worker_lock_identity", lambda *args: None)
    monkeypatch.setattr(
        run_slice,
        "canonical_worker_runner_identity",
        lambda value: ("2.0.0", {}),
    )
    monkeypatch.setattr(run_slice, "AllocationRunner", Runner)
    monkeypatch.setattr(run_slice, "_method_for_cell", lambda *args, **kwargs: object())
    connection = Connection()

    run_slice._isolated_ilp_worker(
        type("Episode", (), {"manifest": type("Manifest", (), {"episode_id": "m1"})()})(),
        "events.jsonl",
        type("Spec", (), {"gamma": 1.0, "seed_slot": 0, "repetition_index": 0})(),
        "run-1",
        {},
        None,
        connection,
        execution_snapshot=snapshot,
    )

    assert connection.payloads == [{"ok": True}]
    assert captured["execution_snapshot"] is snapshot
    assert captured["execution_context"] is None


def test_no_fork_ilp_path_uses_canonical_snapshot_identity(monkeypatch, tmp_path):
    class Snapshot:
        pass

    snapshot = Snapshot()
    captured = {}

    class Runner:
        def __init__(self, *args, **kwargs):
            captured.update(kwargs)

        def run(self, method, path):
            return SimpleNamespace(trace_path=Path(path))

    episode = SimpleNamespace(
        manifest=SimpleNamespace(episode_id="m1"),
        parameters=SimpleNamespace(),
    )
    spec = SimpleNamespace(gamma=1.0, seed_slot=0, repetition_index=0)
    monkeypatch.setattr(run_slice, "ExecutionPlanSnapshot", Snapshot)
    monkeypatch.setattr(run_slice.multiprocessing, "get_all_start_methods", lambda: [])
    monkeypatch.setattr(
        run_slice,
        "canonical_worker_runner_identity",
        lambda value: ("2.0.0", {"cell_plan_id": "canonical"}),
    )
    monkeypatch.setattr(
        run_slice,
        "revalidate_execution_plan",
        lambda value: (_ for _ in ()).throw(AssertionError("revalidated in cell")),
    )
    monkeypatch.setattr(run_slice, "AllocationRunner", Runner)
    monkeypatch.setattr(run_slice, "_method_for_cell", lambda *args, **kwargs: object())
    monkeypatch.setattr(run_slice, "evaluate_trace", lambda path, episode: "row")

    assert (
        run_slice._run_missing_cell(
            episode,
            "ilp",
            tmp_path / "events.jsonl",
            spec,
            run_id="run-1",
            cell_plan_lock={"cell_plan_id": "forged"},
            execution_snapshot=snapshot,
        )
        == "row"
    )
    assert captured["execution_snapshot"] is snapshot
    assert captured["environment_identity"] == {"cell_plan_id": "canonical"}


def test_snapshot_iterator_rejects_mutated_manifest_before_adapt(monkeypatch, tmp_path):
    class Snapshot:
        binding = SimpleNamespace(release=object(), lock=object())

    snapshot = Snapshot()
    disk_manifest = SimpleNamespace(
        episode_id="m1",
        evidence_class="pilot",
        checksum=lambda: CHECKSUM,
        demands=lambda: {"task-1": object()},
        require_parameters_binding=lambda checksum: None,
    )
    adapted = []
    spec = SimpleNamespace(
        method_id="independent_choice",
        gamma=1.0,
        seed_slot=0,
        repetition_index=0,
    )
    cell = SimpleNamespace(
        episode_id="m1",
        method_id="independent_choice",
        gamma=1.0,
        seed_slot=0,
        repetition_index=0,
    )
    protocol = SimpleNamespace(
        protocol_version="runtime-confirmatory-v5",
        checksum="b" * 64,
        primary_gamma=1.0,
        validate_gamma=lambda gamma: None,
    )
    binding = SimpleNamespace(protocol=protocol)
    parameters = SimpleNamespace(
        gamma=1.0,
        file_checksum="c" * 64,
        checksum="e" * 64,
    )

    monkeypatch.setattr(run_slice, "_active_release_binding", lambda args: binding)
    monkeypatch.setattr(
        run_slice,
        "_active_lock_projection",
        lambda value: {
            "protocol_checksum": protocol.checksum,
            "method_registry_checksum": "d" * 64,
            "cell_plan_family": "primary_gamma",
            "gamma_values": [1.0],
            "parameters_checksum": parameters.checksum,
            "parameters_file_checksum": parameters.file_checksum,
        },
    )
    monkeypatch.setattr(run_slice, "method_registry_checksum", lambda value: "d" * 64)
    monkeypatch.setattr(
        run_slice,
        "_snapshot_lock_projection",
        lambda value: {
            "protocol_checksum": protocol.checksum,
            "method_registry_checksum": "d" * 64,
            "cell_plan_family": "primary_gamma",
            "gamma_values": [1.0],
            "parameters_checksum": parameters.checksum,
            "parameters_file_checksum": parameters.file_checksum,
        },
    )
    monkeypatch.setattr(run_slice, "load_parameters", lambda *args, **kwargs: parameters)
    monkeypatch.setattr(run_slice.EpisodeManifest, "from_path", lambda path: disk_manifest)
    monkeypatch.setattr(run_slice, "iter_protocol_cells", lambda *args: (cell,))
    monkeypatch.setattr(
        run_slice.RuntimeRunSpec,
        "from_protocol",
        lambda *args, **kwargs: spec,
    )
    monkeypatch.setattr(run_slice, "adapt", lambda *args, **kwargs: adapted.append(args[0]))
    monkeypatch.setattr(
        run_slice,
        "verify_execution_cell",
        lambda *args, **kwargs: (_ for _ in ()).throw(
            ValueError("execution manifest checksum changed after preflight")
        ),
    )

    args = _args(tmp_path)
    args._verified_execution_snapshot = snapshot
    args.manifest = [str(tmp_path / "m1.json")]
    args.parameters = str(tmp_path / "parameters.yaml")
    args.protocol = None
    args.release = "release.json"
    args.methods = "independent_choice"
    args.gamma = None
    args.compatibility = False
    args.pilot_blinded = True
    args.pilot_gate_report = None
    args.runs_root = str(tmp_path / "runs")
    args.provenance_ledger = None
    args.run_id = "run-1"
    (tmp_path / "m1.json").write_bytes(b"mutated-after-preflight")

    with pytest.raises(ValueError, match="checksum changed"):
        next(run_slice.iter_execution_plan(args))
    assert adapted == []


def test_snapshot_resume_rejects_mismatched_lock_before_trace_acceptance(
    monkeypatch, tmp_path
):
    _payload, snapshot, lock_identity = _valid_worker_case(tmp_path)
    forged = dict(lock_identity)
    forged["release_id"] = "release-b"
    forged["release_checksum"] = "0" * 64
    forged["lock_checksum"] = "1" * 64

    with pytest.raises(ValueError, match="worker lock identity"):
        run_slice._canonical_resume_lock(snapshot, forged)

    canonical = run_slice._canonical_resume_lock(snapshot, lock_identity)
    assert canonical["release_id"] == lock_identity["release_id"]
    assert canonical["release_checksum"] == lock_identity["release_checksum"]
    assert canonical["lock_checksum"] == lock_identity["lock_checksum"]


def test_snapshot_sensitivity_binding_is_json_safe_for_journal(tmp_path):
    _payload, snapshot, lock_identity = _valid_worker_case(tmp_path)
    materializer_tests = _load_materializer_test_module()
    sensitivity_kwargs = materializer_tests._fixture(tmp_path / "materialized")
    sensitivity_kwargs.update(
        {
            "cell_plan_family": "preregistered_sensitivity",
            "cell_plan_id": "sensitivity-nam-shard-02",
            "run_id": "run-sensitivity-nam-shard-02-rerun-01",
            "output_path": tmp_path / "materialized" / "sensitivity" / "run-sensitivity-nam-shard-02-rerun-01.jsonl",
            "journal_path": tmp_path / "materialized" / "sensitivity" / "run-sensitivity-nam-shard-02-rerun-01.journal.jsonl",
        }
    )
    materialized = materializer_tests.materializer.build_lock(**sensitivity_kwargs)
    actual_checksums = materialized["cell_plan"]["parameters_checksums"]
    assert set(actual_checksums) == {"0.25", "4"}
    snapshot.binding.lock.payload["parameters_checksums"] = _FrozenMapping(
        actual_checksums
    )
    projected = run_slice._snapshot_lock_projection(snapshot)
    projected.update(
        {
            "schema_version": "pact.cell-plan-lock/v2",
            "execution_revision": "execution-revision",
            "trace_schema_version": "2.0.0",
            "cell_plan_family": "preregistered_sensitivity",
        }
    )
    args = _args(tmp_path, run_id="run-1")
    binding = run_slice._lock_binding(args, projected)
    encoded = json.dumps(binding, sort_keys=True)
    assert "parameters_checksums" in encoded

    journal = tmp_path / "primary.journal.jsonl"
    run_slice._append_journal_record(
        journal,
        ("m1", "ilp", 0.25, 0, 0),
        {},
        run_binding=binding,
    )
    records = list(run_slice._locked_journal_records(journal, binding))
    assert records[0][0] == ("m1", "ilp", 0.25, 0, 0)
    assert records[0][1] == {}


def _trace_identity(
    lock_identity,
    *,
    release_id="release-1",
    release_checksum="d" * 64,
    lock_checksum="e" * 64,
    manifest_checksum="f" * 64,
    include_provenance=True,
):
    values = dict(
        run_id="run-1",
        episode_id="m1",
        method="ilp",
        seed=11,
        manifest_checksum=manifest_checksum,
        parameters_checksum="a" * 64,
        seed_namespace="runtime-confirmatory-v5",
        seed_slot=0,
        activation_order_checksum="1" * 64,
        runtime_protocol_version="runtime-confirmatory-v5",
        protocol_checksum="b" * 64,
        repetition_index=0,
        construction_seed=11,
        construction_activation_order_checksum="2" * 64,
        trace_schema_version="2.0.0",
        method_registry_checksum="3" * 64,
        cell_plan_id="plan-1",
        cell_plan_family="primary_gamma",
        cell_plan_checksum="c" * 64,
        bundle_checksum="1" * 64,
        manifest_list_checksum="2" * 64,
        bundle_generation_revision="bundle-revision",
        execution_revision="execution-revision",
        repo_tree_checksum="3" * 64,
        analysis_revision="analysis-revision",
        execution_image="synthetic-image",
        package_lock_checksum="4" * 64,
        package_set_checksum="5" * 64,
        python_implementation="cpython",
        python_version="3.14.0",
        solver_identity_checksum="6" * 64,
        inference_class="confirmatory",
    )
    if include_provenance:
        values.update(
            release_id=release_id,
            release_checksum=release_checksum,
            lock_checksum=lock_checksum,
            lock_version=2,
        )
    return RunIdentity(**values)


def test_active_v5_orphan_trace_proves_release_and_lock_identity(tmp_path):
    _payload, _snapshot, lock_identity = _valid_worker_case(tmp_path)
    trace = tmp_path / "events.jsonl"
    identity = _trace_identity(lock_identity)
    with JsonlTraceWriter(trace, identity=identity, clock=lambda: 1.0) as writer:
        writer.emit(
            "episode_started",
            metadata={
                "task_count": 0,
                "manifest_checksum": identity.manifest_checksum,
                "parameters_checksum": identity.parameters_checksum,
            },
        )
    first = next(iter(read_trace(trace)))
    expected = {
        "trace_schema_version": "2.0.0",
        "execution_revision": "execution-revision",
        "release_id": "release-1",
        "release_checksum": "d" * 64,
        "lock_checksum": "e" * 64,
        "lock_version": 2,
    }
    run_slice._validate_trace_lock_identity(first, expected)

    for field, value in (
        ("release_checksum", "0" * 64),
        ("lock_checksum", "1" * 64),
    ):
        forged = dict(expected)
        forged[field] = value
        with pytest.raises(ValueError, match="resume identity mismatch"):
            run_slice._validate_trace_lock_identity(first, forged)

    payload = json.loads(trace.read_text(encoding="utf-8").splitlines()[0])
    payload.pop("release_id")
    trace.write_text(json.dumps(payload) + "\n", encoding="utf-8")
    missing_event = next(iter(read_trace(trace)))
    with pytest.raises(ValueError, match="resume identity mismatch"):
        run_slice._validate_trace_lock_identity(missing_event, expected)


def test_snapshot_resume_accepts_matching_orphan_and_rejects_other_release(
    monkeypatch, tmp_path
):
    _payload, snapshot, lock_identity = _valid_worker_case(tmp_path)
    manifest = SimpleNamespace(
        episode_id="m1",
        checksum=lambda: "f" * 64,
        evidence_class="pilot",
    )
    episode = SimpleNamespace(
        manifest=manifest,
        parameters=SimpleNamespace(checksum="a" * 64),
        manifest_file_checksum=None,
    )
    spec = SimpleNamespace(
        effective_seed=11,
        seed_namespace="runtime-confirmatory-v5",
        seed_slot=0,
        order_checksum="1" * 64,
        protocol_version="runtime-confirmatory-v5",
        protocol_checksum="b" * 64,
        repetition_index=0,
        gamma=1.0,
    )
    monkeypatch.setattr(run_slice, "verify_execution_cell", lambda *args, **kwargs: manifest)
    monkeypatch.setattr(run_slice, "assert_runtime_python_identity", lambda value: None)
    monkeypatch.setattr(run_slice, "evaluate_trace", lambda path, value: "row")

    def write_orphan(path, **identity_overrides):
        identity = _trace_identity(lock_identity, **identity_overrides)
        with JsonlTraceWriter(path, identity=identity, clock=lambda: 1.0) as writer:
            writer.emit(
                "episode_started",
                metadata={
                    "task_count": 0,
                    "manifest_checksum": identity.manifest_checksum,
                    "parameters_checksum": identity.parameters_checksum,
                },
            )
            writer.emit(
                "episode_finished",
                metadata={"status": "completed", "committed_tasks": 0},
            )

    matching = tmp_path / "matching-events.jsonl"
    write_orphan(matching)
    assert run_slice.validate_existing_trace(
        matching,
        episode,
        "ilp",
        spec,
        run_id="run-1",
        cell_plan_lock=lock_identity,
        execution_snapshot=snapshot,
    ) == "row"

    for name, overrides in (
        ("release-events.jsonl", {"release_id": "release-b", "release_checksum": "0" * 64}),
        ("lock-events.jsonl", {"lock_checksum": "1" * 64}),
    ):
        forged = tmp_path / name
        write_orphan(forged, **overrides)
        with pytest.raises(ValueError, match="resume identity mismatch"):
            run_slice.validate_existing_trace(
                forged,
                episode,
                "ilp",
                spec,
                run_id="run-1",
                cell_plan_lock=lock_identity,
                execution_snapshot=snapshot,
            )

    missing = tmp_path / "missing-events.jsonl"
    write_orphan(missing, include_provenance=False)
    with pytest.raises(ValueError, match="resume identity mismatch"):
        run_slice.validate_existing_trace(
            missing,
            episode,
            "ilp",
            spec,
            run_id="run-1",
            cell_plan_lock=lock_identity,
            execution_snapshot=snapshot,
        )


def test_active_ilp_cell_path_revalidates_only_at_startup(monkeypatch, tmp_path):
    class Snapshot:
        pass

    snapshot = Snapshot()
    binding = object()
    manifest = SimpleNamespace(
        episode_id="m-1", evidence_class="pilot", checksum=lambda: CHECKSUM
    )
    spec = SimpleNamespace(
        method_id="ilp", gamma=1.0, seed_slot=0, repetition_index=0
    )
    episode = SimpleNamespace(manifest=manifest, parameters=SimpleNamespace())
    planned = [(manifest, episode, "ilp", tmp_path / "events.jsonl", spec)]
    revalidation_calls = []
    captured = {}

    class Runner:
        def __init__(self, *args, **kwargs):
            captured.update(kwargs)

        def run(self, method, path):
            return SimpleNamespace(trace_path=Path(path))

    monkeypatch.setattr(run_slice, "ExecutionPlanSnapshot", Snapshot)
    monkeypatch.setattr(run_slice, "_active_release_binding", lambda args: binding)
    monkeypatch.setattr(
        run_slice,
        "_active_lock_projection",
        lambda value: {"cell_plan_family": "primary_gamma"},
    )
    monkeypatch.setattr(run_slice, "_lock_binding", lambda args, lock: {})
    monkeypatch.setattr(run_slice, "_reject_ledger_run", lambda args: None)
    monkeypatch.setattr(run_slice, "_validate_locked_cells", lambda *args: None)
    monkeypatch.setattr(run_slice, "iter_execution_plan", lambda args: iter(planned))
    monkeypatch.setattr(
        run_slice,
        "create_verified_execution_context",
        lambda *args, **kwargs: object(),
    )
    monkeypatch.setattr(
        run_slice,
        "revalidate_execution_plan",
        lambda context: (revalidation_calls.append(context) or snapshot),
    )
    monkeypatch.setattr(run_slice.multiprocessing, "get_all_start_methods", lambda: [])
    monkeypatch.setattr(
        run_slice,
        "canonical_worker_runner_identity",
        lambda value: ("2.0.0", {"cell_plan_id": "canonical"}),
    )
    monkeypatch.setattr(run_slice, "AllocationRunner", Runner)
    monkeypatch.setattr(run_slice, "_method_for_cell", lambda *args, **kwargs: object())
    monkeypatch.setattr(run_slice, "evaluate_trace", lambda path, episode: "row")

    args = _args(tmp_path, release="release.json")
    args.manifest = ["m-1.json"]
    args.parameters = "parameters.yaml"
    args.runs_root = str(tmp_path / "runs")
    run_slice._preflight_streaming_plan(args)
    assert len(revalidation_calls) == 1

    assert (
        run_slice._run_missing_cell(
            episode,
            "ilp",
            tmp_path / "events.jsonl",
            spec,
            run_id="run-1",
            cell_plan_lock={"cell_plan_id": "forged"},
            execution_snapshot=snapshot,
        )
        == "row"
    )
    assert len(revalidation_calls) == 1
    assert captured["execution_snapshot"] is snapshot


def test_multiple_cells_through_resumable_revalidate_once(monkeypatch, tmp_path):
    class Snapshot:
        pass

    snapshot = Snapshot()
    binding = object()
    manifest = lambda episode_id: SimpleNamespace(
        episode_id=episode_id,
        evidence_class="pilot",
        checksum=lambda: CHECKSUM,
    )
    spec = lambda method: SimpleNamespace(
        method_id=method,
        gamma=1.0,
        seed_slot=0,
        repetition_index=0,
    )
    planned = [
        (
            manifest("m-1"),
            SimpleNamespace(manifest=manifest("m-1")),
            "independent_choice",
            tmp_path / "m-1.jsonl",
            spec("independent_choice"),
        ),
        (
            manifest("m-2"),
            SimpleNamespace(manifest=manifest("m-2")),
            "independent_choice",
            tmp_path / "m-2.jsonl",
            spec("independent_choice"),
        ),
    ]
    calls = []
    executed = []
    monkeypatch.setattr(run_slice, "ExecutionPlanSnapshot", Snapshot)
    monkeypatch.setattr(run_slice, "_active_release_binding", lambda args: binding)
    monkeypatch.setattr(
        run_slice,
        "_active_lock_projection",
        lambda value: {"cell_plan_family": "primary_gamma"},
    )
    monkeypatch.setattr(run_slice, "_lock_binding", lambda args, lock: {})
    monkeypatch.setattr(run_slice, "_reject_ledger_run", lambda args: None)
    monkeypatch.setattr(run_slice, "_validate_locked_cells", lambda *args: None)
    monkeypatch.setattr(run_slice, "iter_execution_plan", lambda args: iter(planned))
    monkeypatch.setattr(
        run_slice,
        "create_verified_execution_context",
        lambda *args, **kwargs: object(),
    )

    def revalidate(context):
        calls.append(context)
        return snapshot

    monkeypatch.setattr(run_slice, "revalidate_execution_plan", revalidate)
    monkeypatch.setattr(
        run_slice,
        "_run_missing_cell",
        lambda *args, **kwargs: (
            executed.append(args[1]) or SimpleNamespace(as_dict=lambda: {"method": args[1]})
        ),
    )
    monkeypatch.setattr(run_slice, "_append_journal_record", lambda *args, **kwargs: None)
    monkeypatch.setattr(run_slice, "append_episode_row", lambda *args, **kwargs: None)

    args = _args(tmp_path, release="release.json")
    args.manifest = ["m-1.json", "m-2.json"]
    args.parameters = "parameters.yaml"
    args.runs_root = str(tmp_path / "runs")
    args.resume = False

    run_slice._preflight_streaming_plan(args)
    assert run_slice._run_resumable(args) == 0
    assert len(calls) == 1
    assert executed == ["independent_choice", "independent_choice"]


def test_locked_resume_rejects_trace_without_new_identity():
    first = type("Event", (), {"schema_version": "1.1.0", "metadata": {}})()
    lock = {
        "trace_schema_version": "2.0.0",
        "execution_revision": "exec-v5",
    }
    with pytest.raises(ValueError, match="schema_version"):
        run_slice._validate_trace_lock_identity(first, lock)


def test_cli_exposes_lock_family_and_ledger(tmp_path):
    manifest = tmp_path / "manifest.json"
    manifest.write_text("{}", encoding="utf-8")
    args = run_slice.parse_args(
        [
            "--manifest",
            str(manifest),
            "--protocol",
            "runtime_protocol_v5.yaml",
            "--cell-plan-lock",
            "primary.lock.json",
            "--cell-plan-family",
            "primary_gamma",
            "--provenance-ledger",
            "supersession.json",
        ]
    )
    assert args.cell_plan_lock == "primary.lock.json"
    assert args.cell_plan_family == "primary_gamma"
    assert args.provenance_ledger == "supersession.json"


def test_nested_official_lock_schema_is_normalized(tmp_path):
    flat_path = _lock(tmp_path)
    flat = json.loads(flat_path.read_text(encoding="utf-8"))
    nested = {
        "schema": "pact.cell-plan-lock/v1",
        "lock_version": 1,
        "evidence_class": "pilot",
        "cell_plan": {
            key: flat[key]
            for key in (
                "cell_plan_id",
                "cell_plan_family",
                "cell_plan_checksum",
                "gamma_values",
                "method_ids",
                "manifest_ids",
            )
        },
        "execution": {
            key: flat[key]
            for key in (
                "run_id",
                "output",
                "journal",
                "execution_revision",
                "trace_schema_version",
            )
        },
    }
    path = tmp_path / "nested-lock.json"
    path.write_text(json.dumps(nested), encoding="utf-8")
    loaded = run_slice._load_cell_plan_lock(
        _args(tmp_path, cell_plan_lock=str(path))
    )
    assert loaded["schema_version"] == "pact.cell-plan-lock/v1"
    assert loaded["cell_plan_family"] == "primary_gamma"


def test_schema_2_runner_identity_requires_complete_environment():
    with pytest.raises(ValueError, match="environment identity"):
        run_slice._runner_identity(
            {
                "trace_schema_version": "2.0.0",
                "execution_revision": "exec",
            }
        )


def test_fresh_runner_boundary_receives_verified_execution_context(monkeypatch, tmp_path):
    captured = {}

    class Runner:
        def __init__(self, *args, **kwargs):
            captured["context"] = kwargs["execution_context"]

        def run(self, method, path):
            return type("Outcome", (), {"trace_path": path})()

    monkeypatch.setattr(run_slice, "AllocationRunner", Runner)
    monkeypatch.setattr(
        run_slice,
        "_method_for_cell",
        lambda *args, **kwargs: object(),
    )
    monkeypatch.setattr(
        run_slice,
        "evaluate_trace",
        lambda path, episode: "row",
    )
    episode = type("Episode", (), {})()
    episode.manifest = type("Manifest", (), {"episode_id": "m1"})()
    context = object()
    result = run_slice._run_missing_cell(
        episode,
        "independent_choice",
        tmp_path / "events.jsonl",
        type("Spec", (), {})(),
        run_id="run-1",
        execution_context=context,
    )
    assert result == "row"
    assert captured["context"] is context


def test_worker_rejects_forged_serialized_evidence_before_runner(monkeypatch):
    called = False

    class Runner:
        def __init__(self, *args, **kwargs):
            nonlocal called
            called = True

    class Connection:
        def __init__(self):
            self.payloads = []

        def send(self, payload):
            self.payloads.append(payload)

        def close(self):
            pass

    monkeypatch.setattr(run_slice, "AllocationRunner", Runner)
    connection = Connection()
    run_slice._isolated_ilp_worker(
        type("Episode", (), {"manifest": type("Manifest", (), {"episode_id": "m1"})()})(),
        "events.jsonl",
        type("Spec", (), {"gamma": 1.0, "seed_slot": 0, "repetition_index": 0})(),
        "run-1",
        None,
        {"schema": "pact.execution-evidence/v1"},
        connection,
    )
    assert called is False
    assert connection.payloads == [{"ok": False, "error": "ValueError"}]


def _valid_worker_case(tmp_path):
    cell = {
        "manifest_id": "m1",
        "method_id": "ilp",
        "gamma": 1.0,
        "seed_slot": 0,
        "repetition_index": 0,
    }
    manifest_checksum = "f" * 64
    plan_provenance = {
        "bundle_checksum": "1" * 64,
        "manifest_list_checksum": "2" * 64,
        "bundle_generation_revision": "bundle-revision",
        "execution_revision": "execution-revision",
        "repo_tree_sha256": "3" * 64,
        "analysis_revision": "analysis-revision",
        "trace_schema_version": "2.0.0",
        "package_lock_checksum": "4" * 64,
        "package_set_checksum": "5" * 64,
        "python_implementation": "cpython",
        "python_version": "3.14.0",
        "solver_identity_checksum": "6" * 64,
    }
    lock_plan = {
        "cell_plan_id": "plan-1",
        "cell_plan_family": "primary_gamma",
        "cell_plan_checksum": "c" * 64,
        "provenance": plan_provenance,
    }
    release_payload = {
        "release_id": "release-1",
        "release_namespace": "namespace-1",
        "release_checksum": "d" * 64,
        "manifest_index": {
            "path": "manifest_index.jsonl",
            "sha256": "a" * 64,
        },
    }
    lock_payload = {
        "schema": "pact.cell-plan-lock/v2",
        "lock_version": 2,
        "lock_checksum": "e" * 64,
        "partition": "pilot",
        "evidence_class": "pilot",
        "cell_plan": lock_plan,
        "runtime_image": {
            "status": "recorded_build_identity",
            "identity": "synthetic-image",
        },
    }
    binding = SimpleNamespace(
        release=SimpleNamespace(payload=release_payload),
        lock=SimpleNamespace(payload=lock_payload),
        protocol=SimpleNamespace(
            protocol_version="runtime-confirmatory-v5", checksum="b" * 64
        ),
    )
    snapshot = SimpleNamespace(binding=binding)
    lock_identity = run_slice.canonical_worker_lock_identity(snapshot)
    payload = {
        "schema": "pact.execution-evidence/v1",
        "sources": {
            "release_path": str(tmp_path / "release.json"),
            "repo_root": str(tmp_path),
            "manifest_paths": [str(tmp_path / "m1.json")],
            "parameters_path": None,
        },
        "release": {
            "id": "release-1",
            "namespace": "namespace-1",
            "sha256": "d" * 64,
        },
        "lock": {"sha256": "e" * 64},
        "protocol": {
            "version": "runtime-confirmatory-v5",
            "sha256": "b" * 64,
        },
        "partition": "pilot",
        "evidence_class": "pilot",
        "cell_plan": {
            "id": "plan-1",
            "sha256": "c" * 64,
            "cells": [cell],
        },
        "manifests": [
            {"manifest_id": "m1", "path": "m1.json", "sha256": manifest_checksum}
        ],
        "result_schema_version": "pact.result/v5",
    }
    payload["plan_checksum"] = run_slice.canonical_json_sha256(payload)
    return payload, snapshot, lock_identity


def test_valid_worker_payload_reaches_runner_after_canonical_revalidation(
    monkeypatch, tmp_path
):
    payload, snapshot, lock_identity = _valid_worker_case(tmp_path)
    captured = []

    class Runner:
        def __init__(self, *args, **kwargs):
            captured.append(kwargs["execution_context"])

        def run(self, method, path):
            pass

    class Connection:
        def __init__(self):
            self.payloads = []

        def send(self, value):
            self.payloads.append(value)

        def close(self):
            pass

    monkeypatch.setattr(run_slice, "verify_execution_boundary", lambda *a, **k: snapshot)
    monkeypatch.setattr(run_slice, "AllocationRunner", Runner)
    monkeypatch.setattr(run_slice, "_method_for_cell", lambda *a, **k: object())
    connection = Connection()
    run_slice._isolated_ilp_worker(
        SimpleNamespace(manifest=SimpleNamespace(episode_id="m1")),
        "events.jsonl",
        SimpleNamespace(gamma=1.0, seed_slot=0, repetition_index=0),
        "run-1",
        lock_identity,
        payload,
        connection,
    )

    assert connection.payloads == [{"ok": True}]
    assert len(captured) == 1
    assert isinstance(captured[0], run_slice.VerifiedExecutionContext)


def test_active_v2_worker_without_evidence_fails_before_runner(monkeypatch, tmp_path):
    _payload, _snapshot, lock_identity = _valid_worker_case(tmp_path)
    called = []

    class Runner:
        def __init__(self, *args, **kwargs):
            called.append(True)

    class Connection:
        def __init__(self):
            self.payloads = []

        def send(self, value):
            self.payloads.append(value)

        def close(self):
            pass

    monkeypatch.setattr(run_slice, "AllocationRunner", Runner)
    connection = Connection()
    run_slice._isolated_ilp_worker(
        SimpleNamespace(manifest=SimpleNamespace(episode_id="m1")),
        "events.jsonl",
        SimpleNamespace(gamma=1.0, seed_slot=0, repetition_index=0),
        "run-1",
        lock_identity,
        None,
        connection,
    )

    assert called == []
    assert connection.payloads == [{"ok": False, "error": "ValueError"}]


def test_worker_rejects_protocol_cell_mismatch_before_runner(monkeypatch, tmp_path):
    payload, snapshot, lock_identity = _valid_worker_case(tmp_path)
    forged_payload = dict(payload)
    forged_payload["cell_plan"] = dict(payload["cell_plan"])
    forged_payload["cell_plan"]["cells"] = [
        dict(payload["cell_plan"]["cells"][0], method_id="independent_choice")
    ]
    forged_payload["plan_checksum"] = run_slice.canonical_json_sha256(
        {key: value for key, value in forged_payload.items() if key != "plan_checksum"}
    )
    called = []

    class Runner:
        def __init__(self, *args, **kwargs):
            called.append(True)

    class Connection:
        def __init__(self):
            self.payloads = []

        def send(self, value):
            self.payloads.append(value)

        def close(self):
            pass

    def reject_forged_cell(evidence, **_kwargs):
        if evidence.authorized_cells[0].method_id != "ilp":
            raise ValueError("protocol cell identity mismatch")
        return snapshot

    monkeypatch.setattr(run_slice, "verify_execution_boundary", reject_forged_cell)
    monkeypatch.setattr(run_slice, "AllocationRunner", Runner)
    connection = Connection()
    run_slice._isolated_ilp_worker(
        SimpleNamespace(manifest=SimpleNamespace(episode_id="m1")),
        "events.jsonl",
        SimpleNamespace(gamma=1.0, seed_slot=0, repetition_index=0),
        "run-1",
        lock_identity,
        forged_payload,
        connection,
    )

    assert called == []
    assert connection.payloads == [{"ok": False, "error": "ValueError"}]


@pytest.mark.parametrize(
    "field,value",
    [
        ("lock_checksum", "0" * 64),
        ("lock_version", 1),
        ("release_id", "other-release"),
        ("release_namespace", "other-namespace"),
        ("protocol_checksum", "0" * 64),
        ("manifest_index_sha256", "0" * 64),
        ("partition", "confirmatory"),
        ("evidence_class", "confirmatory"),
        ("cell_plan_checksum", "0" * 64),
        ("cell_plan_id", "other-plan"),
    ],
)
def test_worker_rejects_lock_identity_mismatch_before_runner(
    monkeypatch, tmp_path, field, value
):
    payload, snapshot, lock_identity = _valid_worker_case(tmp_path)
    forged_lock = dict(lock_identity)
    forged_lock[field] = value
    called = []

    class Runner:
        def __init__(self, *args, **kwargs):
            called.append(True)

    class Connection:
        def __init__(self):
            self.payloads = []

        def send(self, value):
            self.payloads.append(value)

        def close(self):
            pass

    monkeypatch.setattr(run_slice, "verify_execution_boundary", lambda *a, **k: snapshot)
    monkeypatch.setattr(run_slice, "AllocationRunner", Runner)
    connection = Connection()
    run_slice._isolated_ilp_worker(
        SimpleNamespace(manifest=SimpleNamespace(episode_id="m1")),
        "events.jsonl",
        SimpleNamespace(gamma=1.0, seed_slot=0, repetition_index=0),
        "run-1",
        forged_lock,
        payload,
        connection,
    )

    assert called == []
    assert connection.payloads == [{"ok": False, "error": "ValueError"}]


def test_active_v5_resume_accepts_missing_journal(tmp_path):
    args = _args(tmp_path)
    args.resume = True
    args.release = str(tmp_path / "release.json")
    run_slice._validate_active_v5_resume_journal(args, object())


def test_active_v5_resume_accepts_empty_journal(tmp_path):
    args = _args(tmp_path)
    args.resume = True
    journal = Path(args.journal)
    journal.write_text("", encoding="utf-8")
    run_slice._validate_active_v5_resume_journal(
        args,
        object(),
        expected_binding={},
    )


def _real_resume_snapshot(tmp_path):
    manifest = build_manifest(
        episode_id="m1",
        repository="example/resume",
        revision="0" * 40,
        demands=(
            TaskDemand(
                task_id="task-1",
                granularity="file",
                repo_resources=("pkg/task.py",),
                required_tests=(),
            ),
        ),
        generation=CandidateGeneration(
            "uniform_workspace_worker_product",
            1,
            ReplicaTopology(workspace_replicas=1, validation_workers=1),
        ),
        interaction=AbstractInteraction(),
        interaction_provenance="synthetic",
        seed=11,
        notes={"evidence_class": "pilot"},
    )
    _payload, source_snapshot, _lock_identity = _valid_worker_case(tmp_path)
    source_binding = source_snapshot.binding
    key = CellKey("m1", "ilp", 1.0, 0, 0)
    manifest_path = tmp_path / "m1.json"
    manifest.to_path(manifest_path)
    context = VerifiedExecutionContext(
        release_checksum="d" * 64,
        lock_checksum="e" * 64,
        protocol_version="runtime-confirmatory-v5",
        protocol_checksum="b" * 64,
        release_id="release-1",
        release_namespace="namespace-1",
        partition="pilot",
        evidence_class="pilot",
            inference_class="confirmatory",
        cell_plan_id="plan-1",
        cell_plan_checksum="c" * 64,
        authorized_manifest_ids=("m1",),
        authorized_cells=(key,),
        result_schema_version="pact.result/v5",
        release_path=tmp_path / "release.json",
        repo_root=tmp_path,
        manifest_paths=(manifest_path,),
        authorized_manifest_records=(
            {
                "manifest_id": "m1",
                "path": "m1.json",
                "sha256": "f" * 64,
            },
        ),
    )
    snapshot = ExecutionPlanSnapshot(
        binding=source_binding,
        context=context,
        manifests=(manifest,),
        cells=(key,),
    )
    return manifest, snapshot, run_slice.canonical_worker_lock_identity(snapshot)


def _resumable_orphan_case(monkeypatch, tmp_path):
    manifest, snapshot, lock_identity = _real_resume_snapshot(tmp_path)
    episode = SimpleNamespace(
        manifest=manifest,
        parameters=SimpleNamespace(checksum="a" * 64),
        manifest_file_checksum=None,
    )
    spec = SimpleNamespace(
        effective_seed=11,
        seed_namespace="runtime-confirmatory-v5",
        seed_slot=0,
        order_checksum="1" * 64,
        protocol_version="runtime-confirmatory-v5",
        protocol_checksum="b" * 64,
        repetition_index=0,
        gamma=1.0,
        method_id="ilp",
    )
    trace = tmp_path / "cell-1" / "events.jsonl"
    planned = [(manifest, episode, "ilp", trace, spec)]
    executed = []
    validated = []
    original_validate = run_slice.validate_existing_trace

    monkeypatch.setattr(run_slice, "_active_release_binding", lambda args: object())
    monkeypatch.setattr(
        run_slice,
        "_active_lock_projection",
        lambda binding: run_slice._snapshot_lock_projection(snapshot),
    )
    monkeypatch.setattr(run_slice, "iter_execution_plan", lambda args: iter(planned))
    monkeypatch.setattr(run_slice, "assert_runtime_python_identity", lambda value: None)
    monkeypatch.setattr(
        run_slice,
        "evaluate_trace",
        lambda path, value: SimpleNamespace(as_dict=lambda: {"method": "ilp"}),
    )
    monkeypatch.setattr(run_slice, "append_episode_row", lambda *args, **kwargs: None)
    monkeypatch.setattr(
        run_slice,
        "_run_missing_cell",
        lambda *args, **kwargs: (
            executed.append(args[1])
            or SimpleNamespace(as_dict=lambda: {"method": args[1]})
        ),
    )

    def validate(*args, **kwargs):
        validated.append(Path(args[0]))
        return original_validate(*args, **kwargs)

    monkeypatch.setattr(run_slice, "validate_existing_trace", validate)

    args = _args(
        tmp_path,
        run_id="run-1",
        release=str(tmp_path / "release.json"),
    )
    args.resume = True
    args.runs_root = str(tmp_path / "runs")
    args.resource_contract = None
    args._verified_execution_context = None
    args._verified_execution_snapshot = snapshot
    return args, trace, lock_identity, manifest.checksum(), executed, validated


def _write_completed_orphan(
    trace, lock_identity, manifest_checksum, **identity_overrides
):
    identity = _trace_identity(
        lock_identity,
        manifest_checksum=manifest_checksum,
        **identity_overrides,
    )
    with JsonlTraceWriter(trace, identity=identity, clock=lambda: 1.0) as writer:
        writer.emit(
            "episode_started",
            metadata={
                "task_count": 0,
                "manifest_checksum": identity.manifest_checksum,
                "parameters_checksum": identity.parameters_checksum,
            },
        )
        writer.emit(
            "episode_finished",
            metadata={"status": "completed", "committed_tasks": 0},
        )


@pytest.mark.parametrize("journal_state", ["missing", "empty"])
def test_run_resumable_adopts_first_cell_orphan_without_journal_record(
    monkeypatch, tmp_path, journal_state
):
    (
        args,
        trace,
        lock_identity,
        manifest_checksum,
        executed,
        validated,
    ) = _resumable_orphan_case(monkeypatch, tmp_path)
    _write_completed_orphan(trace, lock_identity, manifest_checksum)
    if journal_state == "empty":
        Path(args.journal).write_text("", encoding="utf-8")

    assert not Path(args.journal).exists() or Path(args.journal).stat().st_size == 0
    assert run_slice._run_resumable(args) == 0
    assert validated == [trace]
    assert executed == []

    canonical_lock = run_slice._snapshot_lock_projection(
        args._verified_execution_snapshot
    )
    expected_binding = run_slice._lock_binding(args, canonical_lock)
    records = list(
        run_slice._locked_journal_records(Path(args.journal), expected_binding)
    )
    assert records == [(("m1", "ilp", 1.0, 0, 0), {"method": "ilp"})]


def test_run_resumable_rejects_cross_release_first_cell_orphan(
    monkeypatch, tmp_path
):
    (
        args,
        trace,
        lock_identity,
        manifest_checksum,
        executed,
        validated,
    ) = _resumable_orphan_case(monkeypatch, tmp_path)
    _write_completed_orphan(
        trace,
        lock_identity,
        manifest_checksum,
        release_id="release-b",
        release_checksum="0" * 64,
    )

    assert run_slice._run_resumable(args) == 2
    assert validated == [trace]
    assert executed == []
    assert not Path(args.journal).exists()


def test_run_resumable_starts_fresh_from_empty_resume_root(
    monkeypatch, tmp_path
):
    (
        args,
        trace,
        _lock_identity,
        _manifest_checksum,
        executed,
        validated,
    ) = _resumable_orphan_case(monkeypatch, tmp_path)

    assert not trace.exists()
    assert run_slice._run_resumable(args) == 0
    assert validated == []
    assert executed == ["ilp"]
    assert Path(args.journal).exists()


def test_run_resumable_rejects_output_with_empty_journal(monkeypatch, tmp_path):
    (
        args,
        _trace,
        _lock_identity,
        _manifest_checksum,
        executed,
        validated,
    ) = _resumable_orphan_case(monkeypatch, tmp_path)
    Path(args.journal).write_text("", encoding="utf-8")
    Path(args.output).write_text("existing output\n", encoding="utf-8")

    assert run_slice._run_resumable(args) == 2
    assert validated == []
    assert executed == []


def test_completed_fresh_resume_is_not_executed_twice(monkeypatch, tmp_path):
    (
        args,
        trace,
        lock_identity,
        manifest_checksum,
        executed,
        validated,
    ) = _resumable_orphan_case(monkeypatch, tmp_path)

    def execute(*call_args, **_kwargs):
        executed.append(call_args[1])
        _write_completed_orphan(trace, lock_identity, manifest_checksum)
        return SimpleNamespace(as_dict=lambda: {"method": call_args[1]})

    monkeypatch.setattr(run_slice, "_run_missing_cell", execute)
    monkeypatch.setattr(
        run_slice,
        "rows_to_csv",
        lambda rows, path: Path(path).write_text(
            json.dumps(list(rows)), encoding="utf-8"
        ),
    )

    assert run_slice._run_resumable(args) == 0
    assert run_slice._run_resumable(args) == 0
    assert executed == ["ilp"]
    assert validated == [trace]

    canonical_lock = run_slice._snapshot_lock_projection(
        args._verified_execution_snapshot
    )
    expected_binding = run_slice._lock_binding(args, canonical_lock)
    records = list(
        run_slice._locked_journal_records(Path(args.journal), expected_binding)
    )
    assert len(records) == 1


def test_interrupted_resume_continues_at_first_missing_cell(monkeypatch, tmp_path):
    class Snapshot:
        pass

    snapshot = Snapshot()
    binding = object()
    manifest = SimpleNamespace(
        episode_id="m1",
        evidence_class="pilot",
        checksum=lambda: CHECKSUM,
    )
    spec = lambda method: SimpleNamespace(
        method_id=method,
        gamma=1.0,
        seed_slot=0,
        repetition_index=0,
    )
    first_trace = tmp_path / "first.jsonl"
    second_trace = tmp_path / "second.jsonl"
    planned = [
        (
            manifest,
            SimpleNamespace(manifest=manifest),
            "independent_choice",
            first_trace,
            spec("independent_choice"),
        ),
        (
            manifest,
            SimpleNamespace(manifest=manifest),
            "pact",
            second_trace,
            spec("pact"),
        ),
    ]
    executed = []
    validated = []
    monkeypatch.setattr(run_slice, "ExecutionPlanSnapshot", Snapshot)
    monkeypatch.setattr(run_slice, "_active_release_binding", lambda args: binding)
    monkeypatch.setattr(run_slice, "_active_lock_projection", lambda value: {})
    monkeypatch.setattr(run_slice, "_lock_binding", lambda args, lock: {})
    monkeypatch.setattr(run_slice, "_reject_ledger_run", lambda args: None)
    monkeypatch.setattr(run_slice, "iter_execution_plan", lambda args: iter(planned))
    monkeypatch.setattr(
        run_slice,
        "validate_existing_trace",
        lambda path, *args, **kwargs: (
            validated.append(Path(path))
            or SimpleNamespace(as_dict=lambda: {"method": "independent_choice"})
        ),
    )
    monkeypatch.setattr(
        run_slice,
        "_run_missing_cell",
        lambda *args, **kwargs: (
            executed.append(args[1])
            or SimpleNamespace(as_dict=lambda: {"method": args[1]})
        ),
    )
    monkeypatch.setattr(run_slice, "append_episode_row", lambda *args, **kwargs: None)
    monkeypatch.setattr(
        run_slice,
        "rows_to_csv",
        lambda rows, path: Path(path).write_text(
            json.dumps(list(rows)), encoding="utf-8"
        ),
    )

    args = _args(tmp_path, release="release.json")
    args.resume = True
    args.runs_root = str(tmp_path / "runs")
    args.resource_contract = None
    args._verified_execution_context = None
    args._verified_execution_snapshot = snapshot
    run_slice._append_journal_record(
        Path(args.journal),
        ("m1", "independent_choice", 1.0, 0, 0),
        {"method": "independent_choice"},
        run_binding={},
    )

    assert run_slice._run_resumable(args) == 0
    assert validated == [first_trace]
    assert executed == ["pact"]


def test_active_v5_resume_with_existing_journal_remains_strict(tmp_path):
    args = _args(tmp_path)
    args.resume = True
    expected = {"release_id": "release-a", "lock_checksum": "a" * 64}
    run_slice._append_journal_record(
        Path(args.journal),
        ("m1", "ilp", 1.0, 0, 0),
        {},
        run_binding={"release_id": "release-b", "lock_checksum": "b" * 64},
    )

    with pytest.raises(ValueError, match="binding mismatch"):
        run_slice._validate_active_v5_resume_journal(
            args,
            object(),
            expected_binding=expected,
        )


def test_resume_journal_binds_release_and_lock_identity(tmp_path):
    expected = {
        "release_id": "release-a",
        "release_namespace": "namespace-a",
        "release_checksum": "a" * 64,
        "lock_checksum": "b" * 64,
    }
    journal = tmp_path / "resume.journal.jsonl"
    journal.write_text(
        json.dumps(
            {
                "cell_key": ["m1", "independent_choice", 1.0, 0, 0],
                "row": {},
                "run_binding": expected,
            }
        )
        + "\n",
        encoding="utf-8",
    )
    assert list(run_slice._locked_journal_records(journal, expected))
    for field in expected:
        mismatch = dict(expected)
        mismatch[field] = "different"
        with pytest.raises(ValueError, match="binding mismatch"):
            list(run_slice._locked_journal_records(journal, mismatch))
