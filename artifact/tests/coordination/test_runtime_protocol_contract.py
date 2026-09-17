from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from pact_artifact.coordination.protocol import RuntimeProtocol, load_runtime_protocol


def _default_payload() -> dict[str, object]:
    return yaml.safe_load(
        Path("artifact/configs/runtime_protocol.yaml").read_text(encoding="utf-8")
    )


def _write_payload(path: Path, payload: dict[str, object]) -> None:
    path.write_text(yaml.safe_dump(payload, sort_keys=False), encoding="utf-8")


def test_default_protocol_has_the_frozen_registry_and_controls():
    protocol = load_runtime_protocol()

    assert protocol.protocol_version == "runtime-confirmatory-v2"
    assert protocol.seed_namespace == "pact/runtime/confirmatory-v2"
    assert protocol.seed_slots == (0, 1, 2, 3, 4, 5)
    assert protocol.repetitions == 6
    assert protocol.activation_order_policy == "hash_shuffle_v1"
    assert protocol.tie_breaking_policy == "task_local_sha256_v1"
    assert protocol.primary_gamma == 1.0
    assert protocol.gamma_sweep == (0.25, 1.0, 4.0)
    assert protocol.primary_methods == (
        "independent_choice",
        "fixed_order_greedy",
        "conflict_aware_greedy",
        "central_greedy",
        "ilp",
        "pact",
    )
    assert protocol.ablation_methods == (
        "pact_no_prices",
        "pact_congestion_only",
        "pact_conflict_only",
        "pact_log_linear",
    )
    assert protocol.ilp == {
        "backend": "highs",
        "solver_time_limit_seconds": 1.0,
        "process_time_limit_seconds": 2.0,
        "threads": 1,
        "relative_gap": 0.0,
        "logical_solver_seed_policy": "sha256_episode_slot_v1",
    }
    assert protocol.analysis == {
        "bootstrap_samples": 10000,
        "bootstrap_seed": 2027,
        "confidence_level": 0.95,
        "unit": "repository",
        "primary_reference": "independent_choice",
        "exact_reference_status": "optimal",
        "exact_reference_requires_verified_proof": True,
    }


def test_checksums_are_stable_and_effective_checksum_ignores_yaml_map_order(tmp_path: Path):
    protocol = load_runtime_protocol()
    reordered = tmp_path / "reordered.yaml"
    reordered.write_text(
        """
analysis:
  exact_reference_requires_verified_proof: true
  exact_reference_status: optimal
  primary_reference: independent_choice
  unit: repository
  confidence_level: 0.95
  bootstrap_seed: 2027
  bootstrap_samples: 10000
activation_order_policy: hash_shuffle_v1
gamma_sweep: [0.25, 1.0, 4.0]
ablation_methods: [pact_no_prices, pact_congestion_only, pact_conflict_only, pact_log_linear]
ilp:
  logical_solver_seed_policy: sha256_episode_slot_v1
  relative_gap: 0.0
  threads: 1
  process_time_limit_seconds: 2.0
  solver_time_limit_seconds: 1.0
  backend: highs
primary_methods: [independent_choice, fixed_order_greedy, conflict_aware_greedy, central_greedy, ilp, pact]
tie_breaking_policy: task_local_sha256_v1
repetitions: 6
seed_slots: [0, 1, 2, 3, 4, 5]
seed_namespace: pact/runtime/confirmatory-v2
primary_gamma: 1.0
protocol_version: runtime-confirmatory-v2
""",
        encoding="utf-8",
    )

    assert protocol.checksum == load_runtime_protocol().checksum
    assert protocol.checksum == load_runtime_protocol(reordered).checksum
    assert protocol.file_checksum != load_runtime_protocol(reordered).file_checksum


def test_seed_and_activation_order_are_deterministic_and_use_supplied_tasks():
    protocol = load_runtime_protocol()
    task_ids = ("a", "b", "c")

    assert protocol.seed_for("episode", 0, "method", "pact") == protocol.seed_for(
        "episode", 0, "method", "pact"
    )
    order = protocol.activation_order("episode", task_ids, 0)
    assert order == protocol.activation_order("episode", task_ids, 0)
    assert set(order) == set(task_ids)
    assert len(order) == len(task_ids)


def test_protocol_rejects_unknown_method_gamma_and_seed_slot():
    protocol = load_runtime_protocol()

    with pytest.raises(ValueError, match="unknown method"):
        protocol.validate_method("not-a-method")
    with pytest.raises(ValueError, match="gamma"):
        protocol.validate_gamma(2.0)
    with pytest.raises(ValueError, match="seed_slot"):
        protocol.seed_for("episode", 6, "method", "pact")
    with pytest.raises(ValueError, match="seed_slot"):
        protocol.activation_order("episode", ("a",), 6)


