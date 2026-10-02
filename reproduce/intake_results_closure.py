#!/usr/bin/env python3
"""Receive and verify a CSV/journal closure whose raw traces were deleted."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
import shutil
import zipfile
from pathlib import Path
from typing import Any, Mapping


EPISODE_RE = re.compile(r"(ep-[0-9a-f]+)\.json")
SEAL_COUNT_RE = re.compile(r"^(CSV rows|Journal records):\s*(\d+)\s*$", re.MULTILINE)
SEAL_SHA_RE = re.compile(r"^(CSV|Journal) SHA256:\s*([0-9a-fA-F]{64})\s*$", re.MULTILINE)


def _sha256_stream(stream: Any) -> str:
    digest = hashlib.sha256()
    for chunk in iter(lambda: stream.read(1024 * 1024), b""):
        digest.update(chunk)
    return digest.hexdigest()


def _sha256(path: Path) -> str:
    with path.open("rb") as stream:
        return _sha256_stream(stream)


def _read_json(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError(f"expected JSON object: {path}")
    return value


def _write_json(path: Path, value: Any) -> None:
    path.write_text(
        json.dumps(value, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
        newline="\n",
    )


def _family(lock: Mapping[str, Any], family_id: str) -> Mapping[str, Any]:
    matches = [item for item in lock.get("families", []) if item.get("family_id") == family_id]
    if len(matches) != 1:
        raise ValueError(f"package lock does not contain exactly one {family_id}")
    return matches[0]


def _runlist_episodes(package: Path, release_directory: str, shard: str) -> set[str]:
    suffix = f"{release_directory}/runlists/shard-{shard}.txt"
    with zipfile.ZipFile(package) as archive:
        matches = [
            item
            for item in archive.infolist()
            if item.filename.replace("\\", "/").endswith(suffix)
        ]
        if len(matches) != 1:
            raise ValueError(f"canonical runlist not found exactly once: {suffix}")
        text = archive.read(matches[0]).decode("utf-8")
    return {match.group(1) for match in EPISODE_RE.finditer(text)}


def _expected_identity(family: Mapping[str, Any], shard: str) -> dict[str, str]:
    contract = family["shard_contracts"][shard]
    return {
        "cell_plan_checksum": str(contract["cell_plan_checksum"]),
        "cell_plan_family": str(family["cell_plan_family"]),
        "execution_image": str(family["image"]["release_execution_image"]),
        "execution_revision": str(family["execution_revision"]),
        "manifest_list_checksum": str(contract["manifest_list_checksum"]),
        "parameters_checksum": str(family["parameters_checksum"]),
        "protocol_checksum": str(family["protocol_checksum"]),
        "repo_tree_checksum": str(family["repo_tree_sha256"]),
        "evidence_class": str(family["evidence_class"]),
    }


def _inspect_csv(
    archive: zipfile.ZipFile,
    entry: zipfile.ZipInfo,
    *,
    family: Mapping[str, Any],
    shard: str,
    runlist: set[str],
) -> dict[str, Any]:
    expected_identity = _expected_identity(family, shard)
    methods: set[str] = set()
    episodes: set[str] = set()
    keys: set[tuple[str, str, str, str, str]] = set()
    identity_errors: list[str] = []
    duplicate_count = 0
    incomplete_count = 0
    row_count = 0
    with archive.open(entry) as binary:
        import io

        with io.TextIOWrapper(binary, encoding="utf-8", newline="") as text:
            reader = csv.DictReader(text)
            for row_count, row in enumerate(reader, start=1):
                episode = row.get("episode_id", "")
                method = row.get("method", "")
                methods.add(method)
                episodes.add(episode)
                key = (
                    episode,
                    method,
                    row.get("gamma", ""),
                    row.get("seed_slot", ""),
                    row.get("repetition_index", ""),
                )
                if key in keys:
                    duplicate_count += 1
                keys.add(key)
                if row.get("status") != "completed":
                    incomplete_count += 1
                if len(identity_errors) < 20:
                    differences = [
                        f"{field}={row.get(field)!r}"
                        for field, expected in expected_identity.items()
                        if row.get(field) != expected
                    ]
                    if differences:
                        identity_errors.append(
                            f"row {row_count}: " + ", ".join(differences)
                        )
    return {
        "rows": row_count,
        "methods": sorted(methods),
        "episodes": len(episodes),
        "canonical_runlist_match": episodes == runlist,
        "duplicates": duplicate_count,
        "incomplete_rows": incomplete_count,
        "identity_errors": identity_errors,
    }


def inspect_results_archive(
    archive_path: Path,
    *,
    family: Mapping[str, Any],
    shard: str,
    release_package: Path,
) -> dict[str, Any]:
    expected_rows = int(family["cells_per_shard"])
    expected_methods = sorted(str(item) for item in family["methods"])
    runlist = _runlist_episodes(release_package, str(family["release_directory"]), shard)
    with zipfile.ZipFile(archive_path) as archive:
        files = [item for item in archive.infolist() if not item.is_dir()]
        csv_entries = [item for item in files if item.filename.endswith(".csv")]
        journal_entries = [item for item in files if item.filename.endswith(".journal.jsonl")]
        seal_entries = [item for item in files if "DELETION_SEAL" in item.filename.upper()]
        errors: list[str] = []
        if tuple(map(len, (csv_entries, journal_entries, seal_entries))) != (1, 1, 1):
            errors.append("archive must contain exactly one CSV, journal and deletion seal")
            return {"errors": errors, "verification": "reported"}
        csv_entry, journal_entry, seal_entry = (
            csv_entries[0],
            journal_entries[0],
            seal_entries[0],
        )
        csv_report = _inspect_csv(
            archive,
            csv_entry,
            family=family,
            shard=shard,
            runlist=runlist,
        )
        with archive.open(csv_entry) as stream:
            csv_sha = _sha256_stream(stream)
        with archive.open(journal_entry) as stream:
            journal_sha = _sha256_stream(stream)
        with archive.open(journal_entry) as stream:
            journal_records = sum(1 for line in stream if line.strip())
        seal_text = archive.read(seal_entry).decode("utf-8")
        seal_counts = {name: int(value) for name, value in SEAL_COUNT_RE.findall(seal_text)}
        seal_hashes = {name: value.lower() for name, value in SEAL_SHA_RE.findall(seal_text)}

        if csv_report["rows"] != expected_rows:
            errors.append(f"CSV rows {csv_report['rows']} != {expected_rows}")
        if journal_records != expected_rows:
            errors.append(f"journal records {journal_records} != {expected_rows}")
        if csv_report["methods"] != expected_methods:
            errors.append("CSV method set differs from family contract")
        if not csv_report["canonical_runlist_match"]:
            errors.append("CSV episode set differs from canonical runlist")
        if csv_report["duplicates"]:
            errors.append(f"CSV contains {csv_report['duplicates']} duplicate cell keys")
        if csv_report["incomplete_rows"]:
            errors.append(f"CSV contains {csv_report['incomplete_rows']} incomplete rows")
        if csv_report["identity_errors"]:
            errors.append("CSV identity differs from package lock")
        if seal_counts.get("CSV rows") != expected_rows:
            errors.append("deletion seal CSV count mismatch")
        if seal_counts.get("Journal records") != expected_rows:
            errors.append("deletion seal journal count mismatch")
        if seal_hashes.get("CSV") != csv_sha:
            errors.append("deletion seal CSV SHA-256 mismatch")
        if seal_hashes.get("Journal") != journal_sha:
            errors.append("deletion seal journal SHA-256 mismatch")
        return {
            "archive": {
                "filename": archive_path.name,
                "sha256": _sha256(archive_path),
                "size_bytes": archive_path.stat().st_size,
            },
            "family_id": family["family_id"],
            "shard": shard,
            "raw_status": "JOURNAL_CSV_ONLY",
            "verification": "verified" if not errors else "reported",
            "closure_status": "RESULTS_WITH_DELETION_SEAL",
            "counts": {
                "csv_rows": csv_report["rows"],
                "journal_records": journal_records,
                "methods": csv_report["methods"],
                "episodes": csv_report["episodes"],
                "duplicates": csv_report["duplicates"],
                "incomplete_rows": csv_report["incomplete_rows"],
            },
            "identity": {
                "canonical_runlist_match": csv_report["canonical_runlist_match"],
                "identity_error_count": len(csv_report["identity_errors"]),
            },
            "payload": {
                "csv": csv_entry.filename,
                "csv_sha256": csv_sha,
                "journal": journal_entry.filename,
                "journal_sha256": journal_sha,
                "deletion_seal": seal_entry.filename,
            },
            "errors": errors + csv_report["identity_errors"],
        }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", required=True, type=Path)
    parser.add_argument("--output-root", required=True, type=Path)
    parser.add_argument("--package-lock", required=True, type=Path)
    parser.add_argument("--release-package", required=True, type=Path)
    parser.add_argument("--family-id", required=True)
    parser.add_argument("--shard", required=True, choices=("01", "02", "03", "04"))
    parser.add_argument("--expected-sha256")
    args = parser.parse_args()

    archive = args.archive.resolve()
    output_root = args.output_root.resolve()
    if output_root.exists():
        raise ValueError(f"intake output already exists: {output_root}")
    archive_sha = _sha256(archive)
    if args.expected_sha256 and archive_sha != args.expected_sha256.lower():
        raise ValueError(f"closure SHA-256 mismatch: {archive_sha} != {args.expected_sha256}")
    original = output_root / "original"
    inspection = output_root / "inspection"
    original.mkdir(parents=True)
    inspection.mkdir(parents=True)
    received = original / archive.name
    shutil.copyfile(archive, received)

    family = _family(_read_json(args.package_lock), args.family_id)
    report = inspect_results_archive(
        received,
        family=family,
        shard=args.shard,
        release_package=args.release_package.resolve(),
    )
    report["schema"] = "pact.replication-results-closure-inspection/v1"
    report["transport_checksum_verified"] = bool(args.expected_sha256)
    report.setdefault("archive", {})["operator_transmitted_sha256"] = args.expected_sha256
    _write_json(inspection / "INSPECTION.json", report)
    receipt = {
        "schema": "pact.replication-intake-receipt/v1",
        "family_id": args.family_id,
        "shard": args.shard,
        "archive_path": f"original/{archive.name}",
        "receipt_sha256": archive_sha,
        "receipt_size_bytes": archive.stat().st_size,
        "raw_status": report.get("raw_status", "INVALID_IDENTITY"),
        "verification": report.get("verification", "reported"),
        "closure_status": report.get("closure_status", "INVALID"),
        "transport_checksum_verified": bool(args.expected_sha256),
        "inspection_path": "inspection/INSPECTION.json",
    }
    _write_json(output_root / "RECEIPT.json", receipt)
    (output_root / "RECEIPT.SHA256.txt").write_text(
        f"{archive_sha}  original/{archive.name}\n", encoding="utf-8", newline="\n"
    )
    print(
        f"{args.family_id}/shard-{args.shard}: {receipt['raw_status']} "
        f"verification={receipt['verification']} closure={receipt['closure_status']}"
    )
    return 0 if receipt["verification"] == "verified" else 3


if __name__ == "__main__":
    raise SystemExit(main())
