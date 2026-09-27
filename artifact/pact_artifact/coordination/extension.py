"""Additive established-baseline execution helpers.

This module intentionally does not participate in ``iter_protocol_cells``.  It reuses
the loaded protocol's manifests, gamma, activation order, and seed derivation while
keeping the frozen primary cell plan untouched.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Iterable, Mapping

from .adapter import AdaptedEpisode, adapt
from .methods import EXTENSION_METHODS, METHODS
from .parameters import Parameters
from .protocol import RuntimeProtocol
from .runtime import RuntimeRunSpec
from .workload.manifest import EpisodeManifest


def extension_method_names() -> tuple[str, ...]:
    return tuple((*METHODS.keys(), *EXTENSION_METHODS.keys()))


def extension_episode(
    manifest: EpisodeManifest,
    parameters: Parameters,
    protocol: RuntimeProtocol,
    *,
    method_id: str,
    seed_slot: int = 0,
    repetition_index: int = 0,
    solver_config: Mapping[str, Any] | None = None,
) -> AdaptedEpisode:
    """Adapt one unchanged manifest for a primary or established method."""

    if method_id not in METHODS and method_id not in EXTENSION_METHODS:
        raise ValueError(f"unknown extension method: {method_id}")
    spec = RuntimeRunSpec.from_protocol(
        protocol,
        episode_id=manifest.episode_id,
        task_ids=tuple(manifest.demands()),
        method_id=method_id,
        gamma=parameters.gamma,
        seed_slot=seed_slot,
        repetition_index=repetition_index,
        solver_config=solver_config,
    )
    return adapt(manifest, parameters, runtime_spec=spec)


def extension_output_path(
    root: str | Path,
    episode_id: str,
    method_id: str,
    *,
    gamma: float | None = None,
    seed_slot: int | None = None,
    repetition_index: int | None = None,
) -> Path:
    if gamma is None or seed_slot is None or repetition_index is None:
        destination = Path(root) / episode_id / f"{method_id}.jsonl"
    else:
        destination = (
            Path(root)
            / episode_id
            / method_id
            / f"gamma-{gamma:g}"
            / f"slot-{seed_slot}"
            / f"rep-{repetition_index}"
            / "events.jsonl"
        )
    destination.parent.mkdir(parents=True, exist_ok=True)
    return destination


def validate_extension_output_root(root: str | Path, *, repo_root: str | Path | None = None) -> Path:
    """Reject output locations that could contaminate frozen evidence.

    Extension traces must live in a separate namespace.  In particular, merely
    choosing a subdirectory below ``artifact/results`` is not isolation: that
    tree contains confirmatory outputs and is therefore protected wholesale.
    """

    destination = Path(root).expanduser().resolve()
    if not destination.name:
        raise ValueError("extension output root must name a directory")
    base = Path(repo_root).resolve() if repo_root is not None else Path.cwd().resolve()
    protected = {
        (base / "artifact" / "results").resolve(),
        (base / "results").resolve(),
        (base / "artifact" / "data" / "confirmatory_v6_frozen").resolve(),
    }
    for candidate in protected:
        try:
            destination.relative_to(candidate)
        except ValueError:
            continue
        raise ValueError(f"extension output root is inside protected evidence: {destination}")
    if any(part.lower() in {"confirmatory", "frozen-release", "frozen_release"} for part in destination.parts):
        raise ValueError(f"extension output root has a protected path component: {destination}")
    return destination


__all__ = [
    "extension_episode",
    "extension_method_names",
    "extension_output_path",
    "validate_extension_output_root",
]
