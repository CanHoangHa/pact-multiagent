from collections.abc import Collection, Iterable, Mapping
from math import ceil
from typing import Any


def evaluate_episode(
    events: Iterable[Mapping[str, Any]],
    verification: Mapping[str, bool],
    discarded_code_state_ids: Collection[str] = (),
) -> dict[str, Any]:
    records = list(events)
    starts = [event for event in records if event["event_type"] == "episode_started"]
    finishes = [
        event for event in records if event["event_type"] == "episode_finished"
    ]
    if len(starts) != 1 or len(finishes) != 1:
        raise ValueError("trace must contain one episode_started and episode_finished")

    started = starts[0]
    identity_keys = ("run_id", "episode_id", "method", "seed")
    identity = tuple(started[key] for key in identity_keys)
    if any(tuple(event[key] for key in identity_keys) != identity for event in records):
        raise ValueError("trace contains mixed episode identity")

    wall_seconds = finishes[0]["timestamp"] - started["timestamp"]
    if wall_seconds <= 0:
        raise ValueError("episode duration must be positive")

    tasks_total = len(verification)
    tasks_verified = sum(verification.values())
    conflicts = sum(
        event["event_type"] == "conflict_detected" for event in records
    )
    merge_conflicts = sum(
        event["event_type"] == "merge_conflict" for event in records
    )
    ready_at = {
        event["task_id"]: event["timestamp"]
        for event in records
        if event["event_type"] == "agent_ready"
    }
    completion_times = sorted(
        event["timestamp"] - ready_at[event["task_id"]]
        for event in records
        if event["event_type"] == "agent_finished"
        and event.get("task_id") in ready_at
    )
    p95_completion_time = (
        completion_times[ceil(0.95 * len(completion_times)) - 1]
        if completion_times
        else 0.0
    )
    discarded_states = set(discarded_code_state_ids)
    wasted_ci_minutes = sum(
        event.get("duration_ms", 0.0) / 60_000
        for event in records
        if event["event_type"] == "ci_finished"
        and event.get("metadata", {}).get("code_state_id") in discarded_states
    )
    return {
        "episode_id": started["episode_id"],
        "method": started["method"],
        "seed": started["seed"],
        "tasks_total": tasks_total,
        "tasks_verified": tasks_verified,
        "success_rate": tasks_verified / tasks_total if tasks_total else 0.0,
        "episode_wall_seconds": wall_seconds,
        "verified_throughput": 3600 * tasks_verified / wall_seconds,
        "conflicts": conflicts,
        "conflicts_per_100_tasks": (
            100 * conflicts / tasks_total if tasks_total else 0.0
        ),
        "merge_conflicts": merge_conflicts,
        "p95_completion_time": p95_completion_time,
        "wasted_ci_minutes": wasted_ci_minutes,
    }
