#!/usr/bin/env python3
"""Pilot P0: task x write-footprint x seed, using only the Python standard library.

Quick start (Python 3.10+):
    python -m artifact.src.pilot.p0 sample
    python -m artifact.src.pilot.p0 run --demo --mock --output p0_demo.jsonl
    python -m artifact.src.pilot.p0 summarize --input p0_demo.jsonl
    python -m artifact.src.pilot.p0 sample --output p0_config.json
    python -m artifact.src.pilot.p0 validate --config p0_config.json

The demo NEVER runs an agent, opens a repository, or executes tests. Its outcomes
are synthetic plumbing checks, not evidence for progress invariance.

Real integration:
    python -m artifact.src.pilot.p0 run --config real.json --adapter my_adapter.py --output real.jsonl

The adapter is a separately supplied Python script. It receives one JSON request
on stdin and returns ONE JSON observation on stdout; send diagnostics to stderr.
Request keys: run_id, seed, task, footprint, agent, budget, data_kind.
Observation format:
    {"status": "completed", "actual_write_paths": ["src/calc.py"],
     "task_test_passed": true, "full_suite_passed": true,
     "tokens_used": 500, "tool_calls": 3,
     "artifacts": {"patch_path": null, "log_path": null,
                   "test_report_path": null}, "error": null}

An adapter MUST materialize a fresh isolated task state for EVERY request, use the
requested seed/model/budget, enforce the exact allowed-write-file list (including
resolved/symlink paths), track created/modified/deleted files, and run both task
and regression evaluation independently after execution. The bundled local-Git
adapter materializes task.base_commit and reproduces task.environment_id; a native
SWE-smith adapter uses the instance image and test metadata instead. Evaluation tests
are not restricted by the agent footprint. Read access/tool policy must be kept
constant across footprints. Never edit the source checkout. Real evaluation must
use held-out repositories.

The adapter owns execution, isolation, and process-tree cleanup. It must enforce
budget.timeout_seconds for agent work and return status='timeout' when that
budget expires. --adapter-timeout is a separate infrastructure deadline including
setup/tests; its expiry is an invalid adapter run, not an observed task failure.
This file checks reported observations; it is NOT a sandbox or an agent harness.

Rates exclude invalid/infrastructure runs and report their counts separately.
A task timeout counts as failure only when footprint compliance is known.
Paired comparisons use matching valid seeds within each task. No significance,
equivalence, power, or automatic P0 pass/fail claim is made by this scaffold.
"""

from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from datetime import datetime, timezone
import hashlib
import json
import math
import os
from pathlib import Path, PurePosixPath
import random
import re
import subprocess
import sys
import time
from typing import Sequence, cast

from .p0_types import (
    ArtifactPaths,
    Assessment,
    Backend,
    DataKind,
    Footprint,
    Observation,
    ObservationStatus,
    P0Config,
    ResultRecord,
    RunRequest,
    SWEsmithSource,
)


VERSION = 1
STATUSES: set[ObservationStatus] = {"completed", "timeout", "environment_error", "agent_error",
            "footprint_violation", "budget_exceeded"}
ARTIFACT_KEYS = {"patch_path", "log_path", "test_report_path"}
OBS_KEYS = {"status", "actual_write_paths", "task_test_passed", "full_suite_passed",
            "tokens_used", "tool_calls", "artifacts", "error"}


class P0Error(ValueError):
    """An actionable input, adapter, or results-file error."""


def check(condition: object, message: str) -> None:
    """Ném ``P0Error`` kèm thông điệp dễ sửa khi điều kiện validation sai."""
    if not condition:
        raise P0Error(message)


def fields(value: object, expected: set[str], label: str) -> None:
    """Kiểm tra object có đúng tập field yêu cầu, không thiếu và không thừa."""
    check(isinstance(value, dict), f"{label}: expected an object")
    check(set(value) == set(expected),
          f"{label}: missing={sorted(set(expected) - set(value))}, "
          f"unknown={sorted(set(value) - set(expected))}")


def nonempty(value: object) -> bool:
    """Trả về true khi value là chuỗi có nội dung sau khi bỏ khoảng trắng."""
    return isinstance(value, str) and bool(value.strip())


def integer(value: object, minimum: int = 0) -> bool:
    """Kiểm tra value là số nguyên không nhỏ hơn ngưỡng, loại trừ bool."""
    return type(value) is int and value >= minimum


def finite_number(value: object, minimum: int | float = 0) -> bool:
    """Kiểm tra value là số hữu hạn và không nhỏ hơn ngưỡng."""
    return type(value) in (int, float) and math.isfinite(value) and value >= minimum


