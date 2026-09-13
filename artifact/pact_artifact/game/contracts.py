"""Storage-independent contracts consumed by the PACT core."""

from __future__ import annotations

from typing import Iterable, Protocol, runtime_checkable

from .types import ResourceId


@runtime_checkable
class InteractionGraph(Protocol):
    """Semantic view of the symmetric resource-interaction graph.

    Implementations must return non-negative finite values.  ``weight`` must be
    symmetric and must return zero for a missing cross-resource edge.
    ``collision_weight`` represents ``h(r, r) = kappa_r``.
    """

    def neighbors(self, resource: ResourceId) -> Iterable[ResourceId]:
        """Return resources joined to ``resource`` by cross-resource edges."""

        ...

    def weight(self, left: ResourceId, right: ResourceId) -> float:
        """Return ``w_left,right`` or zero when the edge is absent."""

        ...

    def collision_weight(self, resource: ResourceId) -> float:
        """Return the direct-collision weight ``kappa_resource``."""

        ...


@runtime_checkable
class DelayProvider(Protocol):
    """Semantic view of per-resource delay functions ``d_r(k)``.

    Implementations accept non-negative occupancies and return finite,
    non-negative delay values.  The game model requires each resource's values
    to be nondecreasing with occupancy but assumes no particular formula.
    """

    def delay(self, resource: ResourceId, occupancy: int) -> float:
        """Evaluate ``d_resource(occupancy)``."""

        ...
