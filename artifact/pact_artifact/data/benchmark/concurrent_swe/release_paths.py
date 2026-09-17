"""Canonical candidate-release paths for the Blueprint data layout.

The checked-in benchmark layout owns active manifests under ``data/manifests``.
The former interaction-graph release namespaces remain readable only as explicit
compatibility inputs; they are never selected as the operational path.
"""

from __future__ import annotations

from pathlib import Path


CURRENT_CANDIDATE_RELEASE_TARGET = (
    "artifact/data/manifests/main/episode_manifests_candidate_v3_20260916"
)
SOURCE_CANDIDATE_RELEASE_TARGET = (
    "artifact/interaction_graph_v3/workload_revision_v3/"
    "episode_manifests_candidate_v3_20260916"
)
LEGACY_CANDIDATE_RELEASE_TARGET = (
    "artifact/interaction_graph_v2/workload_revision_v2/"
    "episode_manifests_candidate_v3_20260916"
)


def canonical_candidate_path(raw_path: str) -> str:
    """Return the canonical v3 spelling for a candidate release path."""

    normalized = str(raw_path).replace("\\", "/")
    if normalized in {
        SOURCE_CANDIDATE_RELEASE_TARGET,
        LEGACY_CANDIDATE_RELEASE_TARGET,
    }:
        return CURRENT_CANDIDATE_RELEASE_TARGET
    for old_prefix in (
        SOURCE_CANDIDATE_RELEASE_TARGET,
        LEGACY_CANDIDATE_RELEASE_TARGET,
    ):
        old_prefix += "/"
        if normalized.startswith(old_prefix):
            return f"{CURRENT_CANDIDATE_RELEASE_TARGET}/{normalized[len(old_prefix):]}"
    return normalized


def _relative_path(root: Path, relative: str) -> Path:
    candidate = (root / Path(relative)).resolve()
    root_resolved = root.resolve()
    try:
        candidate.relative_to(root_resolved)
    except ValueError as error:
        raise ValueError(f"candidate manifest path escapes repository root: {relative}") from error
    return candidate


def resolve_candidate_path(
    root: Path, raw_path: str, *, allow_legacy: bool = False
) -> tuple[Path, str]:
    """Resolve a candidate path, with legacy fallback only when explicit."""

    normalized = str(raw_path).replace("\\", "/")
    canonical = canonical_candidate_path(normalized)
    canonical_path = _relative_path(root, canonical)
    if canonical_path.is_file():
        return canonical_path, canonical

    if not allow_legacy:
        raise FileNotFoundError(f"candidate manifest does not exist: {normalized}")

    relative_tail = None
    if canonical.startswith(CURRENT_CANDIDATE_RELEASE_TARGET + "/"):
        relative_tail = canonical[len(CURRENT_CANDIDATE_RELEASE_TARGET) + 1:]
    if relative_tail is not None:
        for old_root in (
            SOURCE_CANDIDATE_RELEASE_TARGET,
            LEGACY_CANDIDATE_RELEASE_TARGET,
        ):
            legacy = f"{old_root}/{relative_tail}"
            legacy_path = _relative_path(root, legacy)
            if legacy_path.is_file():
                return legacy_path, legacy
    else:
        legacy_path = _relative_path(root, normalized)
        if legacy_path.is_file():
            return legacy_path, normalized

    raise FileNotFoundError(f"candidate manifest does not exist: {normalized}")
