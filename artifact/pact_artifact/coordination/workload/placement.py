"""Placement topology and deterministic candidate generation.

``docs/PLAN.md`` section 3.1.1 freezes the feasible placement as

```text
a_i(w, v) = {(r, w) : r in D_i^repo} union {validation_worker[v]}
```

Every repository resource of one task uses the same workspace replica; a candidate may
not scatter a task's files across workspaces.  Enumeration order is lexicographic in
``(workspace_id, worker_id)``, so a candidate set is a deterministic function of the
demand and the topology and never of a seed or of iteration order.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterator

from .demand import TaskDemand, repo_resource_id, worker_resource_id

#: Primary topology of PLAN 3.1.1; one and four workspaces are the bounded sensitivity.
PRIMARY_WORKSPACE_REPLICAS = 2
SENSITIVITY_WORKSPACE_REPLICAS = (1, 4)

#: Enumeration guard from PLAN 3.1.1: at most 128 placements in the primary topology
#: and at most 256 in the four-workspace sensitivity, for N <= 32 and the 6.3 grid.
MAX_PLACEMENTS_PRIMARY = 128
MAX_PLACEMENTS_SENSITIVITY = 256


@dataclass(frozen=True)
class Placement:
    """One action ``a_i``: a workspace replica and a shared validation worker."""

    workspace_id: int
    worker_id: int

    def __post_init__(self) -> None:
        for value, label in ((self.workspace_id, "workspace_id"), (self.worker_id, "worker_id")):
            if not isinstance(value, int) or isinstance(value, bool):
                raise TypeError(f"{label} must be an integer")
            if value < 0:
                raise ValueError(f"{label} must be non-negative")

    @property
    def sort_key(self) -> tuple[int, int]:
        return (self.workspace_id, self.worker_id)

    def resources(self, demand: TaskDemand) -> tuple[str, ...]:
        """Expand to concrete resource identifiers, sorted for determinism."""

        repository = [
            repo_resource_id(abstract, self.workspace_id)
            for abstract in demand.repo_resources
        ]
        return tuple(sorted(repository) + [worker_resource_id(self.worker_id)])

    def to_json(self) -> dict[str, int]:
        return {"workspace_id": self.workspace_id, "worker_id": self.worker_id}

    @classmethod
    def from_json(cls, payload: dict[str, int]) -> "Placement":
        return cls(workspace_id=payload["workspace_id"], worker_id=payload["worker_id"])


@dataclass(frozen=True)
class ReplicaTopology:
    """The replica space a candidate generator may place demand onto."""

    workspace_replicas: int
    validation_workers: int

    def __post_init__(self) -> None:
        for value, label in (
            (self.workspace_replicas, "workspace_replicas"),
            (self.validation_workers, "validation_workers"),
        ):
            if not isinstance(value, int) or isinstance(value, bool):
                raise TypeError(f"{label} must be an integer")
            if value < 1:
                raise ValueError(f"{label} must be positive")

    @property
    def placement_count(self) -> int:
        return self.workspace_replicas * self.validation_workers

    @property
    def is_primary(self) -> bool:
        return self.workspace_replicas == PRIMARY_WORKSPACE_REPLICAS

    def validate_size(self) -> None:
        """Enforce the enumeration guard so a manifest cannot silently explode."""

        limit = (
            MAX_PLACEMENTS_PRIMARY
            if self.is_primary
            else MAX_PLACEMENTS_SENSITIVITY
        )
        if self.placement_count > limit:
            raise ValueError(
                f"topology yields {self.placement_count} placements, above the frozen "
                f"limit of {limit} for workspace_replicas={self.workspace_replicas}"
            )
        if (
            not self.is_primary
            and self.workspace_replicas not in SENSITIVITY_WORKSPACE_REPLICAS
        ):
            raise ValueError(
                "workspace_replicas must be 2 (primary) or one of "
                f"{SENSITIVITY_WORKSPACE_REPLICAS} (sensitivity), got "
                f"{self.workspace_replicas}"
            )

    def enumerate(self) -> Iterator[Placement]:
        """Yield every placement in lexicographic ``(workspace_id, worker_id)`` order."""

        for workspace in range(self.workspace_replicas):
            for worker in range(self.validation_workers):
                yield Placement(workspace_id=workspace, worker_id=worker)

    def to_json(self) -> dict[str, int]:
        return {
            "workspace_replicas": self.workspace_replicas,
            "validation_workers": self.validation_workers,
        }

    @classmethod
    def from_json(cls, payload: dict[str, int]) -> "ReplicaTopology":
        return cls(
            workspace_replicas=payload["workspace_replicas"],
            validation_workers=payload["validation_workers"],
        )


#: Identifier of the frozen generator, recorded in every manifest.
GENERATOR_NAME = "uniform_workspace_worker_product"
GENERATOR_VERSION = 1


@dataclass(frozen=True)
class CandidateGeneration:
    """Provenance of ``A_i``: which generator produced it, and under what topology."""

    generator: str
    generator_version: int
    topology: ReplicaTopology

    def __post_init__(self) -> None:
        if self.generator != GENERATOR_NAME:
            raise ValueError(
                f"unknown candidate generator {self.generator!r}; the frozen generator "
                f"is {GENERATOR_NAME!r}"
            )
        if self.generator_version != GENERATOR_VERSION:
            raise ValueError(
                f"generator version {self.generator_version} is not the frozen "
                f"version {GENERATOR_VERSION}"
            )
        if not isinstance(self.topology, ReplicaTopology):
            raise TypeError("topology must be a ReplicaTopology")

    def to_json(self) -> dict[str, object]:
        return {
            "generator": self.generator,
            "generator_version": self.generator_version,
            "topology": self.topology.to_json(),
        }

    @classmethod
    def from_json(cls, payload: dict[str, object]) -> "CandidateGeneration":
        return cls(
            generator=payload["generator"],  # type: ignore[arg-type]
            generator_version=payload["generator_version"],  # type: ignore[arg-type]
            topology=ReplicaTopology.from_json(payload["topology"]),  # type: ignore[arg-type]
        )


def generate_candidates(
    demand: TaskDemand, generation: CandidateGeneration
) -> tuple[Placement, ...]:
    """Enumerate ``A_i`` for one demand.

    The set depends only on the topology, so every task in an episode receives the same
    placement grid; what differs across tasks is the demand those placements carry.
    """

    if not isinstance(demand, TaskDemand):
        raise TypeError("demand must be a TaskDemand")
    if not isinstance(generation, CandidateGeneration):
        raise TypeError("generation must be a CandidateGeneration")
    generation.topology.validate_size()
    return tuple(generation.topology.enumerate())
