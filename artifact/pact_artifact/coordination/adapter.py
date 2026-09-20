"""Manifest + parameters -> ``CoordinationInstance``.

This is the only place a frozen episode becomes a runnable problem, so it is also the
only place the interaction lift of ``docs/PLAN.md`` section 3.1.1 is implemented:

```text
h((r, w), (s, w')) = h_abs(r, s)  if w = w';  otherwise 0
```

Validation workers interact only through occupancy delay, never through ``h``, so their
collision weight is zero.  The adapter re-derives nothing about the game: it maps frozen
inputs onto the pure core, and every method receives the identical instance.
"""

from __future__ import annotations

from dataclasses import dataclass
import math
from itertools import combinations
from typing import Iterable, Mapping

from ..game import (
    AgentId,
    Allocation,
    Bundle,
    CandidateSet,
    GameConfig,
    ResourceId,
)
from .contracts import CoordinationInstance
from .parameters import Parameters
from .runtime import RuntimeRunSpec, validate_activation_order
from .workload.demand import (
    is_repo_resource,
    is_worker_resource,
    parse_repo_resource,
)
from .workload.manifest import EpisodeManifest
from .workload.placement import Placement
from .workload.routable import AbstractInteraction


class LiftedInteractionGraph:
    """The concrete-resource lift of the manifest's abstract interaction."""

    def __init__(self, interaction: AbstractInteraction, resources: Iterable[str]) -> None:
        self._interaction = interaction
        self._by_workspace: dict[int, set[str]] = {}
        for resource in resources:
            if not is_repo_resource(resource):
                continue
            abstract, workspace = parse_repo_resource(resource)
            self._by_workspace.setdefault(workspace, set()).add(abstract)

    def neighbors(self, resource: ResourceId) -> tuple[ResourceId, ...]:
        value = resource.value
        if not is_repo_resource(value):
            return ()
        abstract, workspace = parse_repo_resource(value)
        found = []
        for other in sorted(self._by_workspace.get(workspace, ())):
            if other == abstract:
                continue
            if self._interaction.weight(abstract, other) > 0:
                found.append(ResourceId(f"repo:{other}@w{workspace}"))
        return tuple(found)

    def weight(self, left: ResourceId, right: ResourceId) -> float:
        left_value, right_value = left.value, right.value
        if not (is_repo_resource(left_value) and is_repo_resource(right_value)):
            return 0.0
        left_abstract, left_workspace = parse_repo_resource(left_value)
        right_abstract, right_workspace = parse_repo_resource(right_value)
        if left_workspace != right_workspace:
            return 0.0
        return self._interaction.weight(left_abstract, right_abstract)

    def collision_weight(self, resource: ResourceId) -> float:
        value = resource.value
        if is_worker_resource(value):
            # Workers contend through occupancy delay only (PLAN 3.1.1).
            return 0.0
        abstract, _ = parse_repo_resource(value)
        return self._interaction.collision(abstract)


@dataclass(frozen=True)
class AdaptedEpisode:
    """A runnable episode plus the lookups an event writer and evaluator need."""

    instance: CoordinationInstance
    manifest: EpisodeManifest
    parameters: Parameters
    placement_of: Mapping[tuple[str, str], Placement]
    runtime_spec: RuntimeRunSpec | None = None
    manifest_file_checksum: str | None = None

    @property
    def task_ids(self) -> tuple[str, ...]:
        return tuple(agent.value for agent in self.instance.activation_order)

    def action_id(self, placement: Placement) -> str:
        return action_id(placement)

    def placement_for(self, task_id: str, bundle: Bundle) -> Placement:
        return self.placement_of[(task_id, bundle_key(bundle))]


def action_id(placement: Placement) -> str:
    """Canonical action identifier used in traces: ``w<workspace>/v<worker>``."""

    return f"w{placement.workspace_id}/v{placement.worker_id}"


def bundle_key(bundle: Bundle) -> str:
    return "|".join(resource.value for resource in bundle)


def adapt(
    manifest: EpisodeManifest,
    parameters: Parameters,
    *,
    runtime_spec: RuntimeRunSpec | None = None,
) -> AdaptedEpisode:
    """Build the shared instance every method runs against.

    The manifest-to-parameters binding is checked here rather than only in a script, so
    no caller can pair a frozen confirmatory workload with a parameter set it was not
    frozen against.
    """

    if not isinstance(runtime_spec, RuntimeRunSpec):
        raise TypeError("runtime_spec is required for the new runtime protocol")
    manifest.validate()
    manifest.require_parameters_binding(parameters.file_checksum)
    validate_activation_order(runtime_spec.activation_order, tuple(manifest.demands()))
    if not math.isclose(runtime_spec.gamma, parameters.gamma, rel_tol=1e-12, abs_tol=1e-12):
        raise ValueError(
            f"runtime gamma {runtime_spec.gamma} does not match loaded parameters "
            f"gamma {parameters.gamma}"
        )

    candidates: dict[AgentId, CandidateSet] = {}
    initial: dict[AgentId, Bundle] = {}
    placement_of: dict[tuple[str, str], Placement] = {}
    all_resources: set[str] = set()

    for entry in manifest.tasks:
        agent = AgentId(entry.demand.task_id)
        bundles = []
        for placement in entry.placements:
            resources = placement.resources(entry.demand)
            all_resources.update(resources)
            bundle = Bundle(ResourceId(value) for value in resources)
            bundles.append(bundle)
            placement_of[(entry.demand.task_id, bundle_key(bundle))] = placement
        candidates[agent] = CandidateSet(bundles)
        # The first placement in lexicographic order is the frozen starting point, so
        # every method begins from the same allocation.
        initial[agent] = candidates[agent].bundles[0]

    graph = LiftedInteractionGraph(manifest.interaction, sorted(all_resources))
    demands = manifest.demands()
    task_interactions = {
        (AgentId(left), AgentId(right)): manifest.interaction.pair_weight(
            demands[left], demands[right]
        )
        for left, right in combinations(sorted(demands), 2)
    }
    instance = CoordinationInstance(
        candidates=candidates,
        initial_allocation=Allocation(initial),
        graph=graph,
        delays=parameters.delay_provider(),
        game_config=GameConfig(gamma=parameters.gamma),
        activation_order=tuple(AgentId(task_id) for task_id in runtime_spec.activation_order),
        task_interactions=task_interactions,
    )
    return AdaptedEpisode(
        instance=instance,
        manifest=manifest,
        parameters=parameters,
        placement_of=placement_of,
        runtime_spec=runtime_spec,
    )


def adapt_legacy(manifest: EpisodeManifest, parameters: Parameters) -> AdaptedEpisode:
    """Explicit compatibility adapter for pre-runtime-protocol callers and tests."""

    from .runtime import RuntimeRunSpec

    legacy = RuntimeRunSpec(
        protocol_version="legacy-compatibility-v1",
        seed_namespace="legacy-manifest",
        seed_slot=0,
        effective_seed=manifest.seed,
        activation_order=tuple(manifest.activation_order),
        method_id="legacy",
        gamma=parameters.gamma,
        solver_config={},
    )
    return adapt(manifest, parameters, runtime_spec=legacy)