def relative_file(value: object) -> str:
    """Xác thực một path file tương đối an toàn theo chuẩn dấu ``/`` của repo."""
    check(nonempty(value), "A file path must be a nonempty string")
    assert isinstance(value, str)
    parts = value.split("/")
    check(not PurePosixPath(value).is_absolute()
          and all(p not in ("", ".", "..") for p in parts)
          and not any(c in value for c in '\\:*?[]\x00\r\n')
          and all(not p.endswith((" ", ".")) for p in parts),
          f"Invalid file path {value!r}: use exact repo-relative paths with '/' and no globs")
    return value


def file_list(value: object, label: str, allow_empty: bool = False) -> None:
    """Xác thực danh sách path: đúng kiểu, không trùng và từng path đều an toàn."""
    check(isinstance(value, list), f"{label}: expected a list")
    check(allow_empty or bool(value), f"{label}: cannot be empty")
    for item in value:
        relative_file(item)
    check(len(value) == len(set(value)), f"{label}: duplicate paths")


def digest(value: object) -> str:
    """Tạo SHA-256 ổn định từ JSON để định danh run và fingerprint cấu hình."""
    encoded = json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def source_tree_digest(root: Path) -> str:
    """Hash Python source paths and bytes so shared-module changes invalidate resume."""
    checksum = hashlib.sha256()
    for source in sorted(root.rglob("*.py"), key=lambda path: path.relative_to(root).as_posix()):
        relative = source.relative_to(root).as_posix().encode("utf-8")
        checksum.update(len(relative).to_bytes(4, "big"))
        checksum.update(relative)
        content = source.read_bytes()
        checksum.update(len(content).to_bytes(8, "big"))
        checksum.update(content)
    return checksum.hexdigest()


def unique_object(pairs: list[tuple[str, object]]) -> dict[str, object]:
    """Dựng JSON object và từ chối key lặp thay vì âm thầm ghi đè."""
    result: dict[str, object] = {}
    for key, value in pairs:
        check(key not in result, f"Duplicate JSON key: {key}")
        result[key] = value
    return result


def parse_json(text: str, label: str) -> object:
    """Parse JSON nghiêm ngặt, đổi lỗi cú pháp/NaN thành ``P0Error`` có nhãn nguồn."""
    try:
        return json.loads(text, object_pairs_hook=unique_object,
                          parse_constant=lambda x: (_ for _ in ()).throw(P0Error(f"Invalid number: {x}")))
    except (ValueError, TypeError) as exc:
        raise P0Error(f"{label}: {exc}") from exc


def read_json(path: str | Path) -> object:
    """Đọc file UTF-8/BOM rồi parse bằng quy tắc JSON nghiêm ngặt của P0."""
    return parse_json(Path(path).read_text(encoding="utf-8-sig"), str(path))


def demo_config() -> P0Config:
    """Trả về config synthetic nhỏ chỉ để kiểm tra luồng P0, không phải data thật."""
    return {
        "schema_version": VERSION, "study_id": "p0_demo", "data_kind": "synthetic",
        "agent": {"name": "mock-agent", "model": "none", "prompt_version": "v1"},
        "budget": {"timeout_seconds": 60, "max_tokens": 2000},
        "seeds": [11, 22, 33],
        "tasks": [{
            "task_id": "task_001", "repo_id": "demo_repo", "repo_path": ".",
            "base_commit": "DEMO_ONLY", "environment_id": "demo-no-execution",
            "prompt": "Fix the addition bug and preserve existing behavior.",
            "task_test_command": ["python", "-m", "pytest", "tests/test_calc.py"],
            "full_test_command": ["python", "-m", "pytest", "tests"],
            "reference_footprint_id": "narrow",
            "footprints": [
                {"footprint_id": "narrow", "allowed_write_paths": ["src/calc.py"],
                 "rationale": "Synthetic example; feasibility has NOT been established."},
                {"footprint_id": "wide", "allowed_write_paths": ["src/calc.py", "src/helpers.py"],
                 "rationale": "Synthetic example; feasibility has NOT been established."},
            ],
        }],
    }


def validate_swe_smith_source(source: object) -> SWEsmithSource:
    """Xác thực metadata SWE-smith; không nhận hay lưu nội dung patch tạo bug."""
    keys = {"kind", "dataset", "dataset_revision", "split", "instance_id", "repo", "image_name",
            "fail_to_pass", "pass_to_pass", "bug_patch_paths"}
    fields(source, keys, "swe_smith source")
    source = cast(SWEsmithSource, source)
    check(source["kind"] == "swe_smith", "Unsupported task source kind")
    for key in ("dataset", "dataset_revision", "split", "instance_id", "repo", "image_name"):
        check(nonempty(source[key]), f"swe_smith source.{key} must be a nonempty string")
    for key, allow_empty in (("fail_to_pass", False), ("pass_to_pass", True), ("bug_patch_paths", False)):
        values = source[key]
        check(isinstance(values, list) and (allow_empty or bool(values)) and all(nonempty(value) for value in values),
              f"swe_smith source.{key} must be a {'possibly empty' if allow_empty else 'nonempty'} string list")
        check(len(values) == len(set(values)), f"swe_smith source.{key} has duplicates")
    file_list(source["bug_patch_paths"], "swe_smith source.bug_patch_paths")
    return source


