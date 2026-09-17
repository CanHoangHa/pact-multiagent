"""Rebind mutable candidate manifests to an already audited graph release."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import tempfile
from dataclasses import replace
from collections import defaultdict
from pathlib import Path
from typing import Any, Mapping, Sequence

from pact_artifact.coordination.workload.manifest import EpisodeManifest
from pact_artifact.coordination.workload.demand import TaskDemand
from pact_artifact.coordination.workload.placement import Placement
from pact_artifact.coordination.workload.routable import (
    AbstractInteraction,
    routable_conflict,
)
from .workload_revision.core import read_rows, sha256, write_rows


def canonical_lf_sha256(raw: bytes) -> str:
    """Digest the release-index representation without changing on-disk bytes."""

    return hashlib.sha256(raw.replace(b"\r\n", b"\n")).hexdigest()


def assert_candidate_target(path: Path) -> None:
    """Reject immutable confirmatory-v3 release paths before any write."""

    normalized = str(path).replace("\\", "/").lower()
    if "confirmatory_v3" in normalized or "confirmatory-v3" in normalized:
        raise ValueError(
            "candidate graph rebind cannot target the immutable confirmatory-v3 release"
        )


def rebind_manifest(
    manifest: EpisodeManifest,
    graph: Mapping[tuple[str, str], float],
    *,
    graph_provenance: str,
) -> EpisodeManifest:
    """Return a manifest with a new embedded G view and recomputed routability.

    Episode/task identity, candidate topology, construction seed/order, and parameter
    binding are copied unchanged.  The caller supplies the already scoped graph view;
    graph extraction and release validation stay outside this pure transformation.
    """

    interaction = AbstractInteraction(edges=graph, default_collision=1.0)
    return _rebind_with_interaction(
        manifest, interaction, graph_provenance=graph_provenance
    )


def _rebind_with_interaction(
    manifest: EpisodeManifest,
    interaction: AbstractInteraction,
    *,
    graph_provenance: str,
) -> EpisodeManifest:
    routable = routable_conflict(
        manifest.demands(), manifest.candidates(), interaction
    )
    return replace(
        manifest,
        interaction=interaction,
        interaction_provenance=graph_provenance,
        routable=routable,
    )


def rebind_payload(
    payload: Mapping[str, Any],
    interaction: AbstractInteraction,
    *,
    graph_provenance: str,
) -> dict[str, Any]:
    """Rebind JSON without reparsing the old, potentially large embedded G view."""

    demands: dict[str, TaskDemand] = {}
    candidates: dict[str, tuple[Placement, ...]] = {}
    for entry in payload["tasks"]:
        demand = TaskDemand.from_json(entry["task_demand"])
        demands[demand.task_id] = demand
        candidates[demand.task_id] = tuple(
            Placement.from_json(item) for item in entry["candidates"]
        )
    rebound = dict(payload)
    rebound["interaction"] = interaction.to_json()
    rebound["interaction_provenance"] = graph_provenance
    rebound["routable_conflict"] = routable_conflict(
        demands, candidates, interaction
    ).to_json()
    return rebound


def _resolve_path(value: str | Path) -> Path:
    path = Path(value)
    return path.resolve() if path.is_absolute() else (Path.cwd() / path).resolve()


def _graph_inputs(graph_root: Path) -> tuple[Path, Path, dict[str, AbstractInteraction]]:
    report_path = graph_root / "cochange_graph_production_v3_dag_report.json"
    if not report_path.exists():
        raise FileNotFoundError(report_path)
    report = json.loads(report_path.read_text(encoding="utf-8"))
    edge_value = report["outputs"]["edges"]["path"]
    edge_path = _resolve_path(edge_value)
    if not edge_path.exists():
        raise FileNotFoundError(edge_path)
    by_repository: dict[str, dict[tuple[str, str], float]] = defaultdict(dict)
    for row in read_rows(edge_path):
        repository = str(row["repository_id"])
        pair = (str(row["resource_a"]), str(row["resource_b"]))
        value = row.get("weight_candidate")
        if value is None:
            value = row["cochange_jaccard"]
        weight = float(value)
        previous = by_repository[repository].get(pair)
        if previous is not None and previous != weight:
            raise ValueError(f"conflicting G weights for {repository}/{pair}")
        by_repository[repository][pair] = weight
    return report_path, edge_path, {
        repository: AbstractInteraction(edges=edges, default_collision=1.0)
        for repository, edges in by_repository.items()
    }


def _exclusive_json(path: Path, payload: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8", newline="\n") as stream:
        json.dump(payload, stream, sort_keys=True, indent=2, ensure_ascii=False)
        stream.write("\n")


def _atomic_write_bytes(path: Path, payload: bytes) -> None:
    fd, temporary_name = tempfile.mkstemp(
        prefix=f".{path.name}.", suffix=".rebind.tmp", dir=path.parent
    )
    temporary = Path(temporary_name)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(payload)
        temporary.replace(path)
    except BaseException:
        temporary.unlink(missing_ok=True)
        raise


def _report_payload(source_dir: Path) -> dict[str, Any] | None:
    path = source_dir / "episode_manifest_build_report.json"
    if not path.exists():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def _old_provenance(source_dir: Path, first_raw: bytes) -> str:
    report = _report_payload(source_dir)
    if report is not None:
        graph_edges = report["inputs"]["graph_edges"]["sha256"]
        graph_report = report["inputs"]["graph_report"]["sha256"]
        return (
            "COCHANGE candidate graph; "
            f"edges={graph_edges}; graph_report={graph_report}; default_collision=1.0"
        )
    return str(json.loads(first_raw.decode("utf-8"))["interaction_provenance"])


def _episode_repositories(source_dir: Path) -> dict[str, str]:
    report = _report_payload(source_dir)
    if report is None:
        return {}
    episode_path = _resolve_path(report["inputs"]["episodes"]["path"])
    if not episode_path.exists():
        return {}
    return {
        str(row["episode_id"]): str(row["repository_id"])
        for row in read_rows(episode_path, ["episode_id", "repository_id"])
    }


def _changed_repositories(
    source_dir: Path, new_graph: Mapping[str, AbstractInteraction]
) -> set[str]:
    report = _report_payload(source_dir)
    if report is None:
        return set(new_graph)
    old_path = _resolve_path(report["inputs"]["graph_edges"]["path"])
    if not old_path.exists():
        return set(new_graph)
    old_by_repo: dict[str, dict[tuple[str, str], float]] = defaultdict(dict)
    for row in read_rows(old_path):
        value = row.get("weight_candidate")
        if value is None:
            value = row["cochange_jaccard"]
        old_by_repo[str(row["repository_id"])][
            (str(row["resource_a"]), str(row["resource_b"]))
        ] = float(value)
    changed = set()
    for repository in set(old_by_repo) | set(new_graph):
        old = old_by_repo.get(repository, {})
        new = {
            (entry["left"], entry["right"]): entry["weight"]
            for entry in new_graph.get(repository, AbstractInteraction()).to_json()["edges"]
        }
        if old != new:
            changed.add(repository)
    return changed


def _rebound_bytes(
    raw: bytes,
    row: Mapping[str, Any],
    *,
    repository: str,
    changed_repositories: set[str],
    graph_by_repo: Mapping[str, AbstractInteraction],
    old_provenance: bytes,
    new_provenance: str,
    validate_full: bool,
) -> tuple[bytes, str, float]:
    if repository not in changed_repositories:
        if raw.count(old_provenance) != 1:
            raise ValueError(
                f"expected one old graph provenance token in {row['path']}"
            )
        return (
            raw.replace(old_provenance, new_provenance.encode("utf-8")),
            "provenance_only",
            float(row["routable_conflict_share"]),
        )

    payload = json.loads(raw.decode("utf-8"))
    rebound = rebind_payload(
        payload,
        graph_by_repo.get(repository, AbstractInteraction()),
        graph_provenance=new_provenance,
    )
    if validate_full:
        EpisodeManifest.from_json(rebound)
    return (
        (json.dumps(rebound, sort_keys=True, indent=2, ensure_ascii=False) + "\n").encode(
            "utf-8"
        ),
        "interaction_rewritten",
        float(rebound["routable_conflict"]["routable_conflict_share"]),
    )


def rebind_candidate_release(
    source_dir: Path,
    target_graph_dir: Path,
    output_dir: Path,
    *,
    audit_path: Path,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Rebind candidate-v3 manifests in place after a complete preflight.

    The implementation uses a per-file atomic journal-friendly update because the
    candidate tree is several GiB and cannot be duplicated safely on the available
    workspace disk.  A dry run performs the complete transformation and validation
    without writing any candidate bytes.
    """

    source_dir = source_dir.resolve()
    target_graph_dir = target_graph_dir.resolve()
    output_dir = output_dir.resolve()
    audit_path = audit_path.resolve()
    assert_candidate_target(output_dir)
    if source_dir != output_dir:
        raise ValueError("candidate rebind must target the source candidate directory")
    index_path = source_dir / "manifest_index.parquet"
    if not index_path.exists():
        raise FileNotFoundError(index_path)
    if audit_path.exists() and not dry_run:
        raise FileExistsError(f"refusing to overwrite rebind audit: {audit_path}")

    graph_report_path, graph_edge_path, graph_by_repo = _graph_inputs(target_graph_dir)
    old_index_sha = sha256(index_path)
    rows = read_rows(index_path)
    if not rows:
        raise ValueError("candidate manifest index is empty")
    first_path = _resolve_path(rows[0]["path"])
    old_provenance = _old_provenance(source_dir, first_path.read_bytes()).encode("utf-8")
    changed_repositories = _changed_repositories(source_dir, graph_by_repo)
    episode_repositories = _episode_repositories(source_dir)
    manifest_changes: list[dict[str, Any]] = []
    new_rows: list[dict[str, Any]] = []
    graph_provenance = (
        "official raw-DAG G; "
        f"edges={sha256(graph_edge_path)}; "
        f"graph_report={sha256(graph_report_path)}; default_collision=1.0"
    )

    validated_levels: set[tuple[str, str]] = set()
    for number, row in enumerate(rows, 1):
        manifest_path = _resolve_path(row["path"])
        if not manifest_path.is_relative_to(source_dir):
            raise ValueError(f"manifest path escapes candidate release: {manifest_path}")
        raw = manifest_path.read_bytes()
        repository = episode_repositories.get(str(row["episode_id"]))
        if repository is None:
            repository = str(json.loads(raw.decode("utf-8"))["repository"])
        serialized, change_kind, routable_share = _rebound_bytes(
            raw,
            row,
            repository=repository,
            changed_repositories=changed_repositories,
            graph_by_repo=graph_by_repo,
            old_provenance=old_provenance,
            new_provenance=graph_provenance,
            validate_full=(repository, str(row["capacity_level"])) not in validated_levels,
        )
        if (repository, str(row["capacity_level"])) not in validated_levels:
            validated_levels.add((repository, str(row["capacity_level"])))
        new_sha = canonical_lf_sha256(serialized)
        new_row = dict(row)
        new_row["sha256"] = new_sha
        new_row["routable_conflict_share"] = routable_share
        new_rows.append(new_row)
        manifest_changes.append(
            {
                "manifest_id": row["manifest_id"],
                "path": row["path"],
                "old_sha256": hashlib.sha256(raw).hexdigest(),
                "old_canonical_lf_sha256": hashlib.sha256(
                    raw.replace(b"\r\n", b"\n")
                ).hexdigest(),
                "new_sha256": new_sha,
                "old_graph_provenance": old_provenance.decode("utf-8"),
                "new_graph_provenance": graph_provenance,
                "change_kind": change_kind,
                "repository": repository,
            }
        )
        if number % 250 == 0:
            print(f"candidate rebind preflight {number}/{len(rows)}", flush=True)

    report: dict[str, Any] = {
        "schema": "pact.swesmith-manifest-graph-rebind/v1",
        "status": "PASS",
        "evidence_class": "candidate",
        "artifact_role": "manifest_graph_rebind_audit",
        "validation_status": "PASS",
        "freeze_status": "UNFROZEN",
        "execution_status": "NOT_RUN",
        "transaction_mode": "per_file_atomic_after_complete_preflight",
        "source_release": source_dir.name,
        "target_release": output_dir.name,
        "manifests": len(rows),
        "old_index_sha256": old_index_sha,
        "graph_report_sha256": sha256(graph_report_path),
        "graph_edges_sha256": sha256(graph_edge_path),
        "changed_repositories": sorted(changed_repositories),
        "provenance_only_manifests": sum(
            entry["change_kind"] == "provenance_only" for entry in manifest_changes
        ),
        "interaction_rewritten_manifests": sum(
            entry["change_kind"] == "interaction_rewritten"
            for entry in manifest_changes
        ),
        "manifest_changes": manifest_changes,
        "dry_run": dry_run,
    }
    if dry_run:
        return report

    # The preflight above intentionally does not retain the serialized bytes: the
    # candidate tree is several GiB. Re-read each source after the complete preflight,
    # verify its recorded old digest, and replace one file atomically at a time.
    old_by_path = {entry["path"]: entry["old_sha256"] for entry in manifest_changes}
    for number, row in enumerate(rows, 1):
        manifest_path = _resolve_path(row["path"])
        raw = manifest_path.read_bytes()
        if hashlib.sha256(raw).hexdigest() != old_by_path[row["path"]]:
            raise ValueError(f"candidate changed after preflight: {manifest_path}")
        repository = episode_repositories.get(str(row["episode_id"]))
        if repository is None:
            repository = str(json.loads(raw.decode("utf-8"))["repository"])
        serialized, _, _ = _rebound_bytes(
            raw,
            row,
            repository=repository,
            changed_repositories=changed_repositories,
            graph_by_repo=graph_by_repo,
            old_provenance=old_provenance,
            new_provenance=graph_provenance,
            validate_full=False,
        )
        _atomic_write_bytes(manifest_path, serialized)
        if number % 250 == 0:
            print(f"candidate rebind write {number}/{len(rows)}", flush=True)

    fd, temporary_name = tempfile.mkstemp(
        prefix=f".{index_path.name}.", suffix=".rebind.tmp.parquet", dir=index_path.parent
    )
    temporary_index = Path(temporary_name)
    os.close(fd)
    try:
        write_rows(temporary_index, new_rows)
        temporary_index.replace(index_path)
    except BaseException:
        temporary_index.unlink(missing_ok=True)
        raise

    report["new_index_sha256"] = sha256(index_path)
    _exclusive_json(audit_path, report)
    return report


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--candidate-root", type=Path, required=True)
    parser.add_argument("--graph-root", type=Path, required=True)
    parser.add_argument("--audit-path", type=Path, required=True)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    report = rebind_candidate_release(
        args.candidate_root,
        args.graph_root,
        args.candidate_root,
        audit_path=args.audit_path,
        dry_run=args.dry_run,
    )
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
