"""Integrity-check and analyze all four exploratory baseline-extension shards."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import sys
import zipfile
from collections.abc import Sequence
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "artifact"))

from pact_artifact.coordination.cell_plan_families import (  # noqa: E402
    ESTABLISHED_BASELINE_EXPLORATORY_FAMILY,
    EXPLORATORY_INFERENCE_CLASS,
)
from pact_artifact.coordination.extension_contract import (  # noqa: E402
    validate_established_baseline_extension_contract,
)
from pact_artifact.coordination.protocol import load_runtime_protocol  # noqa: E402
from pact_artifact.coordination.release_contract import (
    contract_json_bytes,  # noqa: E402
)
from pact_artifact.data.confirmatory.log_linear_subset import (  # noqa: E402
    sha256_file,
    verify_selection_package,
)
from pact_artifact.established_baseline_analysis import (  # noqa: E402
    analyze_established_baseline_rows,
)


def _portable_input_label(path: str | Path) -> str:
    """Record an artifact-relative label, never a submitter's host location."""
    return f"artifact/results/{Path(path).name}"


def _load_object(path: Path, field: str) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise ValueError(f"cannot read {field}: {path}") from error
    if not isinstance(value, dict):
        raise ValueError(f"{field} must be an object")
    return value


def _selection_manifest(root: Path) -> dict[str, dict[str, str]]:
    selected: dict[str, dict[str, str]] = {}
    for line_number, line in enumerate(
        (root / "selection_manifest.jsonl").read_text(encoding="utf-8").splitlines(),
        1,
    ):
        if not line.strip():
            continue
        item = json.loads(line)
        episode_id = str(item.get("episode_id", ""))
        if not episode_id or episode_id in selected:
            raise ValueError(f"invalid selection manifest line {line_number}")
        selected[episode_id] = {
            "repository": str(item.get("repository_id", "")),
            "manifest_checksum": str(item.get("manifest_checksum", "")),
            "source_shard": str(item.get("source_shard", "")),
        }
        if not all(selected[episode_id].values()):
            raise ValueError(f"incomplete selection manifest line {line_number}")
    return selected


