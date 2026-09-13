"""The functional projection ``pi_i`` and the D1 equivalence predicate.

``docs/PLAN.md`` section 3.1.1: ``pi_i(a_i)`` drops repository replica identifiers,
verifies that exactly one shared validation worker was selected, and restores the
immutable test-list metadata ``T_i``.  The construction invariant is

```text
for every task i and every a_i in A_i:   pi_i(a_i) = D_i
```

This module is the executable form of closure condition (2): it runs as a manifest
validation step, so a candidate that adds, drops or substitutes a repository resource
or a required test fails the manifest rather than reaching an experiment.  A failure
here is not a warning; it means the reduction the paper rests on does not hold for that
episode.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable, Sequence

from .demand import (
    TaskDemand,
    is_repo_resource,
    is_worker_resource,
    parse_repo_resource,
    parse_worker_resource,
)
from .placement import Placement


class EquivalenceViolation(ValueError):
    """Raised when ``pi_i(a) != D_i`` for some candidate."""


@dataclass(frozen=True)
class Projection:
    """The image of one placement under ``pi_i``, comparable against ``D_i``."""

    repo_resources: tuple[str, ...]
    required_tests: tuple[str, ...]
    workspace_id: int
    worker_id: int

    def matches(self, demand: TaskDemand) -> bool:
        return (
            self.repo_resources == demand.repo_resources
            and self.required_tests == demand.required_tests
        )


def project(resources: Iterable[str], demand: TaskDemand) -> Projection:
    """Compute ``pi_i`` over concrete resource identifiers.

    ``demand`` supplies only the immutable test metadata ``T_i`` that the validation job
    carries; every repository resource in the result is recovered from ``resources``, so
    a candidate that dropped or added one cannot be projected back onto a matching
    demand.
    """

    repository: list[tuple[str, int]] = []
    workers: list[int] = []
    for resource in resources:
        if is_repo_resource(resource):
            repository.append(parse_repo_resource(resource))
        elif is_worker_resource(resource):
            workers.append(parse_worker_resource(resource))
        else:
            raise EquivalenceViolation(
                f"{resource!r} is neither a repository nor a validation-worker resource"
            )

    if len(workers) != 1:
        raise EquivalenceViolation(
            f"a placement must select exactly one validation worker, found {len(workers)}"
        )
    if not repository:
        raise EquivalenceViolation("a placement must contain at least one repository resource")

    workspaces = {workspace for _, workspace in repository}
    if len(workspaces) != 1:
        raise EquivalenceViolation(
            "a placement must keep one task's repository resources in a single "
            f"workspace replica, found {sorted(workspaces)}"
        )

    abstract = tuple(sorted(name for name, _ in repository))
    if len(set(abstract)) != len(abstract):
        raise EquivalenceViolation("a placement must not repeat a repository resource")

    return Projection(
        repo_resources=abstract,
        required_tests=demand.required_tests,
        workspace_id=workspaces.pop(),
        worker_id=workers[0],
    )


def assert_equivalent(resources: Iterable[str], demand: TaskDemand) -> Projection:
    """Project and enforce ``pi_i(a) = D_i``, reporting the exact difference."""

    projection = project(resources, demand)
    if projection.repo_resources != demand.repo_resources:
        added = sorted(set(projection.repo_resources) - set(demand.repo_resources))
        dropped = sorted(set(demand.repo_resources) - set(projection.repo_resources))
        raise EquivalenceViolation(
            f"task {demand.task_id}: pi_i(a) != D_i; added={added} dropped={dropped}"
        )
    if projection.required_tests != demand.required_tests:
        raise EquivalenceViolation(
            f"task {demand.task_id}: required tests were altered by the placement"
        )
    return projection


def validate_candidate_set(
    demand: TaskDemand, placements: Sequence[Placement]
) -> tuple[Projection, ...]:
    """Check every candidate of one task and return their projections.

    Also enforces that placements are distinct and lexicographically ordered, so a
    manifest cannot encode a different enumeration than the frozen one.
    """

    if not placements:
        raise EquivalenceViolation(
            f"task {demand.task_id}: candidate set is empty; a task must have at least "
            "one feasible placement"
        )
    keys = [placement.sort_key for placement in placements]
    if len(set(keys)) != len(keys):
        raise EquivalenceViolation(f"task {demand.task_id}: duplicate placements")
    if keys != sorted(keys):
        raise EquivalenceViolation(
            f"task {demand.task_id}: placements are not in lexicographic "
            "(workspace_id, worker_id) order"
        )
    return tuple(
        assert_equivalent(placement.resources(demand), demand) for placement in placements
    )
