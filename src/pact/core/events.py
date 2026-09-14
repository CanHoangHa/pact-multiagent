from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class Event:
    timestamp: float
    run_id: str
    episode_id: str
    method: str
    seed: int
    event_type: str
    agent_id: int | None
    task_id: str | None
    resource_type: str | None
    resource_id: str | None
    duration_ms: float | None
    metadata: dict[str, Any]
