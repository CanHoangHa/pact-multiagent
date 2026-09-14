"""Named JSON contracts shared by the Pilot P0 runner and adapter.

The process boundary still carries JSON objects.  Code should accept ``object`` at
that boundary, validate it, and then return one of these ``TypedDict`` objects.
This keeps the on-disk/stdin protocol unchanged while making its required fields
visible to reviewers and type checkers.
"""

from __future__ import annotations

from typing import Literal, TypeAlias, TypedDict


DataKind: TypeAlias = Literal["synthetic", "real"]
Backend: TypeAlias = Literal["mock", "adapter"]
ObservationStatus: TypeAlias = Literal[
    "completed", "timeout", "environment_error", "agent_error",
    "footprint_violation", "budget_exceeded",
]
DriverStatus: TypeAlias = Literal["completed", "timeout", "budget_exceeded"]


class AgentConfig(TypedDict):
    name: str
    model: str
    prompt_version: str


class Budget(TypedDict):
    timeout_seconds: int
    max_tokens: int


class Footprint(TypedDict):
    footprint_id: str
    allowed_write_paths: list[str]
    rationale: str


class TaskCore(TypedDict):
    task_id: str
    repo_id: str
    prompt: str
    reference_footprint_id: str
    footprints: list[Footprint]


class LocalGitTask(TaskCore):
    """A task materialized from an immutable commit in a local Git repository."""

    repo_path: str
    base_commit: str
    environment_id: str
    task_test_command: list[str]
    full_test_command: list[str]


class SWEsmithSource(TypedDict):
    """Dataset metadata only; it deliberately excludes the bug-generating patch text."""

    kind: Literal["swe_smith"]
    dataset: str
    dataset_revision: str
    split: str
    instance_id: str
    repo: str
    image_name: str
    fail_to_pass: list[str]
    pass_to_pass: list[str]
    bug_patch_paths: list[str]


class SWEsmithTask(TaskCore):
    """A task that a native SWE-smith adapter must materialize and evaluate."""

    source: SWEsmithSource


Task: TypeAlias = LocalGitTask | SWEsmithTask


class P0Config(TypedDict):
    schema_version: int
    study_id: str
    data_kind: DataKind
    agent: AgentConfig
    budget: Budget
    seeds: list[int]
    tasks: list[Task]


class RunRequest(TypedDict):
    run_id: str
    seed: int
    task: Task
    footprint: Footprint
    agent: AgentConfig
    budget: Budget
    data_kind: DataKind


class ArtifactPaths(TypedDict):
    patch_path: str | None
    log_path: str | None
    test_report_path: str | None


class Observation(TypedDict):
    status: ObservationStatus
    actual_write_paths: list[str] | None
    task_test_passed: bool | None
    full_suite_passed: bool | None
    tokens_used: int | None
    tool_calls: int | None
    artifacts: ArtifactPaths
    error: str | None


class Assessment(TypedDict):
    status: ObservationStatus
    footprint_compliant: bool | None
    valid_for_analysis: bool
    task_success: bool | None


class ResultRecord(TypedDict):
    schema_version: int
    study_id: str
    execution_sha256: str
    data_kind: DataKind
    backend: Backend
    run_id: str
    repo_id: str
    task_id: str
    footprint_id: str
    reference_footprint_id: str
    seed: int
    allowed_write_paths: list[str]
    max_tokens: int
    started_at: str
    finished_at: str
    duration_seconds: float
    observation: Observation
    assessment: Assessment


class AdapterEnvironment(TypedDict):
    setup_commands: list[list[str]]
    setup_timeout_seconds: int | float
    test_timeout_seconds: int | float
    env: dict[str, str]
    protected_paths: list[str]


class AdapterConfig(TypedDict):
    schema_version: int
    artifacts_root: str
    git_command: list[str]
    driver_command: list[str]
    git_timeout_seconds: int | float
    max_snapshot_bytes: int
    max_driver_output_bytes: int
    environments: dict[str, AdapterEnvironment]


class SWEsmithRepositoryConfig(TypedDict):
    """How to invoke the native test runner for one SWE-smith repository image."""

    test_command: list[str]
    test_failure_exit_codes: list[int]


class SWEsmithAdapterConfig(TypedDict):
    """Configuration for the Docker-backed SWE-smith P0 adapter."""

    schema_version: int
    artifacts_root: str
    dataset_path: str
    dataset_sha256: str
    docker_command: list[str]
    driver_command: list[str]
    docker_setup_timeout_seconds: int | float
    test_timeout_seconds: int | float
    max_repair_attempts: int
    max_snapshot_bytes: int
    max_driver_output_bytes: int
    allowed_image_prefixes: list[str]
    context_paths: dict[str, list[str]]
    repositories: dict[str, SWEsmithRepositoryConfig]


class DriverEdit(TypedDict):
    path: str
    content: str | None


class DriverResponse(TypedDict):
    status: DriverStatus
    edits: list[DriverEdit]
    tokens_used: int
    tool_calls: int


class CommandResult(TypedDict):
    command: list[str]
    timeout_seconds: int | float
    exit_code: int | None
    timed_out: bool
    launch_error: str | None
    stdout_path: str
    stderr_path: str
    duration_seconds: float


class TestReport(TypedDict):
    data_kind: DataKind
    baseline: CommandResult | None
    task: CommandResult | None
    full_suite: CommandResult | None
    observation_status: ObservationStatus


class DriverTask(TypedDict):
    task_id: str
    repo_id: str
    base_commit: str
    prompt: str


class DriverRunRequest(TypedDict):
    run_id: str
    seed: int
    data_kind: DataKind
    task: DriverTask
    footprint: Footprint
    agent: AgentConfig
    budget: Budget


class DriverInput(TypedDict):
    protocol_version: int
    request: DriverRunRequest
    files: dict[str, str]
    binary_files: list[str]