def validate_config(config: object, require_footprint_ladder: bool = True) -> P0Config:
    """Xác thực config P0; run thật yêu cầu ladder, adapter đơn lẻ thì không."""
    fields(config, {"schema_version", "study_id", "data_kind", "agent", "budget", "seeds", "tasks"}, "config")
    config = cast(P0Config, config)
    check(type(config["schema_version"]) is int and config["schema_version"] == VERSION,
          "Unsupported schema_version")
    check(nonempty(config["study_id"]), "study_id is required")
    check(config["data_kind"] in ("synthetic", "real"), "data_kind must be synthetic or real")
    fields(config["agent"], {"name", "model", "prompt_version"}, "agent")
    check(all(nonempty(v) for v in config["agent"].values()), "Agent fields cannot be empty")
    fields(config["budget"], {"timeout_seconds", "max_tokens"}, "budget")
    check(all(integer(v, 1) for v in config["budget"].values()), "Budgets must be positive integers")
    seeds = config["seeds"]
    check(isinstance(seeds, list) and seeds and all(integer(s) for s in seeds),
          "seeds must be a nonempty list of nonnegative integers")
    check(len(seeds) == len(set(seeds)), "Duplicate seeds")
    check(isinstance(config["tasks"], list) and config["tasks"], "tasks cannot be empty")
    seen_tasks: set[str] = set()
    repos: dict[str, str] = {}
    common_task_keys = {"task_id", "repo_id", "prompt", "reference_footprint_id", "footprints"}
    local_task_keys = common_task_keys | {"repo_path", "base_commit", "environment_id",
                                          "task_test_command", "full_test_command"}
    swe_smith_task_keys = common_task_keys | {"source"}
    for task in config["tasks"]:
        check(isinstance(task, dict), "task: expected an object")
        is_swe_smith = "source" in task
        fields(task, swe_smith_task_keys if is_swe_smith else local_task_keys, "task")
        for key in common_task_keys - {"footprints"}:
            check(nonempty(task[key]), f"task.{key} must be a nonempty string")
        check(task["task_id"] not in seen_tasks, f"Duplicate task_id: {task['task_id']}")
        seen_tasks.add(task["task_id"])
        if is_swe_smith:
            source = validate_swe_smith_source(task["source"])
            check(task["task_id"] == source["instance_id"],
                  "A SWE-smith task_id must equal source.instance_id")
            check(task["repo_id"] == source["repo"], "A SWE-smith repo_id must equal source.repo")
            locator = f"{source['dataset']}@{source['dataset_revision']}/{source['split']}/{source['repo']}"
            if config["data_kind"] == "real":
                check(config["agent"]["model"] != "none", "Replace demo model placeholders before running real data")
        else:
            for key in ("repo_path", "base_commit", "environment_id"):
                check(nonempty(task[key]), f"task.{key} must be a nonempty string")
            for key in ("task_test_command", "full_test_command"):
                check(isinstance(task[key], list) and task[key] and all(nonempty(x) for x in task[key]),
                      f"{key}: use an argument list, not a shell command string")
            if config["data_kind"] == "real":
                check(re.fullmatch(r"[0-9a-fA-F]{40}|[0-9a-fA-F]{64}", task["base_commit"]) is not None,
                      f"{task['task_id']}: real local_git data requires a full Git commit hash")
                check(Path(task["repo_path"]).is_absolute(), "Real local_git repo_path must be absolute")
                check(task["base_commit"] != "DEMO_ONLY" and config["agent"]["model"] != "none",
                      "Replace demo placeholders before running real data")
            locator = task["repo_path"]
        check(task["repo_id"] not in repos or repos[task["repo_id"]] == locator,
              "The same repo_id must identify one source location")
        repos[task["repo_id"]] = locator
        footprints = task["footprints"]
        check(isinstance(footprints, list) and len(footprints) >= 2,
              f"{task['task_id']}: at least two candidate footprints are needed")
        seen_ids, seen_sets = set(), set()
        for footprint in footprints:
            fields(footprint, {"footprint_id", "allowed_write_paths", "rationale"}, "footprint")
            check(nonempty(footprint["footprint_id"]) and nonempty(footprint["rationale"]),
                  "footprint_id and rationale are required")
            check(footprint["footprint_id"] not in seen_ids, "Duplicate footprint_id within a task")
            seen_ids.add(footprint["footprint_id"])
            file_list(footprint["allowed_write_paths"], "allowed_write_paths")
            paths = frozenset(footprint["allowed_write_paths"])
            check(paths not in seen_sets, "Two footprints within a task cannot have identical file sets")
            seen_sets.add(paths)
        # P0 varies one treatment: the available write scope.  Disjoint alternatives
        # would also change *which* code may be touched, so they cannot test whether
        # success changes as the footprint grows.  Require a strict ladder F1 ⊂ F2 ...
        # and retain the actual paths separately for the realised-size analysis.
        if require_footprint_ladder:
            ordered_sets = sorted(seen_sets, key=lambda paths: len(paths))
            check(all(smaller < larger for smaller, larger in zip(ordered_sets, ordered_sets[1:])),
                  f"{task['task_id']}: P0 footprints must form a strictly nested size ladder")
        check(task["reference_footprint_id"] in seen_ids, "reference_footprint_id does not exist")
    return config


