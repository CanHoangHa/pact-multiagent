"""Record manifest-release supersession without changing historical releases."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Mapping


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def write_supersession_report(
    *,
    destination: str | Path,
    old_candidate_index: str | Path,
    old_confirmatory_index: str | Path,
    source_artifacts: Mapping[str, str | Path],
) -> dict[str, Any]:
    """Write a new audit record and leave all historical inputs untouched."""

    old_candidate_index = Path(old_candidate_index)
    old_confirmatory_index = Path(old_confirmatory_index)
    sources = {name: Path(path) for name, path in source_artifacts.items()}
    report = {
        "schema": "pact.swesmith-manifest-release-supersession/v1",
        "status": "SUPERSEDES_V2",
        "supersedes": {
            "candidate_index": {
                "path": old_candidate_index.as_posix(),
                "sha256": _sha256(old_candidate_index),
            },
            "confirmatory_index": {
                "path": old_confirmatory_index.as_posix(),
                "sha256": _sha256(old_confirmatory_index),
            },
        },
        "root_cause": {
            "code": "build_episode_manifests.py:topology_by_level",
            "defect": "episode-specific topology collapsed by capacity level",
            "affected_primary_manifests": 746,
            "affected_candidate_manifests": 6714,
            "affected_all_release_manifests": 6714,
            "primary_serialized_topology": {"workspace_replicas": 2, "validation_workers": 8},
        },
        "scientific_inputs": {
            "unchanged": True,
            "artifacts": {
                name: {"path": path.as_posix(), "sha256": _sha256(path)}
                for name, path in sources.items()
            },
        },
        "execution": {
            "confirmatory_execution_occurred": False,
            "historical_releases_modified": False,
        },
        "statement": (
            "v2 candidate and confirmatory releases are preserved byte-for-byte and "
            "superseded by a new manifest release generated from unchanged scientific inputs."
        ),
    }
    destination = Path(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(json.dumps(report, sort_keys=True, indent=2) + "\n", encoding="utf-8")
    return report
