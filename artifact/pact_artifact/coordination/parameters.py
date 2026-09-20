"""Frozen modelling parameters and the delay provider they define.

``docs/PLAN.md`` section 3.4 requires one ``artifact/configs/parameters.yaml``,
referenced by checksum from every episode manifest and every trace.  This module loads
it, validates it, exposes its checksum, and builds the class-based
:class:`AffineDelayProvider` the game core consumes.

Delays are assigned per resource *class*, never per instance: a file is a
``repository_resource`` and a validation worker is a ``validation_worker``, and the
class is read from the canonical resource identifier rather than supplied by a caller,
so no method can give itself a cheaper delay curve.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
from typing import Any, Mapping

import yaml

from ..game import ResourceId
from .workload.demand import is_repo_resource, is_worker_resource

#: Default location, relative to the repository root.
DEFAULT_PARAMETERS_PATH = Path("artifact/configs/parameters.yaml")

REPOSITORY_CLASS = "repository_resource"
WORKER_CLASS = "validation_worker"
CHARGED_CLASSES = (REPOSITORY_CLASS, WORKER_CLASS)


@dataclass(frozen=True)
class DelayClass:
    """``d_r(k) = alpha * k + beta`` for one resource class."""

    alpha: float
    beta: float

    def __post_init__(self) -> None:
        for value, label in ((self.alpha, "alpha"), (self.beta, "beta")):
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise TypeError(f"{label} must be a real number")
            if value < 0:
                raise ValueError(f"{label} must be non-negative")

    def at(self, occupancy: int) -> float:
        return self.alpha * occupancy + self.beta


class AffineDelayProvider:
    """Class-based :class:`DelayProvider`; the class comes from the resource id."""

    def __init__(self, classes: Mapping[str, DelayClass]) -> None:
        missing = set(CHARGED_CLASSES) - set(classes)
        if missing:
            raise ValueError(f"delay classes are missing {sorted(missing)}")
        self._classes = dict(classes)

    def classify(self, resource: ResourceId) -> str:
        if is_repo_resource(resource.value):
            return REPOSITORY_CLASS
        if is_worker_resource(resource.value):
            return WORKER_CLASS
        raise ValueError(
            f"{resource.value!r} is not a canonical resource identifier, so it has no "
            "delay class"
        )

    def delay(self, resource: ResourceId, occupancy: int) -> float:
        return self._classes[self.classify(resource)].at(occupancy)


@dataclass(frozen=True)
class Parameters:
    """The frozen parameter set, with the checksum every artifact references."""

    version: int
    delay_classes: Mapping[str, DelayClass]
    gamma: float
    gamma_sweep: tuple[float, ...]
    charged_classes: tuple[str, ...]
    excluded_classes: tuple[str, ...]
    file_checksum: str
    source_path: str

    def __post_init__(self) -> None:
        """Freeze every value consumed by the adapter and solver.

        ``frozen=True`` only protects the dataclass slots.  The delay-class
        mapping is part of the effective parameter identity, so retaining the
        loader's mutable dict here would allow the effective checksum and the
        values consumed by ``delay_provider`` to diverge after verification.
        """

        object.__setattr__(self, "delay_classes", MappingProxyType(dict(self.delay_classes)))
        object.__setattr__(self, "gamma_sweep", tuple(self.gamma_sweep))
        object.__setattr__(self, "charged_classes", tuple(self.charged_classes))
        object.__setattr__(self, "excluded_classes", tuple(self.excluded_classes))

    @property
    def checksum(self) -> str:
        """Identity of the *effective* parameter set, not just of the file.

        A sweep point overrides gamma without changing a byte of the YAML, so a
        file-only digest would make two runs at different exchange rates
        indistinguishable in their traces.  This digest covers the file digest and every
        effective value derived from it.
        """

        payload = json.dumps(
            {
                "version": self.version,
                "gamma": self.gamma,
                "delay_classes": {
                    name: [value.alpha, value.beta]
                    for name, value in sorted(self.delay_classes.items())
                },
                "charged_classes": list(self.charged_classes),
            },
            sort_keys=True,
            separators=(",", ":"),
        )
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()

    def delay_provider(self) -> AffineDelayProvider:
        return AffineDelayProvider(self.delay_classes)

    def to_json(self) -> dict[str, Any]:
        return {
            "version": self.version,
            "checksum": self.checksum,
            "file_checksum": self.file_checksum,
            "source_path": self.source_path,
            "gamma": self.gamma,
            "gamma_sweep": list(self.gamma_sweep),
            "delay_classes": {
                name: {"alpha": value.alpha, "beta": value.beta}
                for name, value in sorted(self.delay_classes.items())
            },
            "charged_classes": list(self.charged_classes),
            "excluded_classes": list(self.excluded_classes),
        }


def load_parameters(
    path: str | Path = DEFAULT_PARAMETERS_PATH, *, gamma: float | None = None
) -> Parameters:
    """Load and validate the frozen parameters.

    ``gamma`` overrides the primary value for a pre-registered sweep point; the override
    must be a member of the declared sweep, so a run cannot quietly use an unregistered
    exchange rate.  ``file_checksum`` names the YAML; ``checksum`` names the effective
    parameter set including the override, and it is the one traces carry.
    """

    source = Path(path)
    raw_bytes = source.read_bytes()
    canonical_bytes = raw_bytes.replace(b"\r\n", b"\n").replace(b"\r", b"\n")
    payload = yaml.safe_load(canonical_bytes.decode("utf-8"))
    if not isinstance(payload, Mapping):
        raise ValueError(f"{source} must contain a mapping")

    version = payload.get("version")
    if version != 1:
        raise ValueError(f"unsupported parameters version {version!r}; expected 1")

    delay_section = payload.get("delay") or {}
    if delay_section.get("family") != "affine":
        raise ValueError("only the affine delay family is frozen")
    classes = {
        name: DelayClass(alpha=float(values["alpha"]), beta=float(values["beta"]))
        for name, values in (delay_section.get("classes") or {}).items()
    }

    gamma_section = payload.get("gamma") or {}
    primary = float(gamma_section.get("primary"))
    sweep = tuple(float(value) for value in gamma_section.get("sweep") or ())
    if primary < 0:
        raise ValueError("gamma must be non-negative")
    if primary not in sweep:
        raise ValueError(
            "the primary gamma must be one of the pre-registered sweep points so the "
            "main table and the robustness figure share a point"
        )
    effective = primary if gamma is None else float(gamma)
    if effective not in sweep:
        raise ValueError(
            f"gamma={effective} is not a pre-registered sweep point {sweep}; "
            "unregistered exchange rates cannot produce reportable results"
        )

    ontology = payload.get("ontology") or {}
    charged = tuple(ontology.get("charged_classes") or ())
    if set(charged) != set(CHARGED_CLASSES):
        raise ValueError(
            f"charged classes {charged} do not match the frozen set {CHARGED_CLASSES}"
        )
    capacity = payload.get("capacity")
    if not isinstance(capacity, Mapping):
        raise ValueError("capacity must be a mapping")
    expected_capacity = {
        "workspace_replicas_primary": 2,
        "workspace_replicas_sensitivity": [1, 4],
        "validation_worker_multipliers": [0.5, 1.0, 2.0],
    }
    if dict(capacity) != expected_capacity:
        raise ValueError(
            "capacity controls must match the frozen manifest-construction policy"
        )

    return Parameters(
        version=version,
        delay_classes=classes,
        gamma=effective,
        gamma_sweep=sweep,
        charged_classes=charged,
        excluded_classes=tuple(ontology.get("excluded_classes") or ()),
        # Repository checkouts may transport the same YAML with CRLF, LF, or lone CR.
        # Normalize line endings only; comments and all other bytes remain bound.
        file_checksum=hashlib.sha256(canonical_bytes).hexdigest(),
        source_path=str(source).replace("\\", "/"),
    )
