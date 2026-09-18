from __future__ import annotations

import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from pact_artifact.coordination import AllocationRunner, IndependentChoice, adapt, load_parameters
from pact_artifact.coordination.protocol import load_runtime_protocol
from pact_artifact.coordination.runtime import RuntimeRunSpec
from pact_artifact.coordination.workload import (
    AbstractInteraction,
    CandidateGeneration,
    ReplicaTopology,
    TaskDemand,
    build_manifest,
)


SCRIPT_PATH = Path(__file__).resolve().parents[1] / "scripts" / "run_slice.py"
spec = importlib.util.spec_from_file_location("run_slice_under_test", SCRIPT_PATH)
assert spec is not None and spec.loader is not None
run_slice = importlib.util.module_from_spec(spec)
spec.loader.exec_module(run_slice)


class _Manifest:
    def __init__(self, episode_id: str, evidence_class: str = "candidate"):
        self.episode_id = episode_id
        self.evidence_class = evidence_class
        self.notes = {"evidence_class": evidence_class}
        self.activation_order = ("task-a",)

    @classmethod
    def from_path(cls, path):
        return cls(Path(path).stem)

    def validate(self):
        return None

    def demands(self):
        return {"task-a": object()}

    def checksum(self):
        return "a" * 64


class _Protocol:
    primary_gamma = 1.0
    gamma_sweep = (1.0,)
    seed_slots = (0,)
    repetitions = 1
    protocol_version = "runtime-confirmatory-v1"
    checksum = "b" * 64


def _args(tmp_path, *extra):
    return [
        "--manifest", str(tmp_path / "episode.json"),
        "--protocol", "protocol.yaml",
        "--methods", "independent_choice",
        "--runs-root", str(tmp_path / "runs"),
        "--output", str(tmp_path / "rows.csv"),
        *extra,
    ]


def test_run_slice_requires_protocol_argument():
    with pytest.raises(SystemExit) as error:
        run_slice.parse_args(["--manifest", "episode.json"])
    assert error.value.code == 2


def test_production_plan_constructs_runtime_spec_from_protocol(monkeypatch, tmp_path):
    calls = []
    manifest = _Manifest("episode")
    episode = SimpleNamespace(manifest=manifest)

    monkeypatch.setattr(run_slice.EpisodeManifest, "from_path", lambda path: manifest)
    monkeypatch.setattr(run_slice, "load_runtime_protocol", lambda path: _Protocol())
    monkeypatch.setattr(run_slice, "load_parameters", lambda path, gamma: SimpleNamespace(file_checksum="c" * 64))
    monkeypatch.setattr(
        run_slice.RuntimeRunSpec,
        "from_protocol",
        lambda protocol, **kwargs: calls.append(kwargs) or SimpleNamespace(
            method_id=kwargs["method_id"],
            protocol_checksum=protocol.checksum,
        ),
    )
    monkeypatch.setattr(run_slice, "adapt", lambda manifest, parameters, runtime_spec: episode)

    args = run_slice.parse_args(_args(tmp_path))
    plan = run_slice.build_execution_plan(args)

    assert len(plan) == 1
    assert calls == [{
        "episode_id": "episode",
        "task_ids": ("task-a",),
        "method_id": "independent_choice",
        "gamma": 1.0,
        "seed_slot": 0,
        "repetition_index": 0,
    }]


