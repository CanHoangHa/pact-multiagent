import argparse
import asyncio
from dataclasses import asdict
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
from time import time_ns
from typing import Any

import yaml

from pact_artifact.pact.agents.model_client import FakeModelClient
from pact_artifact.pact.config import load_config
from pact_artifact.pact.coordinators.baselines.fifo.coordinator import FIFOCoordinator
from pact_artifact.pact.coordinators.baselines.no_coord.coordinator import NoCoordCoordinator
from pact_artifact.pact.core.types import EpisodeSpec, TaskSpec
from pact_artifact.pact.evaluation.metrics import evaluate_episode
from pact_artifact.pact.logging.event_logger import JsonlEventLogger
from pact_artifact.pact.resources.ci import CIResource
from pact_artifact.pact.runner.experiment import ExperimentRunner
from pact_artifact.pact.workspace.shared import SharedWorkspace
from pact_artifact.pact.workspace.git_worktree import GitWorktreeWorkspace


PROJECT_ROOT = Path(__file__).resolve().parents[3]
LEGACY_EXECUTION_BOUNDARY = "synthetic_legacy_cheap_baseline_only"


def _write_json(path: Path, value: Any) -> None:
    path.write_text(
        json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )


def _git(
    *args: str,
    cwd: Path = PROJECT_ROOT,
    env: dict[str, str] | None = None,
) -> str:
    return subprocess.run(
        ["git", *args],
        cwd=cwd,
        check=True,
        capture_output=True,
        text=True,
        env=env,
    ).stdout.strip()


def _create_synthetic_repository(root: Path, agent_count: int) -> str:
    root.mkdir(parents=True)
    for agent_id in range(agent_count):
        (root / f"task_{agent_id}.txt").write_text("0", encoding="utf-8")
    _git("init", "-q", cwd=root)
    _git("config", "user.email", "pilot@example.invalid", cwd=root)
    _git("config", "user.name", "PACT Pilot", cwd=root)
    _git("add", ".", cwd=root)
    commit_env = {
        **os.environ,
        "GIT_AUTHOR_DATE": "2000-01-01T00:00:00+00:00",
        "GIT_COMMITTER_DATE": "2000-01-01T00:00:00+00:00",
    }
    _git(
        "commit",
        "-q",
        "-m",
        "synthetic pilot base",
        cwd=root,
        env=commit_env,
    )
    return _git("rev-parse", "HEAD", cwd=root)


async def _execute_pilot(
    method: str,
    run_dir: Path,
    experiment_config: dict[str, Any],
    method_config: dict[str, Any],
) -> tuple[EpisodeSpec, tuple[Any, ...], dict[str, bool]]:
    agent_count = experiment_config["agent_count"]
    seed = experiment_config["seed"]
    repository = run_dir / "artifacts" / "repo"
    base_commit = _create_synthetic_repository(repository, agent_count)
    tasks = tuple(
        TaskSpec(
            task_id=f"task-{agent_id}",
            agent_id=agent_id,
            repository="synthetic",
            base_commit=base_commit,
            prompt=f"task_{agent_id}.txt",
        )
        for agent_id in range(agent_count)
    )
    episode = EpisodeSpec(
        episode_id="synthetic-cheap-baseline",
        repository="synthetic",
        base_commit=base_commit,
        tasks=tasks,
        agent_count=agent_count,
        overlap_level=experiment_config["overlap_level"],
        ci_capacity=experiment_config["ci_capacity"],
        seed=seed,
    )
    coordinator = (
        FIFOCoordinator(max_active=method_config["fifo"]["max_active"])
        if method == "fifo"
        else NoCoordCoordinator()
    )
    if method == "worktree" and method_config["worktree"] != {
        "merge_order": "agent_id",
        "unresolved_conflict_policy": "fail",
    }:
        raise ValueError("worktree pilot requires agent_id merge order and fail policy")
    workspace = (
        GitWorktreeWorkspace(
            repository,
            base_commit=base_commit,
            worktree_root=run_dir / "artifacts" / "worktrees",
        )
        if method == "worktree"
        else SharedWorkspace(repository)
    )
    model = FakeModelClient(lambda request: str(request["value"]))

    async def worker(task, tools, model_client):
        value = int(await tools.read_text(task.prompt))
        await asyncio.sleep(0)
        content = await model_client.complete({"value": value + 1})
        decision = await tools.write_text(task.prompt, content)
        if not decision.allowed:
            return {"verified": False, "reason": decision.reason}
        await tools.run_ci(
            lambda: asyncio.sleep(0, result=True),
            code_state_id=f"{task.task_id}:{content}",
        )
        return {"verified": True}

    async def final_verifier(episode, final_state):
        del final_state
        return {
            task.task_id: (
                repository / task.prompt
            ).read_text(encoding="utf-8") == "1"
            for task in episode.tasks
        }

    runner = ExperimentRunner(
        run_id=run_dir.name,
        method=method,
        coordinator=coordinator,
        workspace=workspace,
        ci_resource=CIResource(capacity=episode.ci_capacity),
        model_client=model,
        event_logger=JsonlEventLogger(run_dir / "events.jsonl"),
        agent_worker=worker,
        final_verifier=final_verifier,
    )
    result = await runner.run(episode)
    if result.verification is None:
        raise RuntimeError("pilot final verification did not run")
    verification = dict(result.verification)
    return episode, result.outcomes, verification


