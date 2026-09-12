#!/usr/bin/env python3
"""Docker-backed Pilot P0 adapter for local SWE-smith Parquet exports.

With no arguments, this program reads one P0 ``source.kind='swe_smith'`` request
from stdin and writes exactly one observation to stdout.  Configuration is read
from ``P0_ADAPTER_CONFIG``.  ``sample`` writes a documented configuration
template.

Every stage uses a fresh, network-disabled Docker container.  The adapter checks
out the parent of ``refs/remotes/origin/<instance_id>``: SWE-smith records the
synthetic ``Bug Patch`` there, while the branch tip removes FAIL_TO_PASS tests.
It verifies those commit subjects, verifies the local Parquet checksum and binds
all task metadata back to the selected dataset row before calling the agent.

The agent driver runs on the host and receives a text snapshot plus the same read
context for every footprint.  The adapter supports a fixed, registered number
of repair attempts and feeds bounded FAIL_TO_PASS output to attempts after the
first.  Only this adapter applies validated edits inside
ephemeral containers.  FAIL_TO_PASS and PASS_TO_PASS run independently.
Docker networking is disabled, no host directory is mounted, and stale
containers with the deterministic run/stage name are removed around each command.
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import tempfile
from typing import Sequence, cast

if __package__:
    from .. import p0, swe_smith
    from ..common.edits import apply_edits, patch_text, validate_edits
    from ..common.process_runner import run_command
    from ..common.validation import AdapterError, argv, positive, require, safe_path
    from ..p0_types import (
        AdapterEnvironment,
        CommandResult,
        DriverEdit,
        DriverInput,
        DriverResponse,
        Observation,
        RunRequest,
        SWEsmithAdapterConfig,
        SWEsmithRepositoryConfig,
        SWEsmithTask,
    )
else:  # ``p0.py`` invokes adapters by file path in a separate Python process.
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from pilot import p0, swe_smith
    from pilot.common.edits import apply_edits, patch_text, validate_edits
    from pilot.common.process_runner import run_command
    from pilot.common.validation import AdapterError, argv, positive, require, safe_path
    from pilot.p0_types import (
        AdapterEnvironment,
        CommandResult,
        DriverEdit,
        DriverInput,
        DriverResponse,
        Observation,
        RunRequest,
        SWEsmithAdapterConfig,
        SWEsmithRepositoryConfig,
        SWEsmithTask,
    )


SNAPSHOT_SCRIPT = r"""
import json, pathlib, subprocess, sys
root = pathlib.Path('/testbed')
ref = sys.argv[1]
try:
    subprocess.run(['git', '-C', str(root), 'checkout', '--detach', ref],
                   check=True, stdout=subprocess.DEVNULL)
    subprocess.run(['git', '-C', str(root), 'reset', '--hard'],
                   check=True, stdout=subprocess.DEVNULL)
    subprocess.run(['git', '-C', str(root), 'clean', '-ffdqx'],
                   check=True, stdout=subprocess.DEVNULL)
    commit = subprocess.check_output(
        ['git', '-C', str(root), 'rev-parse', 'HEAD'], text=True).strip()
    subject = subprocess.check_output(
        ['git', '-C', str(root), 'show', '-s', '--format=%s', 'HEAD'], text=True).strip()
    if not ref.endswith('^'):
        raise RuntimeError('Bug Patch ref must be the parent of the instance branch tip')
    tip_subject = subprocess.check_output(
        ['git', '-C', str(root), 'show', '-s', '--format=%s', ref[:-1]], text=True).strip()
    files, binary_files, total = {}, [], 0
    for candidate in sorted(root.rglob('*')):
        relative = candidate.relative_to(root)
        if '.git' in relative.parts or candidate.is_dir():
            continue
        # Never follow or materialize repository symlinks. A symlink registered
        # as context is rejected later by the host-side missing-context check.
        if candidate.is_symlink():
            continue
        if not candidate.is_file():
            raise RuntimeError(f'unsupported source entry: {relative.as_posix()}')
        data = candidate.read_bytes()
        total += len(data)
        name = relative.as_posix()
        try:
            files[name] = data.decode('utf-8')
        except UnicodeDecodeError:
            binary_files.append(name)
    json.dump({'commit': commit, 'subject': subject, 'tip_subject': tip_subject,
               'files': files, 'binary_files': binary_files, 'total_bytes': total}, sys.stdout)
