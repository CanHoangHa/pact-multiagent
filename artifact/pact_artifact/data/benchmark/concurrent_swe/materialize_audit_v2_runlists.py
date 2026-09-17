"""Create four disjoint audit-v2 runlists from eight physical JSONL shards."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from typing import Any, Sequence

from pact_artifact.coordination.workload import EpisodeManifest
from .artifact_labels import ArtifactLabels, validate_labels
from .release_paths import (
    CURRENT_CANDIDATE_RELEASE_TARGET,
    canonical_candidate_path,
    resolve_candidate_path,
)


PAIRS = ((0, 4), (1, 5), (2, 6), (3, 7))
APPROVED_CANDIDATE_RELEASE_TARGET = CURRENT_CANDIDATE_RELEASE_TARGET
APPROVED_GRAPH_RELEASE = (
    "artifact/data/processed/interaction_graphs/"
    "cochange_graph_production_v3_dag_20260916"
)
REPO_ROOT = Path(__file__).resolve().parents[5]


def _approved_index() -> dict[str, str]:
    index_path, _ = resolve_candidate_path(
        REPO_ROOT,
        f"{CURRENT_CANDIDATE_RELEASE_TARGET}/manifest_index.parquet",
    )
    try:
        import pandas as pd

        frame = pd.read_parquet(
            index_path,
            columns=["path", "sha256"],
        )
    except (ImportError, OSError, ValueError) as error:
        raise ValueError(f"cannot read approved candidate manifest index: {error}") from error
    return {
        canonical_candidate_path(str(row.path)): str(row.sha256)
        for row in frame.itertuples(index=False)
    }


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _canonical_sha256(path: Path) -> str:
    """Hash UTF-8 text after CRLF/CR -> LF normalization for release binding."""

    payload = path.read_bytes().replace(b"\r\n", b"\n").replace(b"\r", b"\n")
    return hashlib.sha256(payload).hexdigest()


def _records(path: Path) -> list[dict[str, Any]]:
    records = []
    for line_number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        value = json.loads(line)
        if not isinstance(value, dict) or not value.get("path") or not value.get("manifest_id"):
            raise ValueError(f"invalid runlist record {path}:{line_number}")
        records.append(value)
    return records


def _semantic_checksum(path: Path) -> str:
    """Compute the release binding without rerunning the expensive closure checks."""

    payload = json.loads(path.read_text(encoding="utf-8"))
    return EpisodeManifest.from_json(payload, validate=False).checksum()


def validate_runlists(runlists: Sequence[Path], *, expected_count: int) -> dict[str, Any]:
    paths: list[str] = []
    for path in runlists:
        paths.extend(
            canonical_candidate_path(line.strip())
            for line in path.read_text(encoding="utf-8").splitlines()
            if line.strip() and not line.lstrip().startswith("#")
        )
    counts: dict[str, int] = {}
    for path in paths:
        counts[path] = counts.get(path, 0) + 1
    duplicates = sorted(path for path, count in counts.items() if count > 1)
    failures = []
    old_confirmatory = sorted(
        path for path in paths if "episode_manifests_confirmatory_v3_20260916" in path
    )
    if old_confirmatory:
        failures.append(
            f"confirmatory-v3 paths are not valid audit targets: {old_confirmatory[:3]}"
        )
    if len(paths) != expected_count:
        failures.append(f"expected {expected_count} paths, found {len(paths)}")
    if duplicates:
        failures.append(f"duplicate manifest paths: {duplicates[:3]}")
    return {
        "schema": "pact.audit-v2-runlist-validation/v1",
        "status": "PASS" if not failures else "FAIL",
        "runlists": len(runlists), "manifest_count": len(paths),
        "duplicate_manifest_paths": duplicates, "failures": failures,
    }


def build_runlists(
    physical_shards: Sequence[Path],
    output_dir: Path,
    *,
    allow_synthetic: bool = False,
) -> dict[str, Any]:
    shards = [Path(path) for path in physical_shards]
    if len(shards) != 8:
        raise ValueError("audit-v2 requires exactly eight physical JSONL shards")
    indexed = {path.stem: _records(path) for path in shards}
    if set(indexed) != {f"shard-{index:02d}" for index in range(8)}:
        raise ValueError("physical shards must be named shard-00.jsonl through shard-07.jsonl")
    index = None if allow_synthetic else _approved_index()
    for records in indexed.values():
        for row in records:
            path = str(row.get("path", "")).replace("\\", "/")
            if "episode_manifests_confirmatory_v3_20260916" in path:
                raise ValueError("confirmatory-v3 is not an audit-v2 runlist target")
            is_candidate = path.startswith(APPROVED_CANDIDATE_RELEASE_TARGET + "/")
            if not is_candidate and not (
                allow_synthetic and path.startswith("release/")
            ):
                raise ValueError(
                    "runlist record is outside the approved candidate release: "
                    f"{path}"
                )
            if is_candidate:
                try:
                    manifest_path, canonical_path = resolve_candidate_path(REPO_ROOT, path)
                except (FileNotFoundError, ValueError) as error:
                    raise ValueError(str(error)) from error
                if _semantic_checksum(manifest_path) != str(row["sha256"]):
                    raise ValueError(f"candidate manifest semantic checksum mismatch: {path}")
                if index.get(canonical_path) != str(row["sha256"]):
                    raise ValueError(f"candidate manifest is not bound to the approved index: {path}")
                row["path"] = canonical_path
    output_dir.mkdir(parents=True, exist_ok=True)
    report_rows = []
    all_records: list[dict[str, Any]] = []
    for output_index, (left, right) in enumerate(PAIRS, 1):
        names = (f"shard-{left:02d}", f"shard-{right:02d}")
        records = indexed[names[0]] + indexed[names[1]]
        destination = output_dir / f"shard-{output_index:02d}.txt"
        destination.write_text("".join(str(row["path"]) + "\n" for row in records),
                               encoding="utf-8", newline="\n")
        report_rows.append({
            "runlist": destination.name, "physical_shards": list(names),
            "manifest_count": len(records), "manifest_ids": [str(row["manifest_id"]) for row in records],
            "manifest_sha256": [str(row["sha256"]) for row in records],
            "runlist_sha256": _sha256(destination),
            "source_shards": {name: {"path": str(next(path for path in shards if path.stem == name)),
                                      "sha256": _sha256(next(path for path in shards if path.stem == name)),
                                      "manifest_count": len(indexed[name])} for name in names},
        })
        all_records.extend(records)
    ids = [str(row["manifest_id"]) for row in all_records]
    checksums = [str(row["sha256"]) for row in all_records]
    if len(ids) != len(set(ids)) or len(checksums) != len(set(checksums)):
        raise ValueError("physical shard union contains duplicate manifest identity/checksum")
    labels = ArtifactLabels("runlist_partition", "audit_only", "PASS",
                            "NOT_APPLICABLE", "NOT_RUN", None)
    validate_labels(labels)
    return {
        "schema": "pact.audit-v2-runlists/v1", "status": "PASS",
        **labels.to_json(),
        "pairs": [[f"shard-{left:02d}", f"shard-{right:02d}"] for left, right in PAIRS],
        "total_manifests": len(all_records), "runlists": report_rows,
        "exhaustive_union": True, "disjoint_union": True,
        "source_evidence_class": "synthetic" if allow_synthetic else "candidate",
        "release_target": "synthetic-fixture" if allow_synthetic else APPROVED_CANDIDATE_RELEASE_TARGET,
        "graph_release": APPROVED_GRAPH_RELEASE,
        "execution_status": "NOT_RUN",
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-dir", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args()
    report = build_runlists([args.source_dir / f"shard-{index:02d}.jsonl" for index in range(8)], args.output_dir)
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8", newline="\n")
    print(json.dumps({key: report[key] for key in ("status", "total_manifests", "pairs")}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
