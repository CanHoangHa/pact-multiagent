#!/usr/bin/env python3
"""Validate and execute checksum-bound smoke/full rerun contracts."""

from __future__ import annotations

import json
import os
import platform
import re
import shutil
import subprocess
import sys
import time
from collections.abc import Mapping
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT / "artifact") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "artifact"))

from pact_artifact.reproduction.package import sha256_file, verify_package  # noqa: E402

SCHEMA = "pact.replication-rerun-contract/v1"
KINDS = {"smoke": "smoke_contract", "full": "full_rerun_contract"}
ALLOWED_EXECUTABLES = {"docker", "docker.exe", "uv", "uv.exe", "python", "python.exe", "python3"}
TOKEN_RE = re.compile(r"\$\{(PACKAGE_ROOT|SOURCE_ROOT|OUTPUT_ROOT)\}")
ENV_RE = re.compile(r"^[A-Z_][A-Z0-9_]*$")
ALLOWED_ENV_NAMES = {"MPLCONFIGDIR", "PYTHONHASHSEED"}


def _load_object(path: Path, label: str) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError(f"{label} must be a JSON object")
    return value


def _manifest_entries(package_root: Path) -> list[Mapping[str, Any]]:
    manifest = _load_object(package_root / "ARTIFACT_MANIFEST.json", "artifact manifest")
    files = manifest.get("files")
    if not isinstance(files, list):
        raise ValueError("ARTIFACT_MANIFEST.files must be a list")
    return [item for item in files if isinstance(item, Mapping)]


def _contract_path(package_root: Path, kind: str) -> Path:
    role = KINDS[kind]
    matches = [item for item in _manifest_entries(package_root) if item.get("role") == role]
    if len(matches) != 1:
        raise ValueError(f"package must contain exactly one {role}, found {len(matches)}")
    relative = Path(str(matches[0].get("path", "")))
    if relative.is_absolute() or ".." in relative.parts:
        raise ValueError(f"unsafe {role} path")
    path = (package_root / relative).resolve()
    if package_root != path and package_root not in path.parents:
        raise ValueError(f"{role} escapes package root")
    return path


def _source_commit(source_root: Path) -> str:
    completed = subprocess.run(
        ["git", "rev-parse", "HEAD"],
        cwd=source_root,
        check=False,
        capture_output=True,
        text=True,
    )
    if completed.returncode:
        raise ValueError("cannot read source checkout revision")
    dirty = subprocess.run(
        ["git", "status", "--porcelain"],
        cwd=source_root,
        check=False,
        capture_output=True,
        text=True,
    )
    if dirty.returncode or dirty.stdout.strip():
        raise ValueError("source checkout must be clean")
    return completed.stdout.strip()


def _expand(value: str, roots: Mapping[str, Path]) -> str:
    return TOKEN_RE.sub(lambda match: str(roots[match.group(1)]), value)


def _redact_host_path(value: str, roots: Mapping[str, Path]) -> str:
    """Replace clean-room host roots with portable contract tokens."""
    redacted = value
    for name, root in sorted(roots.items(), key=lambda item: len(str(item[1])), reverse=True):
        redacted = redacted.replace(str(root), "${" + name + "}")
    # Reports are portable package evidence, so paths that were successfully
    # tokenized must not retain the host operating system's separator.
    return redacted.replace("\\", "/") if redacted != value else redacted


def _output_path(value: str, roots: Mapping[str, Path]) -> Path:
    path = Path(_expand(value, roots)).resolve()
    output_root = roots["OUTPUT_ROOT"]
    if path != output_root and output_root not in path.parents:
        raise ValueError(f"postcondition path escapes output root: {path}")
    return path


def _json_value(payload: Any, dotted_path: str) -> Any:
    value = payload
    for part in dotted_path.split("."):
        if not isinstance(value, Mapping) or part not in value:
            raise ValueError(f"JSON result lacks field {dotted_path!r}")
        value = value[part]
    return value