def validate_run_request(request: object) -> RunRequest:
    """Xác thực JSON request mà runner gửi qua stdin cho execution adapter."""
    fields(request, {"run_id", "seed", "task", "footprint", "agent", "budget", "data_kind"}, "request")
    request = cast(RunRequest, request)
    validate_config({"schema_version": VERSION, "study_id": "adapter_request",
                     "data_kind": request["data_kind"], "agent": request["agent"],
                     "budget": request["budget"], "seeds": [request["seed"]],
                     "tasks": [request["task"]]}, require_footprint_ladder=False)
    check(request["footprint"] in request["task"]["footprints"],
          "Requested footprint is not in task")
    check(nonempty(request["run_id"]), "run_id is required")
    return request


def run_plan(config: P0Config) -> list[RunRequest]:
    """Khai triển ``task × footprint × seed`` và xáo thứ tự ổn định cho resume."""
    jobs: list[RunRequest] = []
    for task in config["tasks"]:
        for footprint in task["footprints"]:
            for seed in config["seeds"]:
                run_id = digest([config["study_id"], task["task_id"], footprint["footprint_id"], seed])
                jobs.append({"run_id": run_id, "seed": seed, "task": task, "footprint": footprint,
                             "agent": config["agent"], "budget": config["budget"],
                             "data_kind": config["data_kind"]})
    # Stable randomization: a resumed study retains the same order and identities.
    random.Random(digest(config)).shuffle(jobs)
    return jobs


def observation(status: ObservationStatus, paths: list[str] | None = None,
                task_pass: bool | None = None, suite_pass: bool | None = None,
                error: str | None = None) -> Observation:
    """Tạo observation chuẩn với artifact rỗng cho mock, adapter lỗi hoặc timeout."""
    artifacts: ArtifactPaths = {"patch_path": None, "log_path": None, "test_report_path": None}
    return {"status": status, "actual_write_paths": paths, "task_test_passed": task_pass,
            "full_suite_passed": suite_pass, "tokens_used": None, "tool_calls": None,
            "artifacts": artifacts, "error": error}


def validate_observation(obs: object) -> Observation:
    """Kiểm tra response adapter đủ field, đúng status và hợp lệ theo từng trạng thái."""
    fields(obs, OBS_KEYS, "observation")
    obs = cast(Observation, obs)
    check(isinstance(obs["status"], str) and obs["status"] in STATUSES, "Unknown observation status")
    for key in ("task_test_passed", "full_suite_passed"):
        check(obs[key] is None or type(obs[key]) is bool, f"{key} must be true, false, or null")
    if obs["actual_write_paths"] is not None:
        file_list(obs["actual_write_paths"], "actual_write_paths", allow_empty=True)
    if obs["status"] == "completed":
        check(obs["actual_write_paths"] is not None
              and type(obs["task_test_passed"]) is bool and type(obs["full_suite_passed"]) is bool,
              "completed requires actual_write_paths and both boolean test outcomes")
    for key in ("tokens_used", "tool_calls"):
        check(obs[key] is None or integer(obs[key]), f"{key} must be a nonnegative integer or null")
    fields(obs["artifacts"], ARTIFACT_KEYS, "artifacts")
    check(all(v is None or nonempty(v) for v in obs["artifacts"].values()), "Invalid artifact path")
    check(obs["error"] is None or nonempty(obs["error"]), "error must be a string or null")
    return obs


def assess(obs: Observation, allowed: list[str], max_tokens: int) -> Assessment:
    """Phân loại observation thành task success/failure hay invalid cho thống kê P0."""
    validate_observation(obs)
    actual = obs["actual_write_paths"]
    compliant = None if actual is None else set(actual).issubset(set(allowed))
    status = obs["status"]
    if compliant is False:
        status = "footprint_violation"
    elif obs["tokens_used"] is not None and obs["tokens_used"] > max_tokens:
        status = "budget_exceeded"
    valid = status in ("completed", "timeout") and compliant is True
    success = (status == "completed" and obs["task_test_passed"] is True
               and obs["full_suite_passed"] is True) if valid else None
    return {"status": status, "footprint_compliant": compliant,
            "valid_for_analysis": valid, "task_success": success}