def test_preflight_collision_invokes_no_runner(monkeypatch, tmp_path):
    manifest = _Manifest("episode")
    episode = SimpleNamespace(manifest=manifest)
    monkeypatch.setattr(run_slice.EpisodeManifest, "from_path", lambda path: manifest)
    monkeypatch.setattr(run_slice, "load_runtime_protocol", lambda path: _Protocol())
    monkeypatch.setattr(run_slice, "load_parameters", lambda path, gamma: SimpleNamespace(file_checksum="c" * 64))
    monkeypatch.setattr(
        run_slice.RuntimeRunSpec,
        "from_protocol",
        lambda protocol, **kwargs: SimpleNamespace(
            method_id=kwargs["method_id"],
            gamma=kwargs["gamma"],
            seed_slot=kwargs["seed_slot"],
            repetition_index=kwargs["repetition_index"],
        ),
    )
    monkeypatch.setattr(run_slice, "adapt", lambda manifest, parameters, runtime_spec: episode)
    runner_called = []
    monkeypatch.setattr(run_slice, "AllocationRunner", lambda *a, **k: runner_called.append(True))

    occupied = tmp_path / "runs" / "slice-001" / "episode" / "independent_choice" / "events.jsonl"
    occupied.parent.mkdir(parents=True)
    occupied.write_text("existing\n", encoding="utf-8")

    result = run_slice.main(_args(tmp_path))

    assert result == 3
    assert runner_called == []


def test_legacy_compatibility_is_only_for_smoke(monkeypatch, tmp_path):
    manifest = _Manifest("episode", evidence_class="candidate")
    monkeypatch.setattr(run_slice.EpisodeManifest, "from_path", lambda path: manifest)
    monkeypatch.setattr(run_slice, "load_runtime_protocol", lambda path: _Protocol())
    monkeypatch.setattr(run_slice, "load_parameters", lambda path, gamma: SimpleNamespace(file_checksum="c" * 64))

    with pytest.raises(ValueError, match="historical smoke"):
        run_slice.build_execution_plan(
            run_slice.parse_args(_args(tmp_path, "--compatibility", "legacy-manifest"))
        )


def test_production_plan_rejects_pilot_without_explicit_opt_in(monkeypatch, tmp_path):
    manifest = _Manifest("episode", evidence_class="pilot")
    monkeypatch.setattr(run_slice.EpisodeManifest, "from_path", lambda path: manifest)
    monkeypatch.setattr(run_slice, "load_runtime_protocol", lambda path: _Protocol())
    monkeypatch.setattr(
        run_slice, "load_parameters", lambda path, gamma: SimpleNamespace(file_checksum="c" * 64)
    )

    with pytest.raises(ValueError, match="pilot.*allow-pilot"):
        run_slice.build_execution_plan(run_slice.parse_args(_args(tmp_path)))


def test_production_plan_accepts_pilot_with_explicit_opt_in(monkeypatch, tmp_path):
    manifest = _Manifest("episode", evidence_class="pilot")
    episode = SimpleNamespace(manifest=manifest)
    monkeypatch.setattr(run_slice.EpisodeManifest, "from_path", lambda path: manifest)
    monkeypatch.setattr(run_slice, "load_runtime_protocol", lambda path: _Protocol())
    monkeypatch.setattr(
        run_slice, "load_parameters", lambda path, gamma: SimpleNamespace(file_checksum="c" * 64)
    )
    monkeypatch.setattr(
        run_slice.RuntimeRunSpec,
        "from_protocol",
        lambda protocol, **kwargs: SimpleNamespace(method_id=kwargs["method_id"]),
    )
    monkeypatch.setattr(run_slice, "adapt", lambda manifest, parameters, runtime_spec: episode)

    args = run_slice.parse_args(_args(tmp_path, "--allow-pilot"))

    assert run_slice.build_execution_plan(args)


def test_confirmatory_execution_requires_a_frozen_pilot_gate(monkeypatch, tmp_path):
    manifest = _Manifest("episode", evidence_class="confirmatory")
    monkeypatch.setattr(run_slice.EpisodeManifest, "from_path", lambda path: manifest)
    monkeypatch.setattr(run_slice, "load_runtime_protocol", lambda path: _Protocol())
    monkeypatch.setattr(
        run_slice,
        "load_parameters",
        lambda path, gamma: SimpleNamespace(file_checksum="c" * 64),
    )

    result = run_slice.main(_args(tmp_path))

    assert result == 2