def _validate_contract(
    contract: Mapping[str, Any], *, kind: str, expected_commit: str
) -> list[Mapping[str, Any]]:
    if contract.get("schema") != SCHEMA:
        raise ValueError(f"rerun contract schema must be {SCHEMA}")
    if contract.get("kind") != kind:
        raise ValueError(f"rerun contract kind must be {kind}")
    if contract.get("submission_commit") != expected_commit:
        raise ValueError("rerun contract submission_commit differs from PACKAGE_LOCK")
    steps = contract.get("steps")
    if not isinstance(steps, list) or not steps:
        raise ValueError("rerun contract must contain at least one step")
    seen: set[str] = set()
    for step in steps:
        if not isinstance(step, Mapping):
            raise ValueError("each rerun step must be an object")
        step_id = step.get("id")
        if not isinstance(step_id, str) or not step_id or step_id in seen:
            raise ValueError("rerun step IDs must be non-empty and unique")
        seen.add(step_id)
        argv = step.get("argv")
        if not isinstance(argv, list) or not argv or not all(
            isinstance(item, str) and item for item in argv
        ):
            raise ValueError(f"step {step_id} argv must be a non-empty string array")
        if Path(argv[0]).name.lower() not in ALLOWED_EXECUTABLES:
            raise ValueError(f"step {step_id} executable is not allowlisted: {argv[0]}")
        if step.get("cwd") not in {"package", "source", "output"}:
            raise ValueError(f"step {step_id} cwd must be package, source, or output")
        timeout = step.get("timeout_seconds")
        if not isinstance(timeout, int) or isinstance(timeout, bool) or timeout <= 0:
            raise ValueError(f"step {step_id} timeout_seconds must be positive")
        environment = step.get("environment", {})
        if not isinstance(environment, Mapping) or any(
            not isinstance(key, str)
            or not ENV_RE.fullmatch(key)
            or (not key.startswith("PACT_") and key not in ALLOWED_ENV_NAMES)
            or not isinstance(value, str)
            for key, value in environment.items()
        ):
            raise ValueError(f"step {step_id} environment is invalid")
    postconditions = contract.get("postconditions")
    if not isinstance(postconditions, Mapping):
        raise ValueError("rerun contract postconditions must be an object")
    required_files = postconditions.get("required_files", [])
    if not isinstance(required_files, list) or not all(
        isinstance(item, str) and item for item in required_files
    ):
        raise ValueError("postconditions.required_files must be a string array")
    json_equals = postconditions.get("json_equals", [])
    if not isinstance(json_equals, list) or not all(
        isinstance(item, Mapping)
        and isinstance(item.get("path"), str)
        and isinstance(item.get("values"), Mapping)
        for item in json_equals
    ):
        raise ValueError("postconditions.json_equals is invalid")
    return steps