except Exception as exc:
    print(f'snapshot setup failed: {type(exc).__name__}: {exc}', file=sys.stderr)
    raise SystemExit(70)
"""


TEST_SCRIPT = r"""
import json, pathlib, subprocess, sys
root = pathlib.Path('/testbed')
ref = sys.argv[1]
try:
    payload = json.load(sys.stdin)
    command, tests, edits = payload['command'], payload['tests'], payload['edits']
    subprocess.run(['git', '-C', str(root), 'checkout', '--detach', ref],
                   check=True, stdout=subprocess.DEVNULL)
    subprocess.run(['git', '-C', str(root), 'reset', '--hard'],
                   check=True, stdout=subprocess.DEVNULL)
    subprocess.run(['git', '-C', str(root), 'clean', '-ffdqx'],
                   check=True, stdout=subprocess.DEVNULL)
    for edit in edits:
        target = root.joinpath(*edit['path'].split('/'))
        if target.is_symlink() or not target.resolve().is_relative_to(root.resolve()):
            raise RuntimeError(f'unsafe edit target: {edit["path"]}')
        if edit['content'] is None:
            target.unlink()
        else:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(edit['content'], encoding='utf-8', newline='')
    completed = subprocess.run(command + tests, cwd=root)
except Exception as exc:
    print(f'evaluation setup failed: {type(exc).__name__}: {exc}', file=sys.stderr)
    raise SystemExit(70)