def test_iter_execution_plan_loads_manifest_objects_lazily(monkeypatch, tmp_path):
    manifests = []

    def load_manifest(path):
        manifest = _Manifest(Path(path).stem)
        manifests.append(manifest.episode_id)
        return manifest

    episode = SimpleNamespace(manifest=None)
    monkeypatch.setattr(run_slice.EpisodeManifest, "from_path", load_manifest)
    monkeypatch.setattr(run_slice, "load_runtime_protocol", lambda path: _Protocol())
    monkeypatch.setattr(
        run_slice,
        "load_parameters",
        lambda path, gamma: SimpleNamespace(file_checksum="c" * 64),
    )
    monkeypatch.setattr(
        run_slice.RuntimeRunSpec,
        "from_protocol",
        lambda protocol, **kwargs: SimpleNamespace(
            method_id=kwargs["method_id"],
            protocol_checksum=protocol.checksum,
        ),
    )

    def adapt_manifest(manifest, parameters, runtime_spec):
        episode.manifest = manifest
        return episode

    monkeypatch.setattr(run_slice, "adapt", adapt_manifest)
    first_path = tmp_path / "first.json"
    second_path = tmp_path / "second.json"
    args = run_slice.parse_args(
        [
            "--manifest", str(first_path),
            "--manifest", str(second_path),
            "--protocol", "protocol.yaml",
            "--runs-root", str(tmp_path / "runs"),
        ]
    )

    plan = run_slice.iter_execution_plan(args)
    assert manifests == []
    first = next(plan)
    assert manifests == ["first"]
    assert first[0].episode_id == "first"
    second = next(plan)
    assert manifests == ["first", "second"]
    assert second[0].episode_id == "second"


def test_resume_flag_is_explicitly_available_for_large_shards(tmp_path):
    args = run_slice.parse_args(_args(tmp_path, "--resume"))
    assert args.resume is True


def test_resume_rejects_a_trace_with_a_different_runtime_seed(monkeypatch, tmp_path):
    manifest = _Manifest("episode")
    manifest.checksum = lambda: "a" * 64
    episode = SimpleNamespace(
        manifest=manifest,
        parameters=SimpleNamespace(checksum="c" * 64, gamma=1.0),
    )
    spec = SimpleNamespace(
        effective_seed=17,
        seed_namespace="runtime-v1",
        seed_slot=0,
        order_checksum="d" * 64,
        protocol_version="runtime-confirmatory-v1",
        protocol_checksum="b" * 64,
        repetition_index=0,
    )
    first = SimpleNamespace(
        event_type="episode_started",
        run_id="slice-001",
        episode_id="episode",
        method="independent_choice",
        seed=999,
        manifest_checksum="a" * 64,
        parameters_checksum="c" * 64,
        seed_namespace="runtime-v1",
        seed_slot=0,
        activation_order_checksum="d" * 64,
        runtime_protocol_version="runtime-confirmatory-v1",
        protocol_checksum="b" * 64,
        repetition_index=0,
        metadata={"gamma": 1.0},
    )
    monkeypatch.setattr(run_slice, "read_trace", lambda path: iter([first]))

    with pytest.raises(ValueError, match="identity mismatch"):
        run_slice.validate_existing_trace(
            tmp_path / "events.jsonl",
            episode,
            "independent_choice",
            spec,
            run_id="slice-001",
        )


