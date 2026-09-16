import asyncio
import json

from pact_artifact.pact.core.events import Event
from pact_artifact.pact.logging.event_logger import JsonlEventLogger


def test_logger_appends_events_as_canonical_jsonl(tmp_path) -> None:
    output = tmp_path / "run" / "events.jsonl"
    event = Event(
        timestamp=1.5,
        run_id="run-1",
        episode_id="episode-1",
        method="pact",
        seed=42,
        event_type="agent_ready",
        agent_id=3,
        task_id="task-3",
        resource_type=None,
        resource_id=None,
        duration_ms=None,
        metadata={"queue_length": 2},
    )

    logger = JsonlEventLogger(output)
    asyncio.run(logger.emit(event))
    asyncio.run(logger.emit(event))

    records = [json.loads(line) for line in output.read_text().splitlines()]
    expected = {
        "timestamp": 1.5,
        "run_id": "run-1",
        "episode_id": "episode-1",
        "method": "pact",
        "seed": 42,
        "event_type": "agent_ready",
        "agent_id": 3,
        "task_id": "task-3",
        "resource_type": None,
        "resource": None,
        "duration_ms": None,
        "metadata": {"queue_length": 2},
    }
    assert records == [expected, expected]
