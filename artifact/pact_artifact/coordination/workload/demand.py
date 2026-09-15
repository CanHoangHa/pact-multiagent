"""Immutable functional demand ``D_i`` and the concrete-resource codec.

``docs/PLAN.md`` section 3.1.1 fixes the demand as a typed pair
``D_i = (D_i^repo, T_i)``: repository resources at exactly one frozen granularity, and
the complete required-test list.  Neither is chosen by a method.  The resource universe
is replica-indexed, so this module also owns the only encoding of a concrete resource
identifier and its inverse.  The codec must be reversible: the equivalence predicate of
``projection.py`` recovers the abstract demand from a placement, and a lossy encoding
would make the invariant unverifiable rather than false.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Iterable


#: Frozen repository-resource granularities.  A manifest declares exactly one.
GRANULARITIES = ("file", "symbol")

_REPO_PATTERN = re.compile(r"^repo:(?P<abstract>.+)@w(?P<workspace>\d+)$")
_WORKER_PATTERN = re.compile(r"^validation_worker\[(?P<worker>\d+)\]$")


def _validate_name(value: str, label: str) -> str:
    if not isinstance(value, str):
        raise TypeError(f"{label} must be a string")
    stripped = value.strip()
    if not stripped:
        raise ValueError(f"{label} must not be empty")
    if stripped != value:
        raise ValueError(f"{label} must not carry surrounding whitespace")
    return value


def _validate_index(value: int, label: str) -> int:
    if not isinstance(value, int) or isinstance(value, bool):
        raise TypeError(f"{label} must be an integer")
    if value < 0:
        raise ValueError(f"{label} must be non-negative")
    return value


@dataclass(frozen=True)
class TaskDemand:
    """``D_i``: what task ``i`` must touch, fixed by the benchmark instance.

    ``repo_resources`` is ``D_i^repo`` at ``granularity``; ``required_tests`` is ``T_i``,
    carried as immutable metadata on the validation job rather than as separately
    charged resources (PLAN 3.1.1, "Feasible placement topology").
    """

    task_id: str
    granularity: str
    repo_resources: tuple[str, ...]
    required_tests: tuple[str, ...]

    def __init__(
        self,
        task_id: str,
        granularity: str,
        repo_resources: Iterable[str],
        required_tests: Iterable[str] = (),
    ) -> None:
        object.__setattr__(self, "task_id", _validate_name(task_id, "task_id"))
        if granularity not in GRANULARITIES:
            raise ValueError(
                f"granularity must be one of {GRANULARITIES}, got {granularity!r}"
            )
        object.__setattr__(self, "granularity", granularity)

        resources = tuple(
            sorted({_validate_name(value, "repository resource") for value in repo_resources})
        )
        if not resources:
            raise ValueError("a task demand must contain at least one repository resource")
        for value in resources:
            if _REPO_PATTERN.match(value) or _WORKER_PATTERN.match(value):
                raise ValueError(
                    "repository resources must be abstract, not concrete identifiers"
                )
        object.__setattr__(self, "repo_resources", resources)

        tests = tuple(sorted({_validate_name(value, "required test") for value in required_tests}))
        object.__setattr__(self, "required_tests", tests)

    def to_json(self) -> dict[str, object]:
        return {
            "task_id": self.task_id,
            "granularity": self.granularity,
            "repo_resources": list(self.repo_resources),
            "required_tests": list(self.required_tests),
        }

    @classmethod
    def from_json(cls, payload: dict[str, object]) -> "TaskDemand":
        missing = {"task_id", "granularity", "repo_resources"} - set(payload)
        if missing:
            raise ValueError(f"task demand is missing {sorted(missing)}")
        return cls(
            task_id=payload["task_id"],  # type: ignore[arg-type]
            granularity=payload["granularity"],  # type: ignore[arg-type]
            repo_resources=payload["repo_resources"],  # type: ignore[arg-type]
            required_tests=payload.get("required_tests", ()),  # type: ignore[arg-type]
        )


def repo_resource_id(abstract: str, workspace: int) -> str:
    """Encode ``(abstract repository resource, workspace replica)``."""

    _validate_name(abstract, "abstract repository resource")
    if "@w" in abstract:
        raise ValueError("abstract repository resources must not contain '@w'")
    return f"repo:{abstract}@w{_validate_index(workspace, 'workspace')}"


def worker_resource_id(worker: int) -> str:
    """Encode the shared validation worker ``validation_worker[v]``."""

    return f"validation_worker[{_validate_index(worker, 'worker')}]"


def parse_repo_resource(resource: str) -> tuple[str, int]:
    """Invert :func:`repo_resource_id`; raise when ``resource`` is not one."""

    match = _REPO_PATTERN.match(resource)
    if match is None:
        raise ValueError(f"{resource!r} is not a repository resource identifier")
    return match.group("abstract"), int(match.group("workspace"))


def parse_worker_resource(resource: str) -> int:
    """Invert :func:`worker_resource_id`; raise when ``resource`` is not one."""

    match = _WORKER_PATTERN.match(resource)
    if match is None:
        raise ValueError(f"{resource!r} is not a validation-worker identifier")
    return int(match.group("worker"))


def is_repo_resource(resource: str) -> bool:
    return _REPO_PATTERN.match(resource) is not None


def is_worker_resource(resource: str) -> bool:
    return _WORKER_PATTERN.match(resource) is not None


def action_id_for_resources(resources: Iterable[str]) -> str:
    """Derive the canonical action identifier from a bundle's own resources.

    A method holds resources, not the manifest's placement table, so it derives the
    identifier it reports and the runner's preflight checks that derivation against the
    manifest.  Keeping the rule here means the greedy family, PACT and the adapter
    cannot drift apart on what ``w0/v1`` means.

    Bundles that are not placements -- the pure game's synthetic resources in unit
    tests, for instance -- get a deterministic structural label instead of an error:
    the placement vocabulary simply does not apply to them, and a method that is being
    exercised outside the placement world should not fail at a naming convention.  Such
    a label never resolves against a real manifest, so it cannot slip into a run.
    """

    workspace: int | None = None
    worker: int | None = None
    for value in resources:
        if is_worker_resource(value):
            worker = int(value[len("validation_worker[") : -1])
        elif is_repo_resource(value):
            _, workspace = parse_repo_resource(value)
    if workspace is None or worker is None:
        return "bundle:" + "|".join(sorted(resources))
    return f"w{workspace}/v{worker}"