def test_real_resume_rejects_registry_drift_before_evaluation(monkeypatch, tmp_path):
    manifest = build_manifest(
        episode_id="resume-registry",
        repository="example/resume",
        revision="0" * 40,
        demands=(
            TaskDemand(
                task_id="task-a",
                granularity="file",
                repo_resources=("pkg/a.py",),
                required_tests=(),
            ),
        ),
        generation=CandidateGeneration(
            "uniform_workspace_worker_product",
            1,
            ReplicaTopology(workspace_replicas=2, validation_workers=1),
        ),
        interaction=AbstractInteraction(),
        interaction_provenance="synthetic",
        seed=17,
        activation_order=("task-a",),
        notes={"evidence_class": "builder_smoke"},
    )
    protocol = load_runtime_protocol()
    runtime_spec = RuntimeRunSpec.from_protocol(
        protocol,
        episode_id=manifest.episode_id,
        task_ids=tuple(manifest.demands()),
        method_id="independent_choice",
        gamma=1.0,
        seed_slot=0,
        repetition_index=0,
    )
    episode = adapt(manifest, load_parameters(), runtime_spec=runtime_spec)
    trace_path = tmp_path / "events.jsonl"
    AllocationRunner(episode, run_id="resume-test", runtime_spec=runtime_spec).run(
        IndependentChoice(), trace_path
    )

    lines = []
    for line in trace_path.read_text(encoding="utf-8").splitlines():
        payload = json.loads(line)
        payload["method_registry_checksum"] = "f" * 64
        lines.append(json.dumps(payload, sort_keys=True, separators=(",", ":")))
    trace_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    monkeypatch.setattr(
        run_slice,
        "evaluate_trace",
        lambda *_args: pytest.fail("registry drift must fail before evaluation"),
    )

    with pytest.raises(ValueError, match="method_registry_checksum"):
        run_slice.validate_existing_trace(
            trace_path,
            episode,
            "independent_choice",
            runtime_spec,
            run_id="resume-test",
        )


def test_main_resume_valid_cell_and_registry_drift_never_reconstruct_method(
    monkeypatch, tmp_path
):
    manifest = build_manifest(
        episode_id="main-resume-registry",
        repository="example/main-resume",
        revision="0" * 40,
        demands=(
            TaskDemand(
                task_id="task-a",
                granularity="file",
                repo_resources=("pkg/a.py",),
                required_tests=(),
            ),
        ),
        generation=CandidateGeneration(
            "uniform_workspace_worker_product",
            1,
            ReplicaTopology(workspace_replicas=2, validation_workers=1),
        ),
        interaction=AbstractInteraction(),
        interaction_provenance="synthetic",
        seed=17,
        activation_order=("task-a",),
        notes={"evidence_class": "candidate"},
        parameters_file_checksum=load_parameters().file_checksum,
    )
    manifest_path = tmp_path / "manifest.json"
    manifest_path.write_text(
        json.dumps(manifest.to_json(), sort_keys=True), encoding="utf-8"
    )
    runs_root = tmp_path / "runs"
    output = tmp_path / "episode.csv"
    journal = tmp_path / "episode.journal.jsonl"
    args = [
        "--manifest",
        str(manifest_path),
        "--protocol",
        str(Path(run_slice.REPO_ROOT) / "artifact/configs/runtime_protocol.yaml"),
        "--parameters",
        str(Path(run_slice.REPO_ROOT) / "artifact/configs/parameters.yaml"),
        "--methods",
        "independent_choice",
        "--run-id",
        "main-resume",
        "--runs-root",
        str(runs_root),
        "--output",
        str(output),
        "--journal",
        str(journal),
        "--resume",
    ]

    # The first invocation creates the real 6-slot x 6-repetition journal and
    # canonical traces.  A subsequent valid resume must not construct a method.
    assert run_slice.main(args) == 0
    constructions = []
    monkeypatch.setattr(
        run_slice,
        "_construct_method",
        lambda *call_args: constructions.append(call_args)
        or pytest.fail("valid resume reconstructed a completed method"),
    )
    assert run_slice.main(args) == 0
    assert constructions == []

    first_trace = run_slice.trace_path_for(
        runs_root,
        "main-resume",
        manifest.episode_id,
        "independent_choice/gamma-1/slot-0/rep-0",
    )
    lines = []
    for line in first_trace.read_text(encoding="utf-8").splitlines():
        payload = json.loads(line)
        payload["method_registry_checksum"] = "f" * 64
        lines.append(json.dumps(payload, sort_keys=True, separators=(",", ":")))
    first_trace.write_text("\n".join(lines) + "\n", encoding="utf-8")

    # The journal-backed resume path must reject the trace before either the
    # method factory or the runner/solver boundary is reached.
    assert run_slice.main(args) == 2
    assert constructions == []