def mock_agent(request: RunRequest) -> Observation:
    """Sinh outcome synthetic có tính xác định để test plumbing mà không gọi agent."""
    """Deterministic synthetic cases; probabilities have no scientific meaning."""
    rng = random.Random(request["run_id"])
    allowed = request["footprint"]["allowed_write_paths"]
    paths = [allowed[0]]
    case = rng.randrange(10)
    if case == 0:
        result = observation("environment_error", error="MOCK: dependency setup failed")
    elif case == 1:
        result = observation("timeout", paths=paths, error="MOCK: agent budget expired")
    elif case == 2:
        outside = "__p0_outside_footprint__.txt"
        while outside in allowed:
            outside = "_" + outside
        result = observation("completed", paths=paths + [outside], task_pass=True, suite_pass=True)
    elif case == 3:
        result = observation("agent_error", error="MOCK: agent stopped unexpectedly")
    else:
        result = observation("completed", paths=paths, task_pass=case != 4, suite_pass=case not in (4, 5))
    result["tokens_used"] = rng.randint(0, request["budget"]["max_tokens"])
    result["tool_calls"] = rng.randint(0, 10)
    return result


def external_agent(request: RunRequest, adapter: Path, timeout_seconds: int) -> Observation:
    """Gọi adapter subprocess một lần và đổi mọi lỗi hạ tầng thành observation chuẩn."""
    try:
        process = subprocess.run(
            [sys.executable, str(adapter)], input=json.dumps(request, ensure_ascii=False),
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=timeout_seconds, shell=False,
        )
    except subprocess.TimeoutExpired:
        return observation("agent_error", error="Adapter deadline expired; no valid task observation. "
                           "The adapter must manage and clean up its child processes.")
    except OSError as exc:
        return observation("agent_error", error=f"Cannot start adapter: {exc}")
    if process.returncode:
        # Do not copy stderr: it can contain credentials or task source material.
        return observation("agent_error", error=f"Adapter exited with code {process.returncode}; "
                           "the adapter should persist diagnostics in its own log.")
    try:
        return validate_observation(parse_json(process.stdout, "adapter stdout"))
    except P0Error as exc:
        return observation("agent_error", error=f"Invalid adapter observation: {exc}")


def read_records(path: str | Path) -> list[ResultRecord]:
    """Đọc journal JSONL, xác thực từng record và chặn run trùng hoặc study bị trộn."""
    records: list[ResultRecord] = []
    seen: set[str] = set()
    identity: tuple[str, str, DataKind, Backend] | None = None
    keys = {"schema_version", "study_id", "execution_sha256", "data_kind", "backend", "run_id",
            "repo_id", "task_id", "footprint_id", "reference_footprint_id", "seed",
            "allowed_write_paths", "max_tokens", "started_at", "finished_at", "duration_seconds",
            "observation", "assessment"}
    with Path(path).open(encoding="utf-8-sig") as source:
        for line_number, line in enumerate(source, 1):
            if not line.strip():
                continue
            label = f"{path}, line {line_number}"
            try:
                row = parse_json(line, label)
                fields(row, keys, "result")
                row = cast(ResultRecord, row)
                check(type(row["schema_version"]) is int and row["schema_version"] == VERSION,
                      "Unsupported result schema")
                for key in ("study_id", "repo_id", "task_id", "footprint_id", "reference_footprint_id"):
                    check(nonempty(row[key]), f"Invalid {key}")
                check(row["data_kind"] in ("synthetic", "real"), "Invalid data_kind")
                check(row["backend"] == ("mock" if row["data_kind"] == "synthetic" else "adapter"),
                      "Backend/data_kind mismatch")
                check(integer(row["seed"]) and integer(row["max_tokens"], 1), "Invalid seed or budget")
                check(finite_number(row["duration_seconds"]), "Invalid duration_seconds")
                check(nonempty(row["execution_sha256"]) and
                      re.fullmatch(r"[0-9a-f]{64}", row["execution_sha256"]) is not None,
                      "Invalid execution fingerprint")
                start = datetime.fromisoformat(row["started_at"])
                end = datetime.fromisoformat(row["finished_at"])
                check(start.tzinfo is not None and end.tzinfo is not None and end >= start,
                      "Invalid result timestamps")
                file_list(row["allowed_write_paths"], "allowed_write_paths")
                expected_id = digest([row["study_id"], row["task_id"], row["footprint_id"], row["seed"]])
                check(row["run_id"] == expected_id, "run_id does not match task/footprint/seed")
                check(row["assessment"] == assess(row["observation"], row["allowed_write_paths"], row["max_tokens"]),
                      "Stored assessment does not match the observation")
                check(row["run_id"] not in seen, "Duplicate run_id; refusing to double-count")
                current = (row["study_id"], row["execution_sha256"], row["data_kind"], row["backend"])
                check(identity is None or identity == current, "Mixed studies, configurations, or backends")
                identity = current
                seen.add(row["run_id"])
                records.append(row)
            except (ValueError, TypeError, KeyError) as exc:
                raise P0Error(f"{label}: {exc}") from exc
    return records


