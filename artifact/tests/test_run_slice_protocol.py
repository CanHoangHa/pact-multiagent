from __future__ import annotations

import importlib.util
from pathlib import Path
from types import SimpleNamespace

import pytest

from pact_artifact.coordination.protocol import RuntimeProtocol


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


class _Protocol(RuntimeProtocol):
    def __init__(self):
        super().__init__(
            protocol_version="test-runtime",
            seed_namespace="test/runtime",
            seed_slots=(0,),
            repetitions=1,
            activation_order_policy="hash_shuffle_v1",
            tie_breaking_policy="task_local_sha256_v1",
            primary_gamma=1.0,
            gamma_sweep=(1.0,),
            primary_methods=tuple(run_slice.PRIMARY_METHODS),
            ablation_methods=tuple(run_slice.ABLATION_METHODS),
            ilp={
                "backend": "highs",
                "solver_time_limit_seconds": 1.0,
                "process_time_limit_seconds": 2.0,
                "threads": 1,
                "relative_gap": 0.0,
                "logical_solver_seed_policy": "sha256_episode_slot_v1",
            },
            analysis={
                "bootstrap_samples": 100,
                "bootstrap_seed": 1,
                "confidence_level": 0.95,
                "unit": "repository",
                "primary_reference": "independent_choice",
                "exact_reference_status": "optimal",
                "exact_reference_requires_verified_proof": True,
            },
            _file_checksum="b" * 64,
        )