def test_default_main_does_not_materialize_compatibility_plan(monkeypatch, tmp_path):
    args = _args(tmp_path)

    monkeypatch.setattr(
        run_slice,
        "build_execution_plan",
        lambda _args: pytest.fail("default execution must not materialize the plan"),
    )
    monkeypatch.setattr(run_slice, "iter_execution_plan", lambda _args: iter(()))

    assert run_slice.main(args) == 0


def test_construct_method_keeps_non_ilp_factories_zero_argument(monkeypatch):
    calls = []

    class ZeroArgumentMethod:
        def __init__(self, *args, **kwargs):
            calls.append((args, kwargs))

    monkeypatch.setitem(run_slice.RUNNABLE_METHODS, "independent_choice", ZeroArgumentMethod)

    method = run_slice._construct_method("independent_choice", object(), object())

    assert isinstance(method, ZeroArgumentMethod)
    assert calls == [((), {})]


def test_production_resume_constructs_ilp_with_cell_context_once(monkeypatch, tmp_path):
    constructions = []
    runner_calls = []
    protocol = object()
    manifest = _Manifest("episode")
    episode = SimpleNamespace(manifest=manifest)
    runtime_spec = SimpleNamespace(
        loaded_protocol=protocol,
        gamma=1.0,
        seed_slot=4,
        repetition_index=2,
    )
    trace_path = tmp_path / "runs" / "events.jsonl"

    class FakeIlp:
        def __init__(self, **kwargs):
            constructions.append(kwargs)

    class FakeRunner:
        def __init__(self, *args, **kwargs):
            runner_calls.append(("init", args, kwargs))

        def run(self, method, path):
            runner_calls.append(("run", method, path))
            return SimpleNamespace(trace_path=path)

    class Row:
        def as_dict(self):
            return {"method": "ilp", "episode_id": "episode"}

    monkeypatch.setitem(run_slice.RUNNABLE_METHODS, "ilp", FakeIlp)
    monkeypatch.setattr(
        run_slice,
        "iter_execution_plan",
        lambda _args: iter([(manifest, episode, "ilp", trace_path, runtime_spec)]),
    )
    monkeypatch.setattr(run_slice, "AllocationRunner", FakeRunner)
    monkeypatch.setattr(run_slice, "evaluate_trace", lambda *_args: Row())
    monkeypatch.setattr(run_slice, "append_episode_row", lambda *_args: None)
    monkeypatch.setattr(run_slice, "validate_existing_trace", lambda *_args, **_kwargs: Row())

    journal = tmp_path / "rows.journal.jsonl"
    args = run_slice.parse_args(
        [
            "--manifest", str(tmp_path / "episode.json"),
            "--protocol", "protocol.yaml",
            "--methods", "ilp",
            "--run-id", "slice-test",
            "--runs-root", str(tmp_path / "runs"),
            "--output", str(tmp_path / "rows.csv"),
            "--journal", str(journal),
            "--resume",
        ]
    )

    assert run_slice._run_resumable(args) == 0
    assert constructions == [{
        "runtime_protocol": protocol,
        "episode_id": "episode",
        "seed_slot": 4,
        "repetition_index": 2,
    }]
    assert len([call for call in runner_calls if call[0] == "run"]) == 1

    monkeypatch.setattr(run_slice, "_rebuild_csv_from_journal", lambda *_args: None)
    assert run_slice._run_resumable(args) == 0
    assert len(constructions) == 1
    assert len([call for call in runner_calls if call[0] == "run"]) == 1