def emit(value: object, output: str | Path | None = None) -> None:
    """In JSON đẹp ra stdout hoặc tạo một file output mới, không ghi đè file cũ."""
    text = json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    if output:
        target_path = Path(output)
        target_path.parent.mkdir(parents=True, exist_ok=True)
        with target_path.open("x", encoding="utf-8", newline="\n") as target:
            target.write(text)
    else:
        print(text, end="")


def run_study(args: argparse.Namespace) -> None:
    """Chạy toàn bộ plan, append từng record bền vững vào JSONL và hỗ trợ resume."""
    config = validate_config(demo_config() if args.demo else read_json(args.config))
    backend: Backend = "mock" if args.mock else "adapter"
    check(config["data_kind"] == ("synthetic" if args.mock else "real"),
          "--mock requires synthetic data; --adapter requires real data. Do not relabel mock results.")
    adapter = None if args.mock else Path(args.adapter).resolve()
    if adapter:
        check(adapter.is_file() and adapter.suffix.lower() == ".py", "Adapter must be an existing .py file")
        check(integer(args.adapter_timeout, 1) and args.adapter_timeout > config["budget"]["timeout_seconds"],
              "--adapter-timeout must exceed the agent timeout to allow setup and evaluation")
    # The bundled adapter's environment/driver mapping is part of the experiment.
    # Hash the file without recording its potentially sensitive environment values.
    adapter_config_path = os.environ.get("P0_ADAPTER_CONFIG") if adapter else None
    adapter_config_sha = (hashlib.sha256(Path(adapter_config_path).read_bytes()).hexdigest()
                          if adapter_config_path else None)
    continue_on_invalid = bool(getattr(args, "continue_on_invalid", False))
    execution_sha = digest({"config": config, "backend": backend,
                            "runner_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
                            "pilot_source_sha256": source_tree_digest(Path(__file__).parent)
                            if adapter else None,
                            "adapter_sha256": hashlib.sha256(adapter.read_bytes()).hexdigest() if adapter else None,
                            "adapter_timeout": args.adapter_timeout if adapter else None,
                            "adapter_config_sha256": adapter_config_sha,
                            "continue_on_invalid": continue_on_invalid})
    jobs = run_plan(config)
    expected = {job["run_id"]: job for job in jobs}
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    previous: list[ResultRecord] = []
    if output.exists():
        check(args.resume, f"{output} already exists; use --resume or choose a new output path")
        previous = read_records(output)
        for row in previous:
            check(row["execution_sha256"] == execution_sha, "Cannot resume: config, runner, or adapter changed")
            check(row["run_id"] in expected, "Cannot resume: results contain an unplanned run")
            job = expected[row["run_id"]]
            check(row["repo_id"] == job["task"]["repo_id"]
                  and row["reference_footprint_id"] == job["task"]["reference_footprint_id"]
                  and row["allowed_write_paths"] == job["footprint"]["allowed_write_paths"]
                  and row["max_tokens"] == config["budget"]["max_tokens"], "Resume metadata mismatch")
        check(args.mock or continue_on_invalid
              or all(row["assessment"]["valid_for_analysis"] for row in previous),
              "Cannot resume past an invalid run by default; fix the cause and choose a new output path")
        # Reject even a valid JSON final row without a newline; appending would join two records.
        if output.stat().st_size:
            with output.open("rb") as existing:
                existing.seek(-1, os.SEEK_END)
                check(existing.read(1) == b"\n", "Results must end with a newline before resuming")
    done = {row["run_id"] for row in previous}
    if args.mock:   
        print("SYNTHETIC DEMO: no agent, repository, or tests are executed.", file=sys.stderr)
    added = 0
    stop_reason: str | None = None
    with output.open("a" if output.exists() else "x", encoding="utf-8", newline="\n") as journal:
        for job in jobs:
            if job["run_id"] in done:
                continue
            started = datetime.now(timezone.utc).isoformat()
            before = time.monotonic()
            obs = mock_agent(job) if args.mock else external_agent(job, adapter, args.adapter_timeout)
            assessment = assess(obs, job["footprint"]["allowed_write_paths"], config["budget"]["max_tokens"])
            row: ResultRecord = {"schema_version": VERSION, "study_id": config["study_id"],
                   "execution_sha256": execution_sha, "data_kind": config["data_kind"], "backend": backend,
                   "run_id": job["run_id"], "repo_id": job["task"]["repo_id"],
                   "task_id": job["task"]["task_id"], "footprint_id": job["footprint"]["footprint_id"],
                   "reference_footprint_id": job["task"]["reference_footprint_id"], "seed": job["seed"],
                   "allowed_write_paths": job["footprint"]["allowed_write_paths"],
                   "max_tokens": config["budget"]["max_tokens"], "started_at": started,
                   "finished_at": datetime.now(timezone.utc).isoformat(),
                   "duration_seconds": round(time.monotonic() - before, 6),
                   "observation": obs, "assessment": assessment}
            journal.write(json.dumps(row, ensure_ascii=False, allow_nan=False) + "\n")
            journal.flush()
            os.fsync(journal.fileno())
            added += 1
            print(f"[{len(done) + added}/{len(jobs)}] {row['task_id']} / {row['footprint_id']} / "
                  f"seed={row['seed']}: {assessment['status']}", file=sys.stderr)
            if not args.mock and not assessment["valid_for_analysis"] and not continue_on_invalid:
                stop_reason = (f"Stopped after invalid run {row['run_id']} "
                               f"({assessment['status']}): {obs['error'] or 'no error detail'}")
                break
    emit({"output": str(output.resolve()), "data_kind": config["data_kind"], "planned_runs": len(jobs),
          "previous_runs": len(done), "new_runs": added,
          "stopped_early": stop_reason is not None,
          "note": ("Stopped at the first invalid run; fix its cause and use a new output path."
                   if stop_reason else
                   "Resume skips every recorded run, including errors. No automatic retries.")})
    if stop_reason:
        raise P0Error(stop_reason)