def run_contract(
    *,
    kind: str,
    package_root: Path,
    source_root: Path,
    output_root: Path,
    report_path: Path,
    execute: bool,
) -> int:
    if kind not in KINDS:
        raise ValueError(f"unknown rerun kind: {kind}")
    package_root = package_root.resolve()
    source_root = source_root.resolve()
    output_root = output_root.resolve()
    report_path = report_path.resolve()
    if output_root == package_root or package_root in output_root.parents:
        raise ValueError("output root must be outside the immutable package")
    if report_path == package_root or package_root in report_path.parents:
        raise ValueError("report must be outside the immutable package")

    verification = verify_package(package_root, phase="final", scan_rows=True)
    if verification.exit_code:
        report_path.parent.mkdir(parents=True, exist_ok=True)
        report_path.write_text(
            json.dumps(
                {
                    "schema": "pact.replication-rerun-report/v1",
                    "kind": kind,
                    "status": "PACKAGE_VERIFICATION_FAILED",
                    "package_verification": verification.as_dict(),
                },
                indent=2,
                sort_keys=True,
            )
            + "\n",
            encoding="utf-8",
            newline="\n",
        )
        return verification.exit_code

    lock = _load_object(package_root / "PACKAGE_LOCK.json", "package lock")
    expected_commit = str(lock["submission_source"]["commit"])
    actual_commit = _source_commit(source_root)
    if actual_commit != expected_commit:
        raise ValueError("source checkout differs from locked submission commit")
    contract_path = _contract_path(package_root, kind)
    contract = _load_object(contract_path, f"{kind} contract")
    steps = _validate_contract(contract, kind=kind, expected_commit=expected_commit)
    roots = {
        "PACKAGE_ROOT": package_root,
        "SOURCE_ROOT": source_root,
        "OUTPUT_ROOT": output_root,
    }
    plan = [
        {
            "id": step["id"],
            "argv": [_expand(item, roots) for item in step["argv"]],
            "cwd": str(roots[str(step["cwd"]).upper() + "_ROOT"]),
            "timeout_seconds": step["timeout_seconds"],
            "expected_exit_code": int(step.get("expected_exit_code", 0)),
        }
        for step in steps
    ]
    reported_plan = [
        {
            **item,
            "argv": [_redact_host_path(value, roots) for value in item["argv"]],
            "cwd": _redact_host_path(item["cwd"], roots),
        }
        for item in plan
    ]
    report: dict[str, Any] = {
        "schema": "pact.replication-rerun-report/v1",
        "kind": kind,
        "status": "DRY_RUN_PASS" if not execute else "RUNNING",
        "package_root": "${PACKAGE_ROOT}",
        "package_lock_sha256": sha256_file(package_root / "PACKAGE_LOCK.json"),
        "contract": str(contract_path.relative_to(package_root).as_posix()),
        "contract_sha256": sha256_file(contract_path),
        "submission_commit": actual_commit,
        "platform": platform.platform(),
        "cpu_count": os.cpu_count(),
        "plan": reported_plan,
        "steps": [],
    }
    report_path.parent.mkdir(parents=True, exist_ok=True)
    if not execute:
        report_path.write_text(
            json.dumps(report, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
            newline="\n",
        )
        print(json.dumps(report, indent=2, sort_keys=True))
        return 0
    if output_root.exists():
        raise FileExistsError(f"output root already exists: {output_root}")
    output_root.mkdir(parents=True)
    report["disk_free_before_bytes"] = shutil.disk_usage(output_root).free
    started = time.monotonic()
    for step, expanded, reported in zip(steps, plan, reported_plan, strict=True):
        environment = os.environ.copy()
        environment.update(
            {key: _expand(value, roots) for key, value in step.get("environment", {}).items()}
        )
        step_started = time.monotonic()
        try:
            completed = subprocess.run(
                expanded["argv"],
                cwd=expanded["cwd"],
                env=environment,
                check=False,
                timeout=int(step["timeout_seconds"]),
            )
            exit_code: int | None = completed.returncode
            timed_out = False
        except subprocess.TimeoutExpired:
            exit_code = None
            timed_out = True
        step_report = {
            **reported,
            "exit_code": exit_code,
            "timed_out": timed_out,
            "elapsed_seconds": round(time.monotonic() - step_started, 6),
        }
        report["steps"].append(step_report)
        if timed_out or exit_code != expanded["expected_exit_code"]:
            report["status"] = "FAIL"
            break
    else:
        try:
            postconditions = contract.get("postconditions", {})
            if not isinstance(postconditions, Mapping):
                raise ValueError("postconditions must be an object")
            for raw_path in postconditions.get("required_files", []):
                if not isinstance(raw_path, str) or not _output_path(raw_path, roots).is_file():
                    raise ValueError(f"required rerun output is missing: {raw_path}")
            for check in postconditions.get("json_equals", []):
                if not isinstance(check, Mapping) or not isinstance(check.get("path"), str):
                    raise ValueError("invalid json_equals postcondition")
                payload = _load_object(_output_path(str(check["path"]), roots), "rerun result")
                values = check.get("values")
                if not isinstance(values, Mapping):
                    raise ValueError("json_equals.values must be an object")
                for field, expected in values.items():
                    if _json_value(payload, str(field)) != expected:
                        raise ValueError(f"postcondition differs at {field}")
            report["status"] = "PASS"
        except (OSError, ValueError, json.JSONDecodeError) as exc:
            report["status"] = "FAIL"
            report["postcondition_error"] = str(exc)
    report["elapsed_seconds"] = round(time.monotonic() - started, 6)
    report["disk_free_after_bytes"] = shutil.disk_usage(output_root).free
    report_path.write_text(
        json.dumps(report, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0 if report["status"] == "PASS" else 2