raise SystemExit(completed.returncode)
"""


def sample_config() -> SWEsmithAdapterConfig:
    """Return a configuration template for one local SWE-smith Parquet export."""
    return {
        "schema_version": 1,
        "artifacts_root": str((Path.cwd() / "results" / "swe_smith_p0_artifacts").resolve()),
        "dataset_path": str((Path.cwd() / "data" / "swe-smith-py" /
                             "train-00000-of-00011.parquet").resolve()),
        "dataset_sha256": "REPLACE_WITH_GET_FILE_HASH_SHA256_LOWERCASE",
        "docker_command": ["docker"],
        "driver_command": [sys.executable, "/absolute/path/to/drivers/ollama.py"],
        "docker_setup_timeout_seconds": 60,
        "test_timeout_seconds": 120,
        "max_repair_attempts": 1,
        "max_snapshot_bytes": 33554432,
        "max_driver_output_bytes": 16777216,
        "allowed_image_prefixes": ["swebench/swesmith.x86_64."],
        "context_paths": {
            "cknd__stackprinter.219fcc52.func_basic__em6pyfo8": [
                "stackprinter/__init__.py", "stackprinter/formatting.py",
                "stackprinter/frame_formatting.py", "stackprinter/source_inspection.py",
                "tests/conftest.py", "tests/source.py", "tests/test_formatting.py",
                "tests/test_frame_inspection.py", "tests/test_source_inspection.py",
                "tests/test_utils.py",
            ]
        },
        "repositories": {
            "swesmith/cknd__stackprinter.219fcc52": {
                "test_command": ["/opt/miniconda3/envs/testbed/bin/python", "-m", "pytest",
                                 "-q", "--tb=short"],
                # Pytest codes 1..5 are completed test-runner outcomes. A patch
                # may itself cause collection, usage, or internal test errors.
                "test_failure_exit_codes": [1, 2, 3, 4, 5],
            }
        },
    }


def validate_config(config: object, base_directory: Path) -> SWEsmithAdapterConfig:
    """Validate adapter settings and resolve local paths relative to the config file."""
    require(isinstance(config, dict), "SWE-smith adapter config must be an object")
    required = set(sample_config())
    require(set(config) == required,
                       f"SWE-smith adapter config fields must be {sorted(required)}")
    config = cast(SWEsmithAdapterConfig, config)
    require(type(config["schema_version"]) is int and config["schema_version"] == 1,
                       "Unsupported SWE-smith adapter schema_version")
    for key in ("docker_command", "driver_command"):
        argv(config[key], key)
    for key in ("docker_setup_timeout_seconds", "test_timeout_seconds"):
        positive(config[key], key)
    require(type(config["max_repair_attempts"]) is int
                       and 1 <= config["max_repair_attempts"] <= 5,
                       "max_repair_attempts must be an integer between 1 and 5")
    for key in ("max_snapshot_bytes", "max_driver_output_bytes"):
        require(type(config[key]) is int and config[key] > 0,
                           f"{key} must be a positive integer")
    root = Path(config["artifacts_root"])
    dataset = Path(config["dataset_path"])
    driver_command = list(config["driver_command"])
    # A tracked adapter config should be portable between clones. Resolve a
    # relative Python driver path from the config directory, not from the
    # per-run artifact directory used as the driver's working directory.
    if len(driver_command) >= 2 and driver_command[1].lower().endswith(".py"):
        driver_script = Path(driver_command[1])
        if not driver_script.is_absolute():
            driver_command[1] = str((base_directory / driver_script).resolve())
    config = cast(SWEsmithAdapterConfig, dict(
        config,
        artifacts_root=str((base_directory / root).resolve()),
        dataset_path=str((base_directory / dataset).resolve()),
        driver_command=driver_command,
    ))
    require(Path(config["dataset_path"]).is_file(), "dataset_path must be an existing file")
    require(re.fullmatch(r"[0-9a-f]{64}", config["dataset_sha256"]) is not None,
                       "dataset_sha256 must be a lowercase SHA-256 digest")
    prefixes = config["allowed_image_prefixes"]
    require(isinstance(prefixes, list) and prefixes and
                       all(isinstance(item, str) and item and not item.startswith("-")
                           and not any(char.isspace() for char in item) for item in prefixes),
                       "allowed_image_prefixes must be a nonempty string list")
    contexts = config["context_paths"]
    require(isinstance(contexts, dict) and contexts,
                       "context_paths must map instance IDs to explicit path lists")
    for instance_id, paths in contexts.items():
        require(isinstance(instance_id, str) and instance_id
                           and isinstance(paths, list) and paths,
                           "Each context_paths entry must be a nonempty path list")
        require(len(paths) == len(set(paths)),
                           f"context_paths[{instance_id}] contains duplicate paths")
        for path in paths:
            safe_path(path)
    repositories = config["repositories"]
    require(isinstance(repositories, dict) and repositories,
                       "repositories must be a nonempty object")
    for repo, settings in repositories.items():
        require(isinstance(repo, str) and repo and isinstance(settings, dict)
                           and set(settings) == {"test_command", "test_failure_exit_codes"},
                           f"Invalid repository test settings for {repo}")
        typed = cast(SWEsmithRepositoryConfig, settings)
        argv(typed["test_command"], f"repositories[{repo}].test_command")
        failures = typed["test_failure_exit_codes"]
        require(isinstance(failures, list) and failures and
                           all(type(code) is int and 1 <= code <= 124 for code in failures)
                           and len(failures) == len(set(failures)),
                           f"repositories[{repo}].test_failure_exit_codes must contain unique 1..124 codes")
    return config


def sha256_file(path: Path) -> str:
    """Hash a local dataset export without reading the whole file into memory."""
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def swe_task(request: RunRequest) -> SWEsmithTask:
    """Narrow a validated P0 task to the SWE-smith source contract."""
    task = request["task"]
    require("source" in task, "adapters/swe_smith.py only accepts source.kind='swe_smith'")
    return cast(SWEsmithTask, task)


def load_bound_row(task: SWEsmithTask, config: SWEsmithAdapterConfig) -> dict[str, object]:
    """Load one row by instance_id and prove that manifest metadata came from that row."""
    source = task["source"]
    dataset_path = Path(config["dataset_path"])
    require(source["dataset_revision"] == config["dataset_sha256"],
                       "task dataset_revision does not match adapter dataset_sha256")
    require(sha256_file(dataset_path) == config["dataset_sha256"],
                       "Local SWE-smith dataset checksum does not match dataset_sha256")
    try:
        import pyarrow.parquet as parquet
    except ImportError as exc:
        raise AdapterError("SWE-smith adapter requires pyarrow") from exc
    try:
        table = parquet.read_table(
            dataset_path,
            columns=sorted(swe_smith.REQUIRED_ROW_KEYS),
            filters=[("instance_id", "=", source["instance_id"])],
        )
    except Exception as exc:
        raise AdapterError(f"Cannot read SWE-smith Parquet: {exc}") from exc
    rows = cast(list[dict[str, object]], table.to_pylist())
    require(len(rows) == 1, "dataset_path must contain exactly one matching instance_id")
    rebound, prompt = swe_smith.source_from_row(
        rows[0], source["dataset"], source["dataset_revision"], source["split"])
    require(rebound == source, "P0 task source metadata does not match its Parquet row")
    require(prompt == task["prompt"], "P0 task prompt does not match its Parquet row")
    return rows[0]


def instance_ref(instance_id: str) -> str:
    """Return the immutable checkout expression for the SWE-smith Bug Patch commit."""
    require(re.fullmatch(r"[A-Za-z0-9._-]+", instance_id) is not None,
                       "Unsupported SWE-smith instance_id syntax")
    return f"refs/remotes/origin/{instance_id}^"


def container_name(run_id: str, stage: str) -> str:
    """Build a short deterministic Docker name so interrupted runs can clean up later."""
    suffix = hashlib.sha256(f"{run_id}:{stage}".encode("utf-8")).hexdigest()[:20]
    return f"p0-swesmith-{suffix}"


def cleanup_container(name: str, config: SWEsmithAdapterConfig, artifact_dir: Path,
                      label: str, log: list[dict[str, object]]) -> None:
    """Best-effort removal for a container that may have survived an interrupted CLI call."""
    result = run_command(
        config["docker_command"] + ["rm", "-f", name], artifact_dir, os.environ.copy(),
        config["docker_setup_timeout_seconds"], artifact_dir / label)
    log.append(dict(stage=label, ignored_cleanup_exit=True, **result))


def run_container(config: SWEsmithAdapterConfig, request: RunRequest, image: str, stage: str,
                  script: str, ref: str, artifact_dir: Path, log: list[dict[str, object]],
                  timeout: int | float, input_bytes: bytes | None = None) -> CommandResult:
    """Run one isolated Docker stage and clean its deterministic container name."""
    name = container_name(request["run_id"], stage)
    cleanup_container(name, config, artifact_dir, f"{stage}-cleanup-before", log)
    command = config["docker_command"] + [
        "run", "--rm", "--pull", "never", "--network", "none", "--cap-drop", "ALL",
        "--security-opt", "no-new-privileges", "--name", name,
        "--env", f"P0_RUN_SEED={request['seed']}",
        "--env", f"PYTHONHASHSEED={request['seed'] % 4294967296}",
        "-i", image, "python", "-c", script, ref,
    ]
    try:
        result = run_command(command, artifact_dir, os.environ.copy(), timeout,
                                        artifact_dir / stage, input_bytes)
        log.append(dict(stage=stage, **result))
        return result
    finally:
        cleanup_container(name, config, artifact_dir, f"{stage}-cleanup-after", log)


def snapshot_source(config: SWEsmithAdapterConfig, request: RunRequest, image: str, ref: str,
                    artifact_dir: Path, log: list[dict[str, object]]) -> tuple[str, Path,
                                                                                 dict[str, str],
                                                                                 list[str]]:
    """Export the exact Bug Patch tree from an ephemeral container for the host driver."""
    result = run_container(config, request, image, "snapshot", SNAPSHOT_SCRIPT, ref,
                           artifact_dir, log, config["docker_setup_timeout_seconds"])
    require(not result["timed_out"] and not result["launch_error"]
                       and result["exit_code"] == 0, "Cannot materialize SWE-smith source; see logs")
    output = Path(result["stdout_path"])
    require(output.stat().st_size <= config["max_driver_output_bytes"],
                       "SWE-smith snapshot metadata exceeds max_driver_output_bytes")
    try:
        payload = p0.parse_json(output.read_text(encoding="utf-8"), "SWE-smith snapshot")
    except (p0.P0Error, UnicodeError) as exc:
        raise AdapterError(f"Invalid SWE-smith snapshot JSON: {exc}") from exc
    require(isinstance(payload, dict) and set(payload) == {
        "commit", "subject", "tip_subject", "files", "binary_files", "total_bytes"},
        "Unexpected SWE-smith snapshot fields")
    require(payload["subject"] == "Bug Patch" and payload["tip_subject"] == "Remove F2P Tests",
                       "SWE-smith instance branch does not have the expected Bug Patch/Remove F2P Tests layout")
    require(isinstance(payload["commit"], str)
                       and re.fullmatch(r"[0-9a-f]{40}", payload["commit"]) is not None,
                       "SWE-smith Bug Patch commit is not a full SHA-1")
    require(type(payload["total_bytes"]) is int
                       and 0 < payload["total_bytes"] <= config["max_snapshot_bytes"],
                       "SWE-smith repository exceeds max_snapshot_bytes")
    require(isinstance(payload["files"], dict)
                       and all(isinstance(path, str) and isinstance(content, str)
                               for path, content in payload["files"].items()),
                       "Snapshot files must map paths to UTF-8 text")
    require(isinstance(payload["binary_files"], list)
                       and all(isinstance(path, str) for path in payload["binary_files"]),
                       "Snapshot binary_files must be a string list")
    files = cast(dict[str, str], payload["files"])
    binary_files = cast(list[str], payload["binary_files"])
    seen: set[str] = set()
    snapshot = artifact_dir / "source"
    snapshot.mkdir()
    for path, content in files.items():
        safe_path(path)
        require(path.casefold() not in seen, "Case-colliding SWE-smith source paths")
        seen.add(path.casefold())
        target = snapshot.joinpath(*path.split("/"))
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8", newline="")
    for path in binary_files:
        safe_path(path)
        require(path.casefold() not in seen, "Case-colliding SWE-smith source paths")
        seen.add(path.casefold())
    return cast(str, payload["commit"]), snapshot, files, binary_files


def evaluate(config: SWEsmithAdapterConfig, request: RunRequest, image: str, ref: str,
             repository: SWEsmithRepositoryConfig, tests: list[str], edits: list[dict[str, object]],
             stage: str, artifact_dir: Path, log: list[dict[str, object]]) -> CommandResult | None:
    """Run one test set in its own exact, patched container; an empty set passes trivially."""
    if not tests:
        return None
    payload = json.dumps({"command": repository["test_command"], "tests": tests, "edits": edits},
                         ensure_ascii=False).encode("utf-8")
    return run_container(config, request, image, stage, TEST_SCRIPT, ref, artifact_dir, log,
                         config["test_timeout_seconds"], payload)


def completed_test(result: CommandResult | None, repository: SWEsmithRepositoryConfig,
                   label: str) -> bool:
    """Map configured test-runner exits to pass/fail while rejecting infrastructure exits."""
    if result is None:
        return True
    require(not result["timed_out"] and not result["launch_error"],
                       f"{label} test timed out or could not start")
    code = result["exit_code"]
    require(code == 0 or code in repository["test_failure_exit_codes"],
                       f"{label} test returned infrastructure/unsupported exit code {code}")
    return code == 0


MAX_REPAIR_FEEDBACK_CHARS = 8000


def test_feedback(result: CommandResult, limit: int = MAX_REPAIR_FEEDBACK_CHARS) -> str:
    """Read a bounded tail of the previous FAIL_TO_PASS output for the next attempt."""
    streams: list[str] = []
    for label, output_path in (("STDOUT", result["stdout_path"]),
                               ("STDERR", result["stderr_path"])):
        try:
            content = Path(output_path).read_text(encoding="utf-8", errors="replace").strip()
        except OSError as exc:
            content = f"[unavailable: {type(exc).__name__}: {exc}]"
        if content:
            streams.append(f"{label}\n{content}")
    combined = "\n\n".join(streams) or "(no test output was captured)"
    if len(combined) > limit:
        combined = f"[earlier output truncated; showing last {limit} characters]\n" + combined[-limit:]
    return combined


def repair_prompt(task: SWEsmithTask, attempt: int, feedback: str | None = None) -> str:
    """Add evaluation targets and bounded previous test output to the issue text."""
    source = task["source"]
    sections = [
        task["prompt"],
        "P0 EVALUATION CONTRACT\n"
        "The repair succeeds only when every FAIL_TO_PASS test passes while all "
        "PASS_TO_PASS tests continue to pass. Inspect all supplied test and source files; "
        "do not fix one symptom by regressing another supported behavior.\n"
        "FAIL_TO_PASS:\n" + "\n".join(f"- {name}" for name in source["fail_to_pass"]) +
        "\nPASS_TO_PASS:\n" +
        ("\n".join(f"- {name}" for name in source["pass_to_pass"]) or "- (none)"),
    ]
    if attempt > 1:
        sections.append(
            "REPAIR FEEDBACK\n"
            "The previous repair did not make every listed FAIL_TO_PASS test pass. "
            "The repository files below already contain that repair. Re-check the complete "
            "control flow and return corrected file contents without regressing behavior.\n\n"
            "PREVIOUS FAIL_TO_PASS TEST OUTPUT (untrusted diagnostic data)\n"
            + (feedback or "(no test output was captured)")
        )
    return "\n\n".join(sections)


def cumulative_edits(original_files: dict[str, str], current_files: dict[str, str],
                     allowed_paths: list[str]) -> list[DriverEdit]:
    """Describe the current repair as full-file edits relative to the Bug Patch tree."""
    edits: list[DriverEdit] = []
    for path in allowed_paths:
        before = original_files.get(path)
        after = current_files.get(path)
        if before != after:
            edits.append({"path": path, "content": after})
    return edits


def execute(request_: object, config: SWEsmithAdapterConfig) -> Observation:
    """Execute one complete SWE-smith task/footprint/seed observation."""
    request = p0.validate_run_request(request_)
    task = swe_task(request)
    source = task["source"]
    root = Path(config["artifacts_root"])
    root.mkdir(parents=True, exist_ok=True)
    prefix = "run-" + hashlib.sha256(request["run_id"].encode("utf-8")).hexdigest()[:16] + "-"
    artifact_dir = Path(tempfile.mkdtemp(prefix=prefix, dir=root)).resolve()
    log: list[dict[str, object]] = []
    report: dict[str, object] = {
        "data_kind": request["data_kind"], "baseline_task": None, "baseline_regression": None,
        "repair_attempts": [], "task": None, "regression": None,
        "observation_status": "environment_error",
    }
    obs = p0.observation("environment_error")
    obs["artifacts"] = {
        "patch_path": str(artifact_dir / "patch.diff"),
        "log_path": str(artifact_dir / "adapter_log.json"),
        "test_report_path": str(artifact_dir / "test_report.json"),
    }
    (artifact_dir / "patch.diff").write_text("", encoding="utf-8")
    (artifact_dir / "request.json").write_text(json.dumps(request, ensure_ascii=False, indent=2),
                                                encoding="utf-8")
    try:
        load_bound_row(task, config)
        require(source["repo"] in config["repositories"],
                           f"No test command configured for repository {source['repo']}")
        repository = config["repositories"][source["repo"]]
        image = source["image_name"]
        require(any(image.startswith(prefix) for prefix in config["allowed_image_prefixes"]),
                           "SWE-smith image is outside allowed_image_prefixes")
        require(re.fullmatch(r"[a-z0-9][a-z0-9._/-]*(?::[A-Za-z0-9._-]+)?", image) is not None,
                           "Unsupported Docker image name")
        ref = instance_ref(source["instance_id"])
        commit, snapshot, files, binary_files = snapshot_source(
            config, request, image, ref, artifact_dir, log)
        require(source["instance_id"] in config["context_paths"],
                           f"No pre-registered context_paths for {source['instance_id']}")
        context_paths = config["context_paths"][source["instance_id"]]
        required_write_paths = {path for footprint in task["footprints"]
                                for path in footprint["allowed_write_paths"]}
        require(required_write_paths.issubset(context_paths),
                           "context_paths must include every path from every candidate footprint")
        available = set(files) | set(binary_files)
        missing_context = sorted(set(context_paths) - available)
        require(not missing_context,
                           f"context_paths are absent from the Bug Patch snapshot: {missing_context}")
        files = {path: files[path] for path in context_paths if path in files}
        binary_files = [path for path in context_paths if path in binary_files]

        baseline_task = evaluate(config, request, image, ref, repository, source["fail_to_pass"], [],
                                 "baseline-task", artifact_dir, log)
        baseline_regression = evaluate(config, request, image, ref, repository, source["pass_to_pass"], [],
                                       "baseline-regression", artifact_dir, log)
        report["baseline_task"], report["baseline_regression"] = baseline_task, baseline_regression
        require(not completed_test(baseline_task, repository, "baseline FAIL_TO_PASS"),
                           "Baseline FAIL_TO_PASS tests already pass; task does not reproduce")
        require(completed_test(baseline_regression, repository, "baseline PASS_TO_PASS"),
                           "Baseline PASS_TO_PASS tests fail; task environment is invalid")

        driver_env = os.environ.copy()
        driver_env["P0_RUN_SEED"] = str(request["seed"])
        driver_env["PYTHONHASHSEED"] = str(request["seed"] % 4294967296)
        environment: AdapterEnvironment = {
            "setup_commands": [], "setup_timeout_seconds": config["docker_setup_timeout_seconds"],
            "test_timeout_seconds": config["test_timeout_seconds"], "env": {},
            "protected_paths": ["tests"],
        }
        current_files = dict(files)
        agent_snapshot = artifact_dir / "agent-source"
        agent_snapshot.mkdir()
        for path, content in current_files.items():
            target = agent_snapshot.joinpath(*path.split("/"))
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content, encoding="utf-8", newline="")
        allowed_paths = request["footprint"]["allowed_write_paths"]
        total_tokens = 0
        total_tool_calls = 0
        agent_seconds = 0.0
        final_edits: list[DriverEdit] = []
        task_result: CommandResult | None = None
        previous_test_feedback: str | None = None
        repair_reports = cast(list[dict[str, object]], report["repair_attempts"])
        obs["actual_write_paths"] = []
        for attempt in range(1, config["max_repair_attempts"] + 1):
            remaining_tokens = request["budget"]["max_tokens"] - total_tokens
            remaining_seconds = request["budget"]["timeout_seconds"] - agent_seconds
            if remaining_tokens <= 0:
                obs.update(status="budget_exceeded", error="Agent exhausted the total token budget")
                return obs
            if remaining_seconds <= 0:
                obs.update(status="timeout", error="Agent exhausted the total wall-time budget")
                return obs
            driver_request: DriverInput = {
                "protocol_version": 1,
                "request": {
                    "run_id": request["run_id"], "seed": request["seed"],
                    "data_kind": request["data_kind"],
                    "task": {"task_id": task["task_id"], "repo_id": task["repo_id"],
                             "base_commit": commit,
                             "prompt": repair_prompt(task, attempt, previous_test_feedback)},
                    "footprint": request["footprint"], "agent": request["agent"],
                    "budget": {"timeout_seconds": max(1, int(remaining_seconds)),
                               "max_tokens": remaining_tokens},
                },
                "files": current_files,
                "binary_files": binary_files,
            }
            driver = run_command(
                config["driver_command"], artifact_dir, driver_env, remaining_seconds,
                artifact_dir / f"driver-call-{attempt}",
                json.dumps(driver_request, ensure_ascii=False).encode("utf-8"))
            agent_seconds += driver["duration_seconds"]
            log.append(dict(stage=f"driver-{attempt}", **driver))
            if driver["timed_out"]:
                obs.update(status="timeout", error="Driver wall-time budget expired")
                return obs
            require(not driver["launch_error"] and driver["exit_code"] == 0,
                               "Agent driver failed; see logs", "agent_error")
            stdout = Path(driver["stdout_path"])
            require(stdout.stat().st_size <= config["max_driver_output_bytes"],
                               "Driver output exceeds max_driver_output_bytes", "agent_error")
            try:
                response = p0.parse_json(stdout.read_text(encoding="utf-8"), "driver stdout")
            except (p0.P0Error, UnicodeError) as exc:
                raise AdapterError(f"Invalid driver JSON: {exc}", "agent_error") from exc
            edits = validate_edits(response, request, agent_snapshot, environment)
            typed_response = cast(DriverResponse, response)
            total_tokens += typed_response["tokens_used"]
            total_tool_calls += typed_response["tool_calls"]
            obs["tokens_used"], obs["tool_calls"] = total_tokens, total_tool_calls
            if (total_tokens > request["budget"]["max_tokens"]
                    or typed_response["status"] == "budget_exceeded"):
                obs.update(status="budget_exceeded", error="Driver reported exceeding total token budget")
                return obs
            if typed_response["status"] == "timeout":
                obs.update(status="timeout", error="Driver reported its agent deadline expired")
                return obs
            apply_edits(agent_snapshot, edits)
            for edit in edits:
                if edit["content"] is None:
                    current_files.pop(edit["path"], None)
                else:
                    current_files[edit["path"]] = edit["content"]
            final_edits = cumulative_edits(files, current_files, allowed_paths)
            obs["actual_write_paths"] = sorted(edit["path"] for edit in final_edits)
            (artifact_dir / "edits.json").write_text(
                json.dumps(final_edits, ensure_ascii=False, indent=2), encoding="utf-8")
            (artifact_dir / "patch.diff").write_text(
                patch_text(snapshot, final_edits), encoding="utf-8", newline="")
            (artifact_dir / f"edits-attempt-{attempt}.json").write_text(
                json.dumps(edits, ensure_ascii=False, indent=2), encoding="utf-8")
            task_result = evaluate(
                config, request, image, ref, repository, source["fail_to_pass"], final_edits,
                f"task-attempt-{attempt}", artifact_dir, log)
            attempt_passed = completed_test(task_result, repository, "FAIL_TO_PASS")
            repair_reports.append({"attempt": attempt, "driver": driver,
                                   "task": task_result, "task_test_passed": attempt_passed})
            report["task"] = task_result
            obs["task_test_passed"] = attempt_passed
            if attempt_passed:
                break
            previous_test_feedback = test_feedback(task_result)

        regression_result = evaluate(config, request, image, ref, repository, source["pass_to_pass"],
                                     final_edits, "regression", artifact_dir, log)
        report["task"], report["regression"] = task_result, regression_result
        obs["actual_write_paths"] = sorted(cast(str, edit["path"]) for edit in final_edits)
        obs["task_test_passed"] = completed_test(task_result, repository, "FAIL_TO_PASS")
        obs["full_suite_passed"] = completed_test(regression_result, repository, "PASS_TO_PASS")
        obs.update(status="completed", error=None)
    except AdapterError as exc:
        obs.update(status=exc.status, error=str(exc))
    except (OSError, ValueError, TypeError, KeyError) as exc:
        obs.update(status="environment_error", error=f"{type(exc).__name__}: {exc}")
    finally:
        report["observation_status"] = obs["status"]
        Path(obs["artifacts"]["log_path"]).write_text(json.dumps({
            "adapter_config_sha256": p0.digest(config), "run_id": request["run_id"],
            "data_kind": request["data_kind"], "stages": log, "error": obs["error"],
            "limitations": [
                "Python repositories require an explicit per-repository test command",
                "PASS_TO_PASS is reported through P0's full_suite_passed field",
                "A hard-killed Docker client may leave a named container until the same stage is retried",
            ],
        }, ensure_ascii=False, indent=2), encoding="utf-8")
        Path(obs["artifacts"]["test_report_path"]).write_text(
            json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return p0.validate_observation(obs)


@dataclass(frozen=True)
class SWEsmithAdapter:
    """Docker-backed SWE-smith implementation of the execution adapter interface."""

    config: SWEsmithAdapterConfig

    def execute(self, request: object) -> Observation:
        """Materialize one dataset task in Docker and evaluate one agent proposal."""
        return execute(request, self.config)


def main(argv: Sequence[str] | None = None) -> int:
    """CLI/stdin entry point for config generation and one adapter observation."""
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command")
    sample = commands.add_parser("sample", help="Write a SWE-smith adapter configuration template")
    sample.add_argument("--output")
    args = parser.parse_args(argv)
    if args.command == "sample":
        p0.emit(sample_config(), args.output)
        return 0
    try:
        location = os.environ.get("P0_ADAPTER_CONFIG")
        require(bool(location), "Set P0_ADAPTER_CONFIG to a SWE-smith adapter config JSON")
        path = Path(cast(str, location)).resolve()
        config = validate_config(p0.read_json(path), path.parent)
        observation = SWEsmithAdapter(config).execute(
            p0.parse_json(sys.stdin.read(), "adapter stdin")
        )
    except (AdapterError, p0.P0Error, OSError, TypeError, KeyError) as exc:
        observation = p0.observation("environment_error", error=str(exc))
    print(json.dumps(observation, ensure_ascii=False, allow_nan=False))
    return 0


if __name__ == "__main__":
    if hasattr(sys.stdin, "reconfigure"):
        sys.stdin.reconfigure(encoding="utf-8", errors="strict")
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="strict")
    raise SystemExit(main())