def run_pilot(
    method: str,
    run_dir: str | Path,
    *,
    allow_dirty: bool = False,
) -> Path:
    """Run only the historical synthetic cheap-baseline pilot.

    This CLI is intentionally outside the runtime-confirmatory-v2 allocation
    protocol.  Its YAML method configs and fake model are legacy fixtures, not
    a source of production method configuration.
    """

    if method not in {"no_coord", "fifo", "worktree"}:
        raise ValueError(f"unsupported cheap baseline: {method}")
    runtime_status = _git(
        "status",
        "--porcelain",
        "--",
        "src",
        "configs",
        "Makefile",
        "pyproject.toml",
        "uv.lock",
    )
    if runtime_status and not allow_dirty:
        raise RuntimeError("refusing pilot run from a dirty runtime tree")
    run_dir = Path(run_dir)
    run_dir.mkdir(parents=True, exist_ok=False)
    experiment_path = (
        PROJECT_ROOT
        / "configs"
        / "experiments"
        / "cheap_baselines_synthetic.yaml"
    )
    method_path = PROJECT_ROOT / "configs" / "methods" / f"{method}.yaml"
    experiment_config = load_config(experiment_path)
    method_config = load_config(method_path)
    experiment_meta = experiment_config.get("experiment")
    method_meta = method_config.get("method")
    if not isinstance(experiment_meta, dict) or not isinstance(method_meta, dict):
        raise ValueError("legacy pilot configs must have mapping experiment/method sections")
    if experiment_meta.get("name") != "cheap_baselines_synthetic":
        raise ValueError("legacy pilot requires the cheap_baselines_synthetic experiment")
    if method_meta.get("name") != method:
        raise ValueError("legacy method config does not match the requested baseline")
    (run_dir / "config.yaml").write_text(
        yaml.safe_dump(
            {
                "execution_boundary": LEGACY_EXECUTION_BOUNDARY,
                "evidence_class": "synthetic",
                "experiment": experiment_config,
                "method": method_config,
            },
            sort_keys=False,
        ),
        encoding="utf-8",
    )

    episode, outcomes, verification = asyncio.run(
        _execute_pilot(method, run_dir, experiment_config, method_config)
    )
    manifest = {**asdict(episode), "synthetic": True}
    manifest_bytes = json.dumps(manifest, sort_keys=True, separators=(",", ":")).encode()
    _write_json(run_dir / "manifest.json", manifest)
    _write_json(
        run_dir / "verification.json",
        {"tasks": verification, "all_passed": all(verification.values())},
    )
    with (run_dir / "agent_outcomes.jsonl").open("w", encoding="utf-8") as stream:
        for task, outcome in zip(episode.tasks, outcomes, strict=True):
            stream.write(json.dumps({"task_id": task.task_id, **outcome}) + "\n")

    events = [
        json.loads(line)
        for line in (run_dir / "events.jsonl").read_text(encoding="utf-8").splitlines()
    ]
    _write_json(run_dir / "metrics.json", evaluate_episode(events, verification))
    admissions = [event for event in events if event["event_type"] == "agent_admitted"]
    waiting: set[int] = set()
    queue_length_history = []
    for event in events:
        if event["event_type"] == "agent_ready":
            waiting.add(event["agent_id"])
        elif event["event_type"] in {"agent_admitted", "agent_blocked"}:
            waiting.discard(event["agent_id"])
        if event["event_type"] in {"agent_ready", "agent_admitted", "agent_blocked"}:
            queue_length_history.append(len(waiting))
    required_event_fields = {
        "timestamp",
        "run_id",
        "episode_id",
        "method",
        "seed",
        "event_type",
        "agent_id",
        "task_id",
        "resource_type",
        "resource",
        "duration_ms",
        "metadata",
    }
    schema_errors = [
        index
        for index, event in enumerate(events)
        if set(event) != required_event_fields
    ]
    if schema_errors:
        raise ValueError(f"invalid event records: {schema_errors}")
    _write_json(
        run_dir / "diagnostics.json",
        {
            "admission_order": [event["agent_id"] for event in admissions],
            "coordinator_wait_ms": [event["duration_ms"] for event in admissions],
            "environment_conflicts": sum(
                event["event_type"] == "conflict_detected" for event in events
            ),
            "worktree_merge_order": [
                event["agent_id"]
                for event in events
                if event["event_type"] == "merge_started"
            ],
            "merge_conflicts": sum(
                event["event_type"] == "merge_conflict" for event in events
            ),
            "queue_length_history": queue_length_history,
            "schema_errors": schema_errors,
        },
    )
    code_commit = _git("rev-parse", "HEAD")
    _write_json(
        run_dir / "metadata.json",
        {
            "method": method,
            "code_commit": code_commit,
            "working_tree_dirty": bool(_git("status", "--porcelain")),
            "runtime_tree_dirty": bool(runtime_status),
            "manifest_hash": sha256(manifest_bytes).hexdigest(),
            "synthetic": True,
        },
    )
    (run_dir / "git_commit.txt").write_text(code_commit + "\n", encoding="utf-8")
    (run_dir / "stdout.log").touch()
    return run_dir


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Run the synthetic legacy cheap-baseline pilot only; never runtime-confirmatory-v2"
    )
    parser.add_argument(
        "--method", choices=("no_coord", "fifo", "worktree"), required=True
    )
    parser.add_argument("--output-root", type=Path, default=Path("artifact/runs/raw"))
    args = parser.parse_args()
    run_id = f"synthetic-pilot-{args.method}-{time_ns()}"
    print(run_pilot(args.method, args.output_root / run_id))


if __name__ == "__main__":
    main()
