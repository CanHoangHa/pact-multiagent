from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest


def _module():
    path = Path(__file__).parents[3] / "reproduce" / "rerun_contract.py"
    spec = importlib.util.spec_from_file_location("rerun_contract", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _contract() -> dict[str, object]:
    return {
        "schema": "pact.replication-rerun-contract/v1",
        "kind": "smoke",
        "submission_commit": "a" * 40,
        "steps": [
            {
                "id": "run-smoke",
                "argv": ["docker", "run", "--rm", "example@sha256:abc"],
                "cwd": "source",
                "timeout_seconds": 60,
                "expected_exit_code": 0,
                "environment": {"PACT_OUTPUT": "${OUTPUT_ROOT}"},
            }
        ],
        "postconditions": {"required_files": ["${OUTPUT_ROOT}/smoke.json"]},
    }


def test_rerun_contract_accepts_structured_docker_step() -> None:
    module = _module()
    steps = module._validate_contract(
        _contract(), kind="smoke", expected_commit="a" * 40
    )
    assert steps[0]["id"] == "run-smoke"


def test_rerun_contract_rejects_shell_execution() -> None:
    module = _module()
    contract = _contract()
    contract["steps"][0]["argv"] = ["powershell", "-Command", "anything"]
    with pytest.raises(ValueError, match="not allowlisted"):
        module._validate_contract(contract, kind="smoke", expected_commit="a" * 40)


def test_rerun_contract_binds_submission_commit() -> None:
    module = _module()
    with pytest.raises(ValueError, match="submission_commit"):
        module._validate_contract(
            _contract(), kind="smoke", expected_commit="b" * 40
        )


def test_rerun_contract_rejects_host_environment_override() -> None:
    module = _module()
    contract = _contract()
    contract["steps"][0]["environment"] = {"PATH": "C:/unexpected"}
    with pytest.raises(ValueError, match="environment is invalid"):
        module._validate_contract(
            contract, kind="smoke", expected_commit="a" * 40
        )


def test_reported_contract_paths_do_not_disclose_host_roots(tmp_path: Path) -> None:
    module = _module()
    roots = {
        "PACKAGE_ROOT": tmp_path / "private-user/package",
        "SOURCE_ROOT": tmp_path / "private-user/source",
        "OUTPUT_ROOT": tmp_path / "private-user/output",
    }
    value = str(roots["SOURCE_ROOT"] / "reproduce/execute_release_recipe.py")
    redacted = module._redact_host_path(value, roots)
    assert str(tmp_path) not in redacted
    assert redacted == "${SOURCE_ROOT}/reproduce/execute_release_recipe.py"
