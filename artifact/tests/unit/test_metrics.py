from pact_artifact.pact.evaluation.metrics import evaluate_episode


def test_evaluate_episode_computes_common_metrics() -> None:
    identity = {
        "run_id": "run-1",
        "episode_id": "episode-1",
        "method": "test",
        "seed": 42,
    }
    events = [
        {
            **identity,
            "timestamp": 10.0,
            "event_type": "episode_started",
        },
        {
            **identity,
            "timestamp": 20.0,
            "event_type": "agent_ready",
            "task_id": "task-1",
        },
        {
            **identity,
            "timestamp": 50.0,
            "event_type": "agent_finished",
            "task_id": "task-1",
        },
        {
            **identity,
            "timestamp": 60.0,
            "event_type": "agent_ready",
            "task_id": "task-2",
        },
        {
            **identity,
            "timestamp": 100.0,
            "event_type": "agent_finished",
            "task_id": "task-2",
        },
        {**identity, "timestamp": 110.0, "event_type": "conflict_detected"},
        {**identity, "timestamp": 115.0, "event_type": "merge_conflict"},
        {
            **identity,
            "timestamp": 120.0,
            "event_type": "ci_finished",
            "duration_ms": 60_000.0,
            "metadata": {"code_state_id": "discarded-state"},
        },
        {**identity, "timestamp": 1810.0, "event_type": "episode_finished"},
    ]

    metrics = evaluate_episode(
        events,
        verification={"task-1": True, "task-2": True, "task-3": False},
        discarded_code_state_ids={"discarded-state"},
    )

    assert metrics == {
        "episode_id": "episode-1",
        "method": "test",
        "seed": 42,
        "tasks_total": 3,
        "tasks_verified": 2,
        "success_rate": 2 / 3,
        "episode_wall_seconds": 1800.0,
        "verified_throughput": 4.0,
        "conflicts": 1,
        "conflicts_per_100_tasks": 100 / 3,
        "merge_conflicts": 1,
        "p95_completion_time": 40.0,
        "wasted_ci_minutes": 1.0,
    }


def test_evaluate_episode_rejects_mixed_trace_identity() -> None:
    events = [
        {
            "run_id": "run-1",
            "episode_id": "episode-1",
            "method": "test",
            "seed": 42,
            "timestamp": 0.0,
            "event_type": "episode_started",
        },
        {
            "run_id": "run-2",
            "episode_id": "episode-1",
            "method": "test",
            "seed": 42,
            "timestamp": 1.0,
            "event_type": "episode_finished",
        },
    ]

    try:
        evaluate_episode(events, verification={})
    except ValueError as error:
        assert str(error) == "trace contains mixed episode identity"
    else:
        raise AssertionError("mixed traces must be rejected")
