"""Immutable domain types for the PACT game model.

Identifiers are intentionally opaque.  The core may compare and store them, but
must not infer repository, resource-kind, or path semantics from their values.
"""

from __future__ import annotations

from dataclasses import dataclass
from types import MappingProxyType
from typing import Iterable, Iterator, Mapping


def _validate_identifier(value: str, label: str) -> None:
    if not isinstance(value, str):
        raise TypeError(f"{label} must be a string")
    if not value.strip():
        raise ValueError(f"{label} must not be empty")


@dataclass(frozen=True, order=True)
class ResourceId:
    value: str

    def __post_init__(self) -> None:
        _validate_identifier(self.value, "ResourceId")


@dataclass(frozen=True, order=True)
class AgentId:
    value: str

    def __post_init__(self) -> None:
        _validate_identifier(self.value, "AgentId")


@dataclass(frozen=True, order=True)
class TaskId:
    value: str

    def __post_init__(self) -> None:
        _validate_identifier(self.value, "TaskId")


@dataclass(frozen=True)
class Bundle:
    """One feasible action ``a_i``: an immutable subset of resources."""

    resources: frozenset[ResourceId]

    def __init__(self, resources: Iterable[ResourceId] = ()) -> None:
        normalized = frozenset(resources)
        if not all(isinstance(resource, ResourceId) for resource in normalized):
            raise TypeError("Bundle entries must be ResourceId values")
        object.__setattr__(self, "resources", normalized)

    @property
    def sort_key(self) -> tuple[str, ...]:
        return tuple(resource.value for resource in sorted(self.resources))

    def __iter__(self) -> Iterator[ResourceId]:
        return iter(sorted(self.resources))

    def __contains__(self, resource: object) -> bool:
        return resource in self.resources

    def __len__(self) -> int:
        return len(self.resources)


@dataclass(frozen=True)
class CandidateSet:
    """Finite, non-empty, deterministically ordered feasible set ``A_i``.

    Candidate construction belongs to an upstream benchmark or data adapter;
    the core only validates and consumes the supplied feasible bundles.
    """

    bundles: tuple[Bundle, ...]

    def __init__(self, bundles: Iterable[Bundle]) -> None:
        supplied = tuple(bundles)
        if not all(isinstance(bundle, Bundle) for bundle in supplied):
            raise TypeError("CandidateSet entries must be Bundle values")
        normalized = tuple(sorted(set(supplied), key=lambda bundle: bundle.sort_key))
        if not normalized:
            raise ValueError("CandidateSet must contain at least one bundle")
        object.__setattr__(self, "bundles", normalized)

    def __iter__(self) -> Iterator[Bundle]:
        return iter(self.bundles)

    def __contains__(self, bundle: object) -> bool:
        return bundle in self.bundles

    def __len__(self) -> int:
        return len(self.bundles)


@dataclass(frozen=True, init=False)
class Allocation:
    """Immutable joint action mapping every participating agent to a bundle."""

    _bundles: Mapping[AgentId, Bundle]

    def __init__(self, bundles: Mapping[AgentId, Bundle]) -> None:
        copied = dict(bundles)
        if not all(isinstance(agent, AgentId) for agent in copied):
            raise TypeError("Allocation keys must be AgentId values")
        if not all(isinstance(bundle, Bundle) for bundle in copied.values()):
            raise TypeError("Allocation values must be Bundle values")
        object.__setattr__(self, "_bundles", MappingProxyType(copied))

    @property
    def agents(self) -> tuple[AgentId, ...]:
        return tuple(sorted(self._bundles))

    def bundle_of(self, agent: AgentId) -> Bundle:
        return self._bundles[agent]

    def items(self) -> Iterator[tuple[AgentId, Bundle]]:
        for agent in self.agents:
            yield agent, self._bundles[agent]

    def with_bundle(self, agent: AgentId, bundle: Bundle) -> Allocation:
        if agent not in self._bundles:
            raise KeyError(agent)
        if not isinstance(bundle, Bundle):
            raise TypeError("bundle must be a Bundle")
        updated = dict(self._bundles)
        updated[agent] = bundle
        return Allocation(updated)