def test_protocol_rejects_invalid_solver_limits_and_gamma_binding(tmp_path: Path):
    invalid = tmp_path / "invalid.yaml"
    invalid.write_text(
        """
protocol_version: runtime-confirmatory-v1
seed_namespace: pact/runtime/confirmatory-v1
seed_slots: [0, 1, 2, 3, 4, 5]
repetitions: 6
activation_order_policy: hash_shuffle_v1
tie_breaking_policy: task_local_sha256_v1
primary_gamma: 0.75
gamma_sweep: [0.75]
primary_methods: [independent_choice]
ablation_methods: []
ilp:
  backend: cbc
  solver_time_limit_seconds: 2.0
  process_time_limit_seconds: 1.0
  threads: 1
  relative_gap: 0.0
  logical_solver_seed_policy: sha256_episode_slot_v1
analysis: {}
""",
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="primary_gamma"):
        load_runtime_protocol(invalid)

    valid_shape = _default_payload()
    valid_shape["ilp"]["solver_time_limit_seconds"] = 2.0
    valid_shape["ilp"]["process_time_limit_seconds"] = 1.0
    _write_payload(invalid, valid_shape)
    with pytest.raises(ValueError, match="process_time_limit_seconds"):
        load_runtime_protocol(invalid)


def test_protocol_requires_gamma_primary_and_full_sweep_to_match_parameters(tmp_path: Path):
    primary_mismatch = _default_payload()
    primary_mismatch["primary_gamma"] = 0.25
    primary_path = tmp_path / "primary-mismatch.yaml"
    _write_payload(primary_path, primary_mismatch)

    with pytest.raises(ValueError, match="primary_gamma.*parameters.yaml"):
        load_runtime_protocol(primary_path)

    sweep_mismatch = _default_payload()
    sweep_mismatch["gamma_sweep"] = [0.25, 1.0]
    sweep_path = tmp_path / "sweep-mismatch.yaml"
    _write_payload(sweep_path, sweep_mismatch)

    with pytest.raises(ValueError, match="gamma_sweep.*parameters.yaml"):
        load_runtime_protocol(sweep_path)


@pytest.mark.parametrize(
    ("location", "key"),
    (("top-level", "unexpected"), ("ilp", "unexpected"), ("analysis", "unexpected")),
)
def test_protocol_rejects_unknown_yaml_keys(
    tmp_path: Path, location: str, key: str
):
    payload = _default_payload()
    target = payload if location == "top-level" else payload[location]
    target[key] = True
    path = tmp_path / f"unknown-{location}.yaml"
    _write_payload(path, payload)

    with pytest.raises(ValueError, match="unknown key"):
        load_runtime_protocol(path)


@pytest.mark.parametrize(
    ("field", "value"),
    (
        ("seed_slots", [0, 1, 2, 3, 4]),
        ("repetitions", 5),
        (
            "primary_methods",
            [
                "fixed_order_greedy",
                "independent_choice",
                "conflict_aware_greedy",
                "central_greedy",
                "ilp",
                "pact",
            ],
        ),
        (
            "ablation_methods",
            [
                "pact_congestion_only",
                "pact_no_prices",
                "pact_conflict_only",
                "pact_log_linear",
            ],
        ),
    ),
)
def test_confirmatory_protocol_requires_exact_shape(
    tmp_path: Path, field: str, value: object
):
    payload = _default_payload()
    payload[field] = value
    path = tmp_path / f"malformed-{field}.yaml"
    _write_payload(path, payload)

    with pytest.raises(ValueError, match="runtime-confirmatory-v2.*exact"):
        load_runtime_protocol(path)


def test_direct_protocol_construction_freezes_nested_mappings():
    ilp = {
        "backend": "cbc",
        "solver_time_limit_seconds": 1.0,
        "process_time_limit_seconds": 2.0,
        "threads": 1,
        "relative_gap": 0.0,
        "logical_solver_seed_policy": "sha256_episode_slot_v1",
    }
    analysis = {
        "bootstrap_samples": 10000,
        "bootstrap_seed": 2027,
        "confidence_level": 0.95,
        "unit": "repository",
        "primary_reference": "independent_choice",
        "exact_reference_status": "optimal",
        "exact_reference_requires_verified_proof": True,
    }
    protocol = RuntimeProtocol(
        protocol_version="runtime-confirmatory-v1",
        seed_namespace="pact/runtime/confirmatory-v1",
        seed_slots=[0, 1, 2, 3, 4, 5],
        repetitions=6,
        activation_order_policy="hash_shuffle_v1",
        tie_breaking_policy="task_local_sha256_v1",
        primary_gamma=1.0,
        gamma_sweep=[0.25, 1.0, 4.0],
        primary_methods=[
            "independent_choice",
            "fixed_order_greedy",
            "conflict_aware_greedy",
            "central_greedy",
            "ilp",
            "pact",
        ],
        ablation_methods=[
            "pact_no_prices",
            "pact_congestion_only",
            "pact_conflict_only",
            "pact_log_linear",
        ],
        ilp=ilp,
        analysis=analysis,
        _file_checksum="a" * 64,
    )

    ilp["threads"] = 99
    analysis["bootstrap_samples"] = 1
    assert protocol.ilp["threads"] == 1
    assert protocol.analysis["bootstrap_samples"] == 10000
    with pytest.raises(TypeError):
        protocol.ilp["threads"] = 99