def _args(tmp_path, *extra):
    manifest_path = tmp_path / "episode.json"
    manifest_path.write_text("{}", encoding="utf-8")
    return [
        "--manifest", str(manifest_path),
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


def test_active_v5_plan_requires_explicit_release_descriptor(monkeypatch, tmp_path):
    manifest = _Manifest("episode")
    monkeypatch.setattr(run_slice.EpisodeManifest, "from_path", lambda path: manifest)
    monkeypatch.setattr(
        run_slice,
        "load_runtime_protocol",
        lambda path: SimpleNamespace(
            protocol_version="runtime-confirmatory-v5", checksum="b" * 64
        ),
    )
    monkeypatch.setattr(
        run_slice,
        "load_parameters",
        lambda path, gamma: SimpleNamespace(file_checksum="c" * 64),
    )
    with pytest.raises(ValueError, match="release"):
        run_slice.build_execution_plan(
            run_slice.parse_args(_args(tmp_path, "--cell-plan-lock", "v2.lock"))
        )


def test_active_release_rejects_independently_supplied_protocol_identity(
    monkeypatch, tmp_path
):
    binding = SimpleNamespace(
        protocol=SimpleNamespace(checksum="a" * 64),
        lock_path=tmp_path / "locked-v2.json",
    )
    monkeypatch.setattr(run_slice, "load_active_release", lambda path, repo_root: binding)
    monkeypatch.setattr(
        run_slice,
        "load_runtime_protocol",
        lambda path: SimpleNamespace(checksum="b" * 64),
    )
    args = run_slice.parse_args(
        _args(tmp_path, "--release", str(tmp_path / "release.json"))
    )
    with pytest.raises(ValueError, match="does not match"):
        run_slice.build_execution_plan(args)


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


def test_v3_plan_runs_ilp_once_and_keeps_the_other_primary_grid(monkeypatch, tmp_path):
    manifest = _Manifest("episode")
    episode = SimpleNamespace(manifest=manifest)
    (tmp_path / "episode.json").write_text("{}", encoding="utf-8")
    monkeypatch.setattr(run_slice.EpisodeManifest, "from_path", lambda path: manifest)
    monkeypatch.setattr(
        run_slice,
        "load_parameters",
        lambda path, gamma: SimpleNamespace(file_checksum="c" * 64),
    )
    monkeypatch.setattr(
        run_slice.RuntimeRunSpec,
        "from_protocol",
        lambda protocol, **kwargs: SimpleNamespace(**kwargs),
    )
    monkeypatch.setattr(run_slice, "adapt", lambda manifest, parameters, runtime_spec: episode)

    args = run_slice.parse_args(
        [
            "--manifest", str(tmp_path / "episode.json"),
            "--protocol", "artifact/configs/runtime_protocol_v3.yaml",
            "--methods", "primary",
            "--runs-root", str(tmp_path / "runs"),
            "--output", str(tmp_path / "rows.csv"),
        ]
    )
    plan = run_slice.build_execution_plan(args)

    ilp = [item for item in plan if item[2] == "ilp"]
    other = [item for item in plan if item[2] != "ilp"]
    assert len(ilp) == 1
    assert len(other) == 5 * 6 * 6
    assert ilp[0][4].gamma == 1.0
    assert ilp[0][4].seed_slot == 0
    assert ilp[0][4].repetition_index == 0


def test_v3_nonprimary_gamma_does_not_repeat_ilp(monkeypatch, tmp_path):
    manifest = _Manifest("episode")
    episode = SimpleNamespace(manifest=manifest)
    (tmp_path / "episode.json").write_text("{}", encoding="utf-8")
    monkeypatch.setattr(run_slice.EpisodeManifest, "from_path", lambda path: manifest)
    monkeypatch.setattr(
        run_slice,
        "load_parameters",
        lambda path, gamma: SimpleNamespace(file_checksum="c" * 64),
    )
    monkeypatch.setattr(
        run_slice.RuntimeRunSpec,
        "from_protocol",
        lambda protocol, **kwargs: SimpleNamespace(**kwargs),
    )
    monkeypatch.setattr(run_slice, "adapt", lambda manifest, parameters, runtime_spec: episode)

    args = run_slice.parse_args(
        [
            "--manifest", str(tmp_path / "episode.json"),
            "--protocol", "artifact/configs/runtime_protocol_v3.yaml",
            "--methods", "primary",
            "--gamma", "0.25",
            "--runs-root", str(tmp_path / "runs"),
            "--output", str(tmp_path / "rows.csv"),
        ]
    )
    plan = run_slice.build_execution_plan(args)

    assert not [item for item in plan if item[2] == "ilp"]
    assert len(plan) == 5 * 6 * 6


def test_ablation_study_alias_selects_exact_registered_methods(monkeypatch, tmp_path):
    manifest = _Manifest("episode")
    episode = SimpleNamespace(manifest=manifest)
    monkeypatch.setattr(run_slice.EpisodeManifest, "from_path", lambda path: manifest)
    monkeypatch.setattr(run_slice, "load_runtime_protocol", lambda path: _Protocol())
    monkeypatch.setattr(
        run_slice,
        "load_parameters",
        lambda path, gamma: SimpleNamespace(file_checksum="c" * 64),
    )
    monkeypatch.setattr(
        run_slice.RuntimeRunSpec,
        "from_protocol",
        lambda protocol, **kwargs: SimpleNamespace(**kwargs),
    )
    monkeypatch.setattr(run_slice, "adapt", lambda manifest, parameters, runtime_spec: episode)

    plan = run_slice.build_execution_plan(
        run_slice.parse_args(_args(tmp_path, "--methods", "ablation-study"))
    )

    assert [item[2] for item in plan] == [
        "pact",
        "pact_no_prices",
        "pact_congestion_only",
        "pact_conflict_only",
        "pact_log_linear",
    ]
    assert "ilp" not in {item[2] for item in plan}


def test_rescoped_ablation_aliases_are_exact_and_exclude_ilp() -> None:
    assert run_slice._resolve_method_names("ablation-core") == [
        "pact",
        "pact_no_prices",
        "pact_congestion_only",
        "pact_conflict_only",
    ]
    assert run_slice._resolve_method_names("log-linear-sensitivity") == [
        "pact",
        "pact_log_linear",
    ]
    assert "ilp" not in run_slice._resolve_method_names("ablation-core")
    assert "ilp" not in run_slice._resolve_method_names("log-linear-sensitivity")


def test_locked_plan_rejects_requested_method_outside_lock(monkeypatch, tmp_path):
    manifest = _Manifest("episode")
    episode = SimpleNamespace(manifest=manifest)
    protocol = _Protocol()
    methods = [
        "pact",
        "pact_no_prices",
        "pact_congestion_only",
        "pact_conflict_only",
        "pact_log_linear",
    ]
    lock = {
        "schema_version": "pact.cell-plan-lock/v2",
        "cell_plan_family": "primary_ablation",
        "gamma_values": [1.0],
        "protocol_checksum": protocol.checksum,
        "method_registry_checksum": "r" * 64,
        "parameters_file_checksum": "f" * 64,
        "parameters_checksum": "p" * 64,
        "method_ids": methods,
        "cell_keys": [
            {
                "manifest_id": "episode",
                "method_id": method,
                "gamma": 1.0,
                "seed_slot": 0,
                "repetition_index": 0,
            }
            for method in methods
        ],
    }
    monkeypatch.setattr(run_slice.EpisodeManifest, "from_path", lambda path: manifest)
    monkeypatch.setattr(run_slice, "load_runtime_protocol", lambda path: protocol)
    monkeypatch.setattr(run_slice, "_load_cell_plan_lock", lambda args: lock)
    monkeypatch.setattr(run_slice, "method_registry_checksum", lambda protocol: "r" * 64)
    monkeypatch.setattr(
        run_slice,
        "load_parameters",
        lambda path, gamma=None: SimpleNamespace(
            file_checksum="f" * 64,
            checksum="p" * 64,
            gamma=1.0,
        ),
    )
    monkeypatch.setattr(
        run_slice.RuntimeRunSpec,
        "from_protocol",
        lambda protocol, **kwargs: SimpleNamespace(**kwargs),
    )
    monkeypatch.setattr(run_slice, "adapt", lambda manifest, parameters, runtime_spec: episode)
    requested = ",".join([*methods, "central_greedy"])
    args = run_slice.parse_args(
        _args(
            tmp_path,
            "--methods",
            requested,
            "--cell-plan-lock",
            str(tmp_path / "lock.json"),
        )
    )

    with pytest.raises(ValueError, match="methods do not match cell-plan lock"):
        run_slice.build_execution_plan(args)


def test_v5_plan_rejects_parameter_gamma_mismatch_under_cell_plan_lock(
    monkeypatch, tmp_path
):
    manifest = _Manifest("episode")
    episode = SimpleNamespace(manifest=manifest)
    protocol = SimpleNamespace(
        protocol_version="runtime-confirmatory-v5", checksum="b" * 64
    )
    lock = {
        "cell_plan_family": "primary_gamma",
        "gamma_values": [1.0],
        "protocol_checksum": protocol.checksum,
        "method_registry_checksum": "r" * 64,
        "parameters_file_checksum": "f" * 64,
        "parameters_checksum": "p" * 64,
    }
    monkeypatch.setattr(run_slice.EpisodeManifest, "from_path", lambda path: manifest)
    monkeypatch.setattr(run_slice, "load_runtime_protocol", lambda path: protocol)
    monkeypatch.setattr(run_slice, "_load_cell_plan_lock", lambda args: lock)
    monkeypatch.setattr(
        run_slice, "method_registry_checksum", lambda value: "r" * 64
    )
    monkeypatch.setattr(
        run_slice,
        "load_parameters",
        lambda path, gamma: SimpleNamespace(
            file_checksum="f" * 64, checksum="p" * 64, gamma=0.25
        ),
    )
    monkeypatch.setattr(
        run_slice,
        "iter_protocol_cells",
        lambda value, episode_id: iter(
            [
                SimpleNamespace(
                    method_id="independent_choice",
                    gamma=1.0,
                    seed_slot=0,
                    repetition_index=0,
                )
            ]
        ),
    )
    monkeypatch.setattr(
        run_slice.RuntimeRunSpec,
        "from_protocol",
        lambda value, **kwargs: SimpleNamespace(**kwargs),
    )
    monkeypatch.setattr(run_slice, "adapt", lambda manifest, parameters, runtime_spec: episode)

    args = run_slice.parse_args(
        _args(
            tmp_path,
            "--cell-plan-lock",
            str(tmp_path / "primary.lock.json"),
            "--provenance-ledger",
            str(tmp_path / "provenance.json"),
        )
    )

    with pytest.raises(ValueError, match="release"):
        run_slice.build_execution_plan(args)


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


def test_preflight_rejects_invalid_last_cell_before_any_runner_call(monkeypatch, tmp_path):
    manifest = _Manifest("episode")
    episode = SimpleNamespace(manifest=manifest)
    spec = SimpleNamespace(gamma=1.0, seed_slot=0, repetition_index=0)
    planned = [
        (manifest, episode, "independent_choice", tmp_path / "one.jsonl", spec),
    ]
    def broken_plan(args):
        del args
        yield planned[0]
        raise ValueError("invalid last manifest")

    monkeypatch.setattr(run_slice, "iter_execution_plan", broken_plan)
    runner_called = []
    monkeypatch.setattr(
        run_slice,
        "AllocationRunner",
        lambda *args, **kwargs: runner_called.append(True),
    )
    assert run_slice.main(_args(tmp_path)) == 2
    assert runner_called == []
    assert not list((tmp_path / "runs").rglob("events.jsonl"))


@pytest.mark.parametrize("invalid_position", [0, 1, 2])
def test_preflight_rejects_invalid_cell_at_any_batch_position(
    monkeypatch, tmp_path, invalid_position
):
    manifest = _Manifest("episode")
    episode = SimpleNamespace(manifest=manifest)
    spec = SimpleNamespace(gamma=1.0, seed_slot=0, repetition_index=0)
    planned = [
        (
            manifest,
            episode,
            "independent_choice",
            tmp_path / f"cell-{index}.jsonl",
            spec,
        )
        for index in range(3)
    ]

    def broken_plan(args):
        del args
        for index, item in enumerate(planned):
            if index == invalid_position:
                raise ValueError("invalid batch member")
            yield item

    monkeypatch.setattr(run_slice, "iter_execution_plan", broken_plan)
    runner_called = []
    monkeypatch.setattr(
        run_slice,
        "AllocationRunner",
        lambda *args, **kwargs: runner_called.append(True),
    )

    assert run_slice.main(_args(tmp_path)) == 2
    assert runner_called == []
    assert not list((tmp_path / "runs").rglob("events.jsonl"))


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

    with pytest.raises(ValueError, match="pilot.*pilot-blinded"):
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

    args = run_slice.parse_args(_args(tmp_path, "--pilot-blinded"))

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
    first_path.write_text("{}", encoding="utf-8")
    second_path.write_text("{}", encoding="utf-8")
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


def test_preflight_plan_only_does_not_materialize_episode(monkeypatch, tmp_path):
    manifest = _Manifest("episode")
    monkeypatch.setattr(run_slice.EpisodeManifest, "from_path", lambda path: manifest)
    monkeypatch.setattr(run_slice, "load_runtime_protocol", lambda path: _Protocol())
    monkeypatch.setattr(
        run_slice,
        "load_parameters",
        lambda path, gamma: SimpleNamespace(file_checksum="c" * 64),
    )
    monkeypatch.setattr(
        run_slice,
        "adapt",
        lambda *args, **kwargs: (_ for _ in ()).throw(
            AssertionError("preflight must not materialize an episode")
        ),
    )
    args = run_slice.parse_args(_args(tmp_path))
    args._preflight_plan_only = True

    manifest_value, episode, method, _trace, spec = next(
        run_slice.iter_execution_plan(args)
    )

    assert manifest_value is manifest
    assert episode is None
    assert method == "independent_choice"
    assert spec.episode_id == "episode"


def test_resume_flag_is_explicitly_available_for_large_shards(tmp_path):
    args = run_slice.parse_args(_args(tmp_path, "--resume"))
    assert args.resume is True


def test_ilp_method_is_bound_to_frozen_runtime_cell(monkeypatch):
    calls = []
    method = object()
    monkeypatch.setitem(
        run_slice.RUNNABLE_METHODS,
        "ilp",
        lambda **kwargs: calls.append(kwargs) or method,
    )
    protocol = object()
    runtime_spec = SimpleNamespace(
        loaded_protocol=protocol,
        seed_slot=2,
        repetition_index=3,
    )

    assert run_slice._method_for_cell(
        "ilp", runtime_spec, episode_id="episode-1"
    ) is method
    assert calls == [{
        "runtime_protocol": protocol,
        "episode_id": "episode-1",
        "seed_slot": 2,
        "repetition_index": 3,
    }]


def test_non_ilp_method_uses_default_factory(monkeypatch):
    calls = []
    method = object()
    monkeypatch.setitem(
        run_slice.RUNNABLE_METHODS,
        "pact",
        lambda **kwargs: calls.append(kwargs) or method,
    )

    assert run_slice._method_for_cell(
        "pact", SimpleNamespace(), episode_id="episode-1"
    ) is method
    assert calls == [{}]


def test_only_production_ilp_cells_require_process_isolation():
    runtime_spec = SimpleNamespace()

    assert run_slice._requires_cell_isolation("ilp", runtime_spec) is True
    assert run_slice._requires_cell_isolation("ilp", None) is False
    assert run_slice._requires_cell_isolation("pact", runtime_spec) is False


def test_ilp_lifecycle_watchdog_wraps_the_frozen_process_budget():
    spec = SimpleNamespace(
        solver_config={"process_time_limit_seconds": 2.0}
    )

    assert run_slice._ilp_lifecycle_watchdog_seconds(spec) == pytest.approx(4.0)

    with pytest.raises(ValueError, match="process_time_limit_seconds"):
        run_slice._ilp_lifecycle_watchdog_seconds(
            SimpleNamespace(solver_config={})
        )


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


def test_default_main_does_not_materialize_compatibility_plan(monkeypatch, tmp_path):
    args = _args(tmp_path)

    monkeypatch.setattr(
        run_slice,
        "build_execution_plan",
        lambda _args: pytest.fail("default execution must not materialize the plan"),
    )
    monkeypatch.setattr(run_slice, "iter_execution_plan", lambda _args: iter(()))

    assert run_slice.main(args) == 0
