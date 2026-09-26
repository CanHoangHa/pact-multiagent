from __future__ import annotations

import json

import pytest

from pact_artifact.coordination.trace import (
    EVENT_SCHEMA_VERSION,
    CanonicalEvent,
    JsonlTraceWriter,
    RunIdentity,
    counting_clock,
    is_canonical_resource,
    read_trace,
)
from pact_artifact.coordination.trace.schema import TRACE_SCHEMA_VERSION

MANIFEST_SUM = "a" * 64
PARAMS_SUM = "b" * 64
PROTOCOL_SUM = "c" * 64


def identity(**overrides) -> RunIdentity:
    values = dict(
        run_id="run-1",
        episode_id="ep-1",
        method="independent_choice",
        seed=17,
        manifest_checksum=MANIFEST_SUM,
        parameters_checksum=PARAMS_SUM,
    )
    values.update(overrides)
    return RunIdentity(**values)


def writer(tmp_path, name: str = "events.jsonl", **overrides) -> JsonlTraceWriter:
    return JsonlTraceWriter(
        tmp_path / name, identity=identity(**overrides), clock=counting_clock()
    )


def started(sink: JsonlTraceWriter) -> None:
    sink.emit(
        "episode_started",
        metadata={
            "task_count": 2,
            "manifest_checksum": MANIFEST_SUM,
            "parameters_checksum": PARAMS_SUM,
        },
    )


def event(**overrides) -> CanonicalEvent:
    values = dict(
        schema_version=EVENT_SCHEMA_VERSION,
        run_id="run-1",
        episode_id="ep-1",
        method="pact",
        seed=17,
        manifest_checksum=MANIFEST_SUM,
        parameters_checksum=PARAMS_SUM,
        sequence=0,
        timestamp=0.0,
        event_type="placement_committed",
        outcome="ok",
        task_id="t1",
        action_id="w0/v1",
        resources=("repo:a.py@w0", "validation_worker[1]"),
        metadata={
            "decision_index": 0,
            "workspace_id": 0,
            "worker_id": 1,
            "final": True,
        },
    )
    values.update(overrides)
    if values["schema_version"] == TRACE_SCHEMA_VERSION:
        values.setdefault("inference_class", "confirmatory")
    return CanonicalEvent(**values)


