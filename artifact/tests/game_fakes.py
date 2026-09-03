"""Small storage-free providers used by Core PACT unit tests."""

from __future__ import annotations

from collections.abc import Mapping

from src.game import ResourceId


class InMemoryInteractionGraph:
    def __init__(
        self,
        *,
        edges: Mapping[tuple[ResourceId, ResourceId], float] | None = None,
        collisions: Mapping[ResourceId, float] | None = None,
    ) -> None:
        self._edges = dict(edges or {})
        self._collisions = dict(collisions or {})

    def neighbors(self, resource: ResourceId) -> tuple[ResourceId, ...]:
        adjacent = {
            right
            for (left, right), weight in self._edges.items()
            if left == resource and weight != 0
        }
        return tuple(sorted(adjacent))

    def weight(self, left: ResourceId, right: ResourceId) -> float:
        return self._edges.get((left, right), 0.0)

    def collision_weight(self, resource: ResourceId) -> float:
        return self._collisions.get(resource, 0.0)


class LinearDelayProvider:
    def __init__(self, slope: float, intercept: float = 0.0) -> None:
        self.slope = slope
        self.intercept = intercept

    def delay(self, resource: ResourceId, occupancy: int) -> float:
        return self.slope * occupancy + self.intercept


class TableDelayProvider:
    def __init__(self, values: Mapping[ResourceId, tuple[float, ...]]) -> None:
        self._values = dict(values)

    def delay(self, resource: ResourceId, occupancy: int) -> float:
        return self._values[resource][occupancy]