def _load_batch(
    root: Path,
    *,
    selected: dict[str, dict[str, str]],
    selection_identity_sha256: str,
    selection_lock_checksum: str,
    primary_gamma: float,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    metadata = _load_object(root / "extension-metadata.json", "extension metadata")
    if metadata.get("schema") != "pact.established-baseline-extension/v4":
        raise ValueError("extension batch metadata schema is incompatible")
    if metadata.get("status") != "completed":
        raise ValueError("all extension batches must be completed before analysis")
    if metadata.get("completed_cells") != metadata.get("expected_cells"):
        raise ValueError("extension batch cell closure is incomplete")
    release = metadata.get("release")
    if not isinstance(release, dict):
        raise ValueError("extension batch lacks release provenance")
    if release.get("cell_plan_family") != ESTABLISHED_BASELINE_EXPLORATORY_FAMILY:
        raise ValueError("extension batch uses the wrong cell-plan family")
    if release.get("inference_class") != EXPLORATORY_INFERENCE_CLASS:
        raise ValueError("extension batch is not labeled exploratory")
    if release.get("selection_identity_sha256") != selection_identity_sha256:
        raise ValueError("extension batch selection identity mismatch")
    if release.get("selection_lock_checksum") != selection_lock_checksum:
        raise ValueError("extension batch selection lock mismatch")
    manifest_identities = metadata.get("manifest_identities")
    if not isinstance(manifest_identities, list):
        raise ValueError("extension batch lacks manifest identities")
    batch_manifests: dict[str, dict[str, str]] = {}
    for item in manifest_identities:
        if not isinstance(item, dict):
            raise ValueError("invalid extension manifest identity")
        manifest_path = Path(str(item.get("path", "")))
        episode_id = manifest_path.stem
        expected = selected.get(episode_id)
        if expected is None:
            raise ValueError(f"batch contains an unselected manifest: {episode_id}")
        if item.get("content_checksum") != expected["manifest_checksum"]:
            raise ValueError(f"batch manifest checksum mismatch: {episode_id}")
        if episode_id in batch_manifests:
            raise ValueError(f"duplicate batch manifest: {episode_id}")
        batch_manifests[episode_id] = expected
    contract = validate_established_baseline_extension_contract(
        metadata.get("extension_contract"),
        manifest_count=len(batch_manifests),
        gamma=primary_gamma,
    )
    if metadata.get("expected_cells") != contract["expected_cell_count"]:
        raise ValueError("extension metadata and release contract cell counts disagree")
    journal_path = root / str(metadata.get("journal", ""))
    rows: list[dict[str, Any]] = []
    seen: set[tuple[Any, ...]] = set()
    with journal_path.open(encoding="utf-8") as stream:
        for line_number, line in enumerate(stream, 1):
            record = json.loads(line)
            key = record.get("cell_key")
            if (
                not isinstance(record, dict)
                or record.get("status") != "completed"
                or not isinstance(key, list)
                or len(key) != 5
            ):
                raise ValueError(f"invalid extension journal line {line_number}")
            cell_key = tuple(key)
            if cell_key in seen:
                raise ValueError(f"duplicate extension cell: {cell_key}")
            seen.add(cell_key)
            episode_id, method, gamma, seed_slot, repetition = cell_key
            if episode_id not in batch_manifests:
                raise ValueError("journal cell manifest is outside its batch")
            trace_path = root / str(record.get("trace", ""))
            if not trace_path.is_file() or sha256_file(trace_path) != record.get(
                "trace_sha256"
            ):
                raise ValueError(f"extension trace checksum mismatch: {cell_key}")
            rows.append(
                {
                    "manifest_id": episode_id,
                    "repository": batch_manifests[episode_id]["repository"],
                    "method": method,
                    "gamma": gamma,
                    "seed_slot": seed_slot,
                    "repetition_index": repetition,
                    "modeled_social_cost": record.get("modeled_social_cost"),
                    "termination": record.get("termination"),
                }
            )
    if len(rows) != metadata.get("expected_cells"):
        raise ValueError("extension journal does not contain the expected cell count")
    return rows, {
        "root": str(root.resolve()),
        "release_id": str(release.get("release_id", "")),
        "release_checksum": str(release.get("release_checksum", "")),
        "manifest_ids": sorted(batch_manifests),
        "journal_sha256": sha256_file(journal_path),
        "contract_sha256": contract["contract_sha256"],
    }


def analyze_batches(
    batch_roots: Sequence[str | Path],
    *,
    selection_root: str | Path,
    protocol_path: str | Path,
) -> dict[str, Any]:
    if len(batch_roots) != 4:
        raise ValueError("analysis requires exactly four completed shard roots")
    selection_root = Path(selection_root)
    selection_lock = verify_selection_package(selection_root)
    selection_lock_checksum = sha256_file(selection_root / "selection_lock.json")
    selected = _selection_manifest(selection_root)
    if len(selected) != 972:
        raise ValueError(f"selection must contain exactly 972 manifests, got {len(selected)}")
    protocol = load_runtime_protocol(protocol_path)
    rows: list[dict[str, Any]] = []
    batches: list[dict[str, Any]] = []
    seen_manifests: set[str] = set()
    for raw_root in batch_roots:
        batch_rows, batch = _load_batch(
            Path(raw_root),
            selected=selected,
            selection_identity_sha256=selection_lock["selection_identity_sha256"],
            selection_lock_checksum=selection_lock_checksum,
            primary_gamma=float(protocol.primary_gamma),
        )
        overlap = seen_manifests.intersection(batch["manifest_ids"])
        if overlap:
            raise ValueError(f"extension shards overlap at {sorted(overlap)[0]}")
        seen_manifests.update(batch["manifest_ids"])
        rows.extend(batch_rows)
        batches.append(batch)
    if seen_manifests != set(selected):
        raise ValueError("four extension shards are not exhaustive over the selector")
    if len({batch["release_id"] for batch in batches}) != 4:
        raise ValueError("extension shard release IDs must be unique")
    analysis = analyze_established_baseline_rows(
        rows,
        expected_manifest_ids=sorted(selected),
        bootstrap_samples=int(protocol.analysis["bootstrap_samples"]),
        bootstrap_seed=int(protocol.analysis["bootstrap_seed"]),
        confidence_level=float(protocol.analysis["confidence_level"]),
        expected_gamma=float(protocol.primary_gamma),
    )
    analysis["provenance"] = {
        "selection_identity_sha256": selection_lock["selection_identity_sha256"],
        "selection_lock_checksum": selection_lock_checksum,
        "protocol_checksum": protocol.checksum,
        "batches": batches,
    }
    return analysis


def _release_selection(release_package: Path) -> tuple[list[str], dict[str, Any]]:
    with zipfile.ZipFile(release_package) as archive:
        manifest_matches = [
            item
            for item in archive.infolist()
            if item.filename.replace("\\", "/").endswith("/selection/selection_manifest.jsonl")
        ]
        lock_matches = [
            item
            for item in archive.infolist()
            if item.filename.replace("\\", "/").endswith("/selection/selection_lock.json")
        ]
        if len(manifest_matches) != 1 or len(lock_matches) != 1:
            raise ValueError("release archive must contain one selection manifest and lock")
        manifest_bytes = archive.read(manifest_matches[0])
        lock_bytes = archive.read(lock_matches[0])
    episode_ids: list[str] = []
    for line_number, line in enumerate(manifest_bytes.decode("utf-8").splitlines(), 1):
        if not line.strip():
            continue
        value = json.loads(line)
        episode_id = str(value.get("episode_id", "")) if isinstance(value, dict) else ""
        if not episode_id:
            raise ValueError(f"invalid selection manifest line {line_number}")
        episode_ids.append(episode_id)
    if len(episode_ids) != 972 or len(set(episode_ids)) != 972:
        raise ValueError("release selection must contain exactly 972 unique manifests")
    lock = json.loads(lock_bytes)
    if not isinstance(lock, dict):
        raise ValueError("selection lock must be an object")
    return episode_ids, {
        "release_package_sha256": sha256_file(release_package),
        "selection_manifest_sha256": hashlib.sha256(manifest_bytes).hexdigest(),
        "selection_lock_sha256": hashlib.sha256(lock_bytes).hexdigest(),
        "selection_identity_sha256": lock.get("selection_identity_sha256"),
    }


def analyze_episode_csvs(
    csv_paths: Sequence[str | Path],
    *,
    release_package: str | Path,
    protocol_path: str | Path,
) -> dict[str, Any]:
    if len(csv_paths) != 4:
        raise ValueError("analysis requires exactly four established episode CSVs")
    expected_ids, selection_provenance = _release_selection(Path(release_package))
    rows: list[dict[str, Any]] = []
    csv_provenance: list[dict[str, Any]] = []
    for raw_path in csv_paths:
        path = Path(raw_path)
        with path.open("r", encoding="utf-8", newline="") as stream:
            shard_rows = [dict(row) for row in csv.DictReader(stream)]
        if len(shard_rows) != 4_374:
            raise ValueError(f"established CSV must contain 4,374 rows: {path}")
        for row in shard_rows:
            row["manifest_id"] = row.get("episode_id", "")
        rows.extend(shard_rows)
        csv_provenance.append(
            {"path": _portable_input_label(path), "sha256": sha256_file(path), "rows": len(shard_rows)}
        )
    protocol = load_runtime_protocol(protocol_path)
    analysis = analyze_established_baseline_rows(
        rows,
        expected_manifest_ids=expected_ids,
        bootstrap_samples=int(protocol.analysis["bootstrap_samples"]),
        bootstrap_seed=int(protocol.analysis["bootstrap_seed"]),
        confidence_level=float(protocol.analysis["confidence_level"]),
        expected_gamma=float(protocol.primary_gamma),
    )
    analysis["provenance"] = {
        **selection_provenance,
        "protocol_checksum": protocol.checksum,
        "episode_csvs": csv_provenance,
    }
    return analysis


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--batch-root", action="append")
    parser.add_argument("--episode-csv", action="append")
    parser.add_argument("--selection-root")
    parser.add_argument("--release-package")
    parser.add_argument(
        "--protocol", default="artifact/configs/runtime_protocol_v5.yaml"
    )
    parser.add_argument("--output", required=True)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    output = Path(args.output)
    if output.exists():
        raise FileExistsError(f"analysis output already exists: {output}")
    if bool(args.batch_root) == bool(args.episode_csv):
        raise SystemExit("choose exactly one of --batch-root or --episode-csv")
    if args.batch_root:
        if not args.selection_root:
            raise SystemExit("--batch-root requires --selection-root")
        report = analyze_batches(
            args.batch_root,
            selection_root=args.selection_root,
            protocol_path=args.protocol,
        )
    else:
        if not args.release_package:
            raise SystemExit("--episode-csv requires --release-package")
        report = analyze_episode_csvs(
            args.episode_csv,
            release_package=args.release_package,
            protocol_path=args.protocol,
        )
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_bytes(contract_json_bytes(report))
    print(
        json.dumps(
            {
                "status": "completed",
                "classification": "exploratory",
                "cell_count": report["cell_count"],
                "output": str(output),
                "sha256": hashlib.sha256(output.read_bytes()).hexdigest(),
            },
            sort_keys=True,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
