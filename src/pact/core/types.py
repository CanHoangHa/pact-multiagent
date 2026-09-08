from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class TaskSpec:
    task_id: str
    agent_id: int
    repository: str
    base_commit: str
    prompt: str


@dataclass(frozen=True)
class ResourceRequest:
    agent_id: int
    resource_type: str
    resource_id: str
    operation: str
    metadata: dict[str, Any]


@dataclass(frozen=True)
class EpisodeSpec:
    episode_id: str
    repository: str
    base_commit: str
    tasks: tuple[TaskSpec, ...]
    agent_count: int
    overlap_level: str
    ci_capacity: int
    seed: int


@dataclass
class Admission:
    granted: bool
    reason: str | None = None
    retry_after_ms: int | None = None
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class WriteDecision:
    allowed: bool
    reason: str | None = None

    @classmethod
    def allow(cls) -> "WriteDecision":
        return cls(allowed=True)

    @classmethod
    def reject(cls, reason: str) -> "WriteDecision":
        return cls(allowed=False, reason=reason)
