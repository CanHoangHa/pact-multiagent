from __future__ import annotations

from pathlib import Path

from pact_artifact.data.benchmark.concurrent_swe.release_paths import (
    CURRENT_CANDIDATE_RELEASE_TARGET,
    LEGACY_CANDIDATE_RELEASE_TARGET,
    canonical_candidate_path,
    resolve_candidate_path,
)


def test_legacy_candidate_path_canonicalizes_to_v3():
    path = f"{LEGACY_CANDIDATE_RELEASE_TARGET}/primary/episode.json"

    assert canonical_candidate_path(path) == (
        f"{CURRENT_CANDIDATE_RELEASE_TARGET}/primary/episode.json"
    )


def test_source_v3_candidate_path_canonicalizes_to_blueprint_data_root():
    source = "artifact/interaction_graph_v3/workload_revision_v3/"
    path = f"{source}episode_manifests_candidate_v3_20260916/primary/episode.json"
    assert canonical_candidate_path(path) == (
        f"{CURRENT_CANDIDATE_RELEASE_TARGET}/primary/episode.json"
    )


def test_resolver_prefers_v3_file_for_legacy_index_path(tmp_path):
    relative = f"{LEGACY_CANDIDATE_RELEASE_TARGET}/primary/episode.json"
    canonical = tmp_path / canonical_candidate_path(relative)
    canonical.parent.mkdir(parents=True)
    canonical.write_text("v3", encoding="utf-8")

    resolved = resolve_candidate_path(tmp_path, relative)

    assert resolved == (canonical, canonical_candidate_path(relative))


def test_resolver_rejects_legacy_fallback_by_default(tmp_path):
    relative = f"{LEGACY_CANDIDATE_RELEASE_TARGET}/primary/episode.json"
    legacy = tmp_path / relative
    legacy.parent.mkdir(parents=True)
    legacy.write_text("legacy", encoding="utf-8")

    import pytest

    with pytest.raises(FileNotFoundError, match="candidate manifest does not exist"):
        resolve_candidate_path(tmp_path, relative)


def test_resolver_uses_legacy_fallback_only_when_explicit(tmp_path):
    relative = f"{LEGACY_CANDIDATE_RELEASE_TARGET}/primary/episode.json"
    legacy = tmp_path / relative
    legacy.parent.mkdir(parents=True)
    legacy.write_text("legacy", encoding="utf-8")

    assert resolve_candidate_path(tmp_path, relative, allow_legacy=True) == (legacy, relative)


def test_resolver_falls_back_from_canonical_v3_spelling(tmp_path):
    relative = f"{CURRENT_CANDIDATE_RELEASE_TARGET}/primary/episode.json"
    legacy = tmp_path / f"{LEGACY_CANDIDATE_RELEASE_TARGET}/primary/episode.json"
    legacy.parent.mkdir(parents=True)
    legacy.write_text("legacy", encoding="utf-8")

    import pytest

    with pytest.raises(FileNotFoundError, match="candidate manifest does not exist"):
        resolve_candidate_path(tmp_path, relative)

    assert resolve_candidate_path(tmp_path, relative, allow_legacy=True) == (
        legacy,
        f"{LEGACY_CANDIDATE_RELEASE_TARGET}/primary/episode.json",
    )