def summarize(path: str | Path) -> dict[str, object]:
    """Báo cáo success theo footprint cấp phát và footprint thực tế, ghép theo seed."""
    rows = read_records(path)
    check(rows, "No observations to summarize")
    groups = defaultdict(list)
    by_task = defaultdict(dict)
    references = {}
    footprint_sets: dict[tuple[str, str], dict[str, frozenset[str]]] = defaultdict(dict)
    for row in rows:
        task_key = (row["repo_id"], row["task_id"])
        reference = row["reference_footprint_id"]
        check(task_key not in references or references[task_key] == reference,
              "Inconsistent reference footprint within a task")
        references[task_key] = reference
        groups[(*task_key, row["footprint_id"])].append(row)
        by_task[task_key].setdefault(row["footprint_id"], {})[row["seed"]] = row
        paths = frozenset(row["allowed_write_paths"])
        known_paths = footprint_sets[task_key].get(row["footprint_id"])
        check(known_paths is None or known_paths == paths,
              "Inconsistent allowed files within a footprint")
        footprint_sets[task_key][row["footprint_id"]] = paths
    summaries = []
    for (repo_id, task_id, footprint_id), observations in sorted(groups.items()):
        valid = [r for r in observations if r["assessment"]["valid_for_analysis"]]
        successes = sum(r["assessment"]["task_success"] is True for r in valid)
        realized_counts = [len(cast(list[str], r["observation"]["actual_write_paths"])) for r in valid]
        summaries.append({"repo_id": repo_id, "task_id": task_id, "footprint_id": footprint_id,
                          "allocated_file_count": len(observations[0]["allowed_write_paths"]),
                          "realized_file_count_min": min(realized_counts) if realized_counts else None,
                          "realized_file_count_max": max(realized_counts) if realized_counts else None,
                          "realized_file_count_mean": sum(realized_counts) / len(realized_counts)
                                                      if realized_counts else None,
                          "recorded_runs": len(observations), "valid_runs": len(valid),
                          "invalid_runs": len(observations) - len(valid), "successes": successes,
                          "success_rate": successes / len(valid) if valid else None,
                          "status_counts": dict(Counter(r["assessment"]["status"] for r in observations))})
    pairs = []
    for task_key, footprints in sorted(by_task.items()):
        ordered = sorted(footprint_sets[task_key].items(), key=lambda item: len(item[1]))
        check(all(smaller[1] < larger[1] for smaller, larger in zip(ordered, ordered[1:])),
              f"{task_key[1]}: recorded footprints are not a strict nested size ladder")
        reference_id = references[task_key]
        reference = footprints.get(reference_id, {})
        for alternative_id, alternative in sorted(footprints.items()):
            if alternative_id == reference_id:
                continue
            shared = sorted(set(reference) & set(alternative))
            seeds = [s for s in shared if reference[s]["assessment"]["valid_for_analysis"]
                     and alternative[s]["assessment"]["valid_for_analysis"]]
            delta = sum(int(alternative[s]["assessment"]["task_success"])
                        - int(reference[s]["assessment"]["task_success"]) for s in seeds)
            reference_paths = footprint_sets[task_key][reference_id]
            alternative_paths = footprint_sets[task_key][alternative_id]
            smaller_id, larger_id = ((reference_id, alternative_id)
                                     if len(reference_paths) < len(alternative_paths)
                                     else (alternative_id, reference_id))
            smaller, larger = footprints[smaller_id], footprints[larger_id]
            larger_success_only = sum(
                larger[seed]["assessment"]["task_success"] is True
                and smaller[seed]["assessment"]["task_success"] is False for seed in seeds)
            smaller_success_only = sum(
                smaller[seed]["assessment"]["task_success"] is True
                and larger[seed]["assessment"]["task_success"] is False for seed in seeds)
            paired_realized_counts = {
                footprint_id: [len(cast(list[str], footprints[footprint_id][seed]["observation"]["actual_write_paths"]))
                               for seed in seeds]
                for footprint_id in (smaller_id, larger_id)
            }
            pairs.append({"repo_id": task_key[0], "task_id": task_key[1],
                          "reference_footprint_id": reference_id, "alternative_footprint_id": alternative_id,
                          "smaller_footprint_id": smaller_id, "larger_footprint_id": larger_id,
                          "smaller_allocated_file_count": len(footprint_sets[task_key][smaller_id]),
                          "larger_allocated_file_count": len(footprint_sets[task_key][larger_id]),
                          "valid_paired_runs": len(seeds), "paired_seeds": seeds,
                          "unpaired_or_invalid_seeds": sorted((set(reference) | set(alternative)) - set(seeds)),
                          "success_difference_percentage_points": 100 * delta / len(seeds) if seeds else None,
                          "larger_scope_success_gain_count": larger_success_only,
                          "smaller_scope_success_gain_count": smaller_success_only,
                          "larger_scope_success_difference_percentage_points": (
                              100 * (larger_success_only - smaller_success_only) / len(seeds) if seeds else None),
                          "smaller_realized_file_count_mean": (
                              sum(paired_realized_counts[smaller_id]) / len(seeds) if seeds else None),
                          "larger_realized_file_count_mean": (
                              sum(paired_realized_counts[larger_id]) / len(seeds) if seeds else None)})
    return {"study_id": rows[0]["study_id"], "data_kind": rows[0]["data_kind"],
            "recorded_runs": len(rows), "groups": summaries, "paired_by_task": pairs,
            "interpretation": "SYNTHETIC: plumbing check only; no evidence for P0." if rows[0]["data_kind"] == "synthetic"
            else "Review paired larger-vs-smaller footprint evidence manually; no automatic claim that progress invariance holds.",
            "limitations": ["Recorded runs may be a partial study; compare with the planned configuration.",
                            "Invalid runs are excluded from rates and reported separately; missingness can bias comparisons.",
                            "No cross-repository inference, confidence intervals, or equivalence tests are implemented.",
                            "A recurring larger-scope success advantage is evidence against Assumption 3.1, not an automatic decision.",
                            "Candidate feasibility, held-out splits, and real adapter isolation require independent validation."]}