class TestRunIdentity:
    def test_checksums_must_be_sha256_digests(self):
        with pytest.raises(ValueError, match="manifest_checksum must be a sha256"):
            identity(manifest_checksum="not-a-digest")
        with pytest.raises(ValueError, match="parameters_checksum must be a sha256"):
            identity(parameters_checksum="0" * 63)
        with pytest.raises(ValueError, match="parameters_checksum must be a non-empty"):
            identity(parameters_checksum="")

    def test_identity_is_stamped_on_every_event(self, tmp_path):
        with writer(tmp_path) as sink:
            started(sink)
        stamped = next(iter(read_trace(tmp_path / "events.jsonl")))
        assert stamped.manifest_checksum == MANIFEST_SUM
        assert stamped.parameters_checksum == PARAMS_SUM

    def test_confirmatory_identity_stamps_protocol_and_repetition(self, tmp_path):
        with writer(
            tmp_path,
            runtime_protocol_version="runtime-confirmatory-v1",
            protocol_checksum=PROTOCOL_SUM,
            repetition_index=4,
            seed_namespace="pact/runtime/confirmatory-v1",
            seed_slot=2,
            activation_order_checksum="d" * 64,
            construction_seed=17,
            construction_activation_order_checksum="e" * 64,
        ) as sink:
            started(sink)

        stamped = next(iter(read_trace(tmp_path / "events.jsonl")))
        assert stamped.runtime_protocol_version == "runtime-confirmatory-v1"
        assert stamped.protocol_checksum == PROTOCOL_SUM
        assert stamped.repetition_index == 4

    def test_v5_requires_complete_locked_runtime_identity(self):
        with pytest.raises(ValueError, match="runtime-confirmatory-v5"):
            identity(
                runtime_protocol_version="runtime-confirmatory-v5",
                protocol_checksum=PROTOCOL_SUM,
                repetition_index=4,
                seed_namespace="pact/runtime/confirmatory-v5",
                seed_slot=2,
                activation_order_checksum="d" * 64,
                construction_seed=17,
                construction_activation_order_checksum="e" * 64,
            )

    @pytest.mark.parametrize(
        ("field", "value"),
        (
            ("seed_namespace", ""),
            ("seed_slot", None),
            ("seed_slot", -1),
            ("activation_order_checksum", ""),
            ("construction_seed", None),
            ("construction_activation_order_checksum", ""),
            ("protocol_checksum", ""),
            ("repetition_index", None),
        ),
    )
    def test_confirmatory_identity_requires_complete_runtime_fields(self, field, value):
        values = dict(
            runtime_protocol_version="runtime-confirmatory-v1",
            protocol_checksum=PROTOCOL_SUM,
            repetition_index=4,
            seed_namespace="pact/runtime/confirmatory-v1",
            seed_slot=2,
            activation_order_checksum="d" * 64,
            construction_seed=17,
            construction_activation_order_checksum="e" * 64,
        )
        values[field] = value
        with pytest.raises((TypeError, ValueError), match=field):
            event(**values)

    def test_read_trace_rejects_missing_confirmatory_runtime_identity(self, tmp_path):
        path = tmp_path / "events.jsonl"
        with writer(
            tmp_path,
            runtime_protocol_version="runtime-confirmatory-v1",
            protocol_checksum=PROTOCOL_SUM,
            repetition_index=0,
            seed_namespace="pact/runtime/confirmatory-v1",
            seed_slot=0,
            activation_order_checksum="d" * 64,
            construction_seed=17,
            construction_activation_order_checksum="e" * 64,
        ) as sink:
            started(sink)
        payload = json.loads(path.read_text(encoding="utf-8"))
        del payload["construction_seed"]
        path.write_text(json.dumps(payload) + "\n", encoding="utf-8")

        with pytest.raises(ValueError, match="construction_seed"):
            list(read_trace(path))

    def test_historical_runtime_v1_identity_still_parses_without_new_fields(self):
        subject = event(runtime_protocol_version="runtime-v1")
        assert CanonicalEvent.from_json(json.loads(subject.serialize())) == subject

    def test_reader_rejects_protocol_identity_drift_inside_one_trace(self, tmp_path):
        path = tmp_path / "events.jsonl"
        with writer(
            tmp_path,
            runtime_protocol_version="runtime-confirmatory-v1",
            protocol_checksum=PROTOCOL_SUM,
            repetition_index=0,
            seed_namespace="pact/runtime/confirmatory-v1",
            seed_slot=0,
            activation_order_checksum="d" * 64,
            construction_seed=17,
            construction_activation_order_checksum="e" * 64,
        ) as sink:
            started(sink)
            started(sink)
        lines = path.read_text(encoding="utf-8").splitlines()
        second = json.loads(lines[1])
        second["protocol_checksum"] = "e" * 64
        path.write_text(
            lines[0] + "\n" + json.dumps(second, sort_keys=True, separators=(",", ":")) + "\n",
            encoding="utf-8",
        )
        with pytest.raises(ValueError, match="run identity changes mid-trace"):
            list(read_trace(path))

    def test_reader_rejects_identity_drift_inside_one_trace(self, tmp_path):
        path = tmp_path / "events.jsonl"
        with writer(tmp_path) as sink:
            started(sink)
            started(sink)
        lines = path.read_text(encoding="utf-8").splitlines()
        second = json.loads(lines[1])
        second["parameters_checksum"] = "c" * 64
        path.write_text(
            lines[0] + "\n" + json.dumps(second, sort_keys=True, separators=(",", ":")) + "\n",
            encoding="utf-8",
        )
        with pytest.raises(ValueError, match="run identity changes mid-trace"):
            list(read_trace(path))


