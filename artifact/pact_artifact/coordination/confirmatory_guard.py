"""Fail-closed guard preventing accidental execution of frozen primary inputs."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Iterable


DEFAULT_CONFIRMATORY_INDEX = Path(
    "artifact/interaction_graph_v2/workload_revision_v2/"
    "episode_manifests_confirmatory_v2_20260916/confirmatory_manifest_index.parquet"
)
DEFAULT_CONFIRMATORY_INDEXES = (
    DEFAULT_CONFIRMATORY_INDEX,
    Path(
        "artifact/interaction_graph_v2/workload_revision_v2/"
        "episode_manifests_confirmatory_v3_20260916/confirmatory_manifest_index.parquet"
    ),
)


class ConfirmatoryExecutionBlocked(RuntimeError):
    """Raised before a method is invoked for a protected manifest."""


def _rows(index_path: Path) -> Iterable[dict[str, Any]]:
    if index_path.suffix.lower() == ".parquet":
        import pyarrow.parquet as pq

        yield from pq.read_table(index_path).to_pylist()
        return
    with index_path.open("r", encoding="utf-8") as stream:
        for line in stream:
            if line.strip():
                yield json.loads(line)


def assert_execution_allowed(
    manifest_id: str,
    manifest_checksum: str,
    index_path: str | Path = DEFAULT_CONFIRMATORY_INDEX,
    *,
    allow_confirmatory: bool = False,
) -> None:
    """Reject a protected ID/checksum unless an explicit execution mode is enabled."""

    if allow_confirmatory:
        return
    index = Path(index_path)
    indexes = DEFAULT_CONFIRMATORY_INDEXES if index == DEFAULT_CONFIRMATORY_INDEX else (index,)
    for protected_index in indexes:
        if not protected_index.exists():
            continue
        for row in _rows(protected_index):
            if row.get("manifest_id") == manifest_id or row.get("sha256") == manifest_checksum:
                raise ConfirmatoryExecutionBlocked(
                    f"confirmatory manifest {manifest_id!r} is execution-protected; "
                    "use an explicit future confirmatory-execution mode"
                )