def main(argv: Sequence[str] | None = None) -> int:
    """Điểm vào CLI cho sample, validate, run và summarize."""
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    sample = commands.add_parser("sample", help="Print or save a synthetic example config")
    sample.add_argument("--output", help="Write a new JSON file; existing files are never overwritten")
    validate = commands.add_parser("validate", help="Validate the JSON input contract")
    validate.add_argument("--config", required=True)
    run = commands.add_parser("run", help="Run a synthetic demo or an explicitly supplied real adapter")
    source = run.add_mutually_exclusive_group(required=True)
    source.add_argument("--config")
    source.add_argument("--demo", action="store_true")
    backend = run.add_mutually_exclusive_group(required=True)
    backend.add_argument("--mock", action="store_true")
    backend.add_argument("--adapter", help="Python adapter script implementing the documented contract")
    run.add_argument("--adapter-timeout", type=int, default=600, help="Infrastructure deadline in seconds")
    run.add_argument("--output", required=True, help="Incremental JSONL results journal")
    run.add_argument("--resume", action="store_true", help="Skip already recorded runs with identical configuration/code")
    run.add_argument("--continue-on-invalid", action="store_true",
                     help="Keep running after invalid/infrastructure observations (default: stop after the first)")
    summary = commands.add_parser("summarize", help="Report descriptive rates and within-task paired differences")
    summary.add_argument("--input", required=True)
    summary.add_argument("--output", help="Save summary as a new JSON file instead of printing it")
    args = parser.parse_args(argv)
    try:
        if args.command == "sample":
            emit(demo_config(), args.output)
        elif args.command == "validate":
            config = validate_config(read_json(args.config))
            emit({"valid": True, "study_id": config["study_id"], "data_kind": config["data_kind"],
                  "tasks": len(config["tasks"]), "planned_runs": len(run_plan(config))})
        elif args.command == "run":
            run_study(args)
        else:
            emit(summarize(args.input), args.output)
    except (P0Error, OSError) as exc:
        print(f"P0 error: {exc}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("Interrupted. Completed rows are saved; use --resume with the same configuration.", file=sys.stderr)
        return 130
    return 0


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8")
    raise SystemExit(main())