class TestPayloadContract:
    def test_committed_placement_round_trips(self):
        subject = event()
        assert CanonicalEvent.from_json(json.loads(subject.serialize())) == subject

    def test_committed_placement_requires_a_task_and_action(self):
        with pytest.raises(ValueError, match="requires \\['task_id'\\]"):
            event(task_id=None)
        with pytest.raises(ValueError, match="requires \\['action_id'\\]"):
            event(action_id=None)

    def test_committed_placement_requires_its_resources(self):
        with pytest.raises(ValueError, match="must name the resources it occupies"):
            event(resources=())

    def test_committed_placement_rejects_non_canonical_resources(self):
        with pytest.raises(ValueError, match="non-canonical resource identifiers"):
            event(resources=("a.py", "validation_worker[1]"))

    def test_committed_placement_requires_recompute_metadata(self):
        with pytest.raises(ValueError, match="workspace_id"):
            event(metadata={"decision_index": 0, "worker_id": 1, "final": True})

    def test_committed_placement_must_say_whether_it_is_the_settled_one(self):
        # Without `final`, a trajectory commit and the settled allocation look alike,
        # and the evaluator cannot tell which placement to score.
        with pytest.raises(ValueError, match="'final'"):
            event(metadata={"decision_index": 0, "workspace_id": 0, "worker_id": 1})

    def test_episode_started_requires_both_input_checksums_in_metadata(self):
        with pytest.raises(ValueError, match="requires metadata"):
            event(
                event_type="episode_started",
                task_id=None,
                action_id=None,
                resources=(),
                metadata={"task_count": 2},
            )

    def test_termination_events_require_decisions_and_reason(self):
        with pytest.raises(ValueError, match="requires metadata"):
            event(
                event_type="method_terminated",
                task_id=None,
                action_id=None,
                resources=(),
                metadata={"decisions": 3},
            )

    def test_unknown_event_type_is_rejected(self):
        with pytest.raises(ValueError, match="unknown event_type"):
            event(event_type="freestyle")

    def test_failed_outcome_requires_a_structured_code(self):
        with pytest.raises(ValueError, match="must carry a structured failure code"):
            event(
                event_type="failure",
                outcome="failed",
                task_id=None,
                action_id=None,
                resources=(),
                metadata={"stage": "adapter"},
            )

    def test_successful_outcome_must_not_carry_a_failure_code(self):
        with pytest.raises(ValueError, match="must not carry a failure code"):
            event(failure_code="internal_error")

    def test_unsupported_schema_version_is_rejected(self):
        with pytest.raises(ValueError, match="is not the supported"):
            event(schema_version="1.0.0")

    def test_schema_2_requires_registry_and_environment_identity(self):
        with pytest.raises(ValueError, match="trace schema 2.0.0 requires"):
            event(schema_version=TRACE_SCHEMA_VERSION)

    def test_schema_2_round_trips_identity_and_legacy_fixture_still_passes(self):
        subject = event(
            schema_version=TRACE_SCHEMA_VERSION,
            method_registry_checksum="f" * 64,
            cell_plan_id="primary-v5",
            cell_plan_family="primary_gamma",
            cell_plan_checksum="d" * 64,
            bundle_checksum="e" * 64,
            manifest_list_checksum="1" * 64,
            bundle_generation_revision="bundle-2026-09-19",
            execution_revision="exec-abc",
            repo_tree_checksum="2" * 64,
            analysis_revision="analysis-xyz",
            execution_image="registry/pact@sha256:abc",
            package_lock_checksum="a" * 64,
            package_set_checksum="b" * 64,
            python_implementation="cpython",
            python_version="3.12.5",
            solver_identity_checksum="c" * 64,
        )
        payload = json.loads(subject.serialize())
        assert payload["method_registry_checksum"] == "f" * 64
        assert CanonicalEvent.from_json(payload) == subject

        legacy = event()
        legacy_payload = json.loads(legacy.serialize())
        assert "method_registry_checksum" not in legacy_payload
        assert CanonicalEvent.from_json(legacy_payload) == legacy

    def test_non_serializable_metadata_is_rejected(self):
        with pytest.raises(TypeError, match="JSON-serializable"):
            event(
                metadata={
                    "decision_index": 0,
                    "workspace_id": 0,
                    "worker_id": 1,
                    "final": True,
                    "x": object(),
                }
            )

    def test_canonical_resource_rule(self):
        assert is_canonical_resource("repo:pkg/a.py@w0")
        assert is_canonical_resource("validation_worker[3]")
        assert not is_canonical_resource("pkg/a.py")
        assert not is_canonical_resource("repo:pkg/a.py")


class TestWriter:
    def test_sequence_is_monotonic_and_writer_owned(self, tmp_path):
        with writer(tmp_path) as sink:
            for index in range(3):
                sink.emit(
                    "activation_started",
                    task_id=f"t{index}",
                    metadata={"decision_index": index},
                )
        events = list(read_trace(tmp_path / "events.jsonl"))
        assert [item.sequence for item in events] == [0, 1, 2]
        assert [item.timestamp for item in events] == [0.0, 1.0, 2.0]

    def test_identical_calls_produce_identical_bytes(self, tmp_path):
        for name in ("a.jsonl", "b.jsonl"):
            with writer(tmp_path, name) as sink:
                started(sink)
                sink.emit(
                    "placement_committed",
                    task_id="t1",
                    action_id="w0/v0",
                    resources=("repo:a.py@w0", "validation_worker[0]"),
                    metadata={
                        "decision_index": 0,
                        "workspace_id": 0,
                        "worker_id": 0,
                        "final": True,
                    },
                )
                sink.emit(
                    "episode_finished",
                    metadata={"status": "completed", "committed_tasks": 1},
                )
        assert (tmp_path / "a.jsonl").read_bytes() == (tmp_path / "b.jsonl").read_bytes()

    def test_existing_evidence_is_never_truncated(self, tmp_path):
        path = tmp_path / "events.jsonl"
        with writer(tmp_path) as sink:
            started(sink)
        with pytest.raises(FileExistsError, match="append-only"):
            JsonlTraceWriter(path, identity=identity(run_id="run-2"))

    def test_emitting_outside_the_context_manager_fails(self, tmp_path):
        sink = writer(tmp_path)
        with pytest.raises(RuntimeError, match="not open"):
            started(sink)

    def test_reader_rejects_a_broken_sequence(self, tmp_path):
        path = tmp_path / "events.jsonl"
        with writer(tmp_path) as sink:
            started(sink)
            sink.emit(
                "episode_finished",
                metadata={"status": "completed", "committed_tasks": 0},
            )
        lines = path.read_text(encoding="utf-8").splitlines()
        path.write_text("\n".join(reversed(lines)) + "\n", encoding="utf-8")
        with pytest.raises(ValueError, match="breaks"):
            list(read_trace(path))
