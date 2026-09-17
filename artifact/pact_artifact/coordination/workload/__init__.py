"""Decision D1 workload construction: demand, placements, validation, routability.

The vertical slice of ``docs/PLAN.md`` section 3.1.1, in dependency order:

```text
TaskDemand (D_i)
  -> CandidateGeneration / ReplicaTopology
    -> generate_candidates  -> A_i as placements
      -> validate_candidate_set  (pi_i(a) = D_i, closure condition 2)
        -> routable_conflict     (closure condition 5)
          -> EpisodeManifest     (closure condition 1)
```

Nothing here reads a method, a price or a delay: this module produces the frozen input
that every method consumes unchanged.
"""

from .demand import (
    GRANULARITIES,
    TaskDemand,
    is_repo_resource,
    is_worker_resource,
    parse_repo_resource,
    parse_worker_resource,
    repo_resource_id,
    worker_resource_id,
)
from .manifest import (
    MANIFEST_SCHEMA_VERSION,
    EpisodeManifest,
    TaskEntry,
    build_manifest,
    resolve_manifest_path,
)
from .placement import (
    GENERATOR_NAME,
    MAX_PLACEMENTS_PRIMARY,
    MAX_PLACEMENTS_SENSITIVITY,
    GENERATOR_VERSION,
    PRIMARY_WORKSPACE_REPLICAS,
    SENSITIVITY_WORKSPACE_REPLICAS,
    CandidateGeneration,
    Placement,
    ReplicaTopology,
    generate_candidates,
)
from .projection import (
    EquivalenceViolation,
    Projection,
    assert_equivalent,
    project,
    validate_candidate_set,
)
from .routable import (
    AbstractInteraction,
    RoutableConflictReport,
    pair_conflict,
    routable_conflict,
)

__all__ = [
    "GRANULARITIES",
    "GENERATOR_NAME",
    "GENERATOR_VERSION",
    "MAX_PLACEMENTS_PRIMARY",
    "MAX_PLACEMENTS_SENSITIVITY",
    "MANIFEST_SCHEMA_VERSION",
    "PRIMARY_WORKSPACE_REPLICAS",
    "SENSITIVITY_WORKSPACE_REPLICAS",
    "AbstractInteraction",
    "CandidateGeneration",
    "EpisodeManifest",
    "EquivalenceViolation",
    "Placement",
    "Projection",
    "ReplicaTopology",
    "RoutableConflictReport",
    "TaskDemand",
    "TaskEntry",
    "assert_equivalent",
    "build_manifest",
    "generate_candidates",
    "is_repo_resource",
    "is_worker_resource",
    "pair_conflict",
    "parse_repo_resource",
    "parse_worker_resource",
    "project",
    "repo_resource_id",
    "routable_conflict",
    "resolve_manifest_path",
    "validate_candidate_set",
    "worker_resource_id",
]
