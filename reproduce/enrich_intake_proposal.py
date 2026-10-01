#!/usr/bin/env python3
"""Fill proposed per-shard identities from inspected canonical release roots."""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import re
import tempfile
import zipfile
from pathlib import Path
from typing import Any, Mapping


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _read(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError(f"expected object: {path}")
    return value


def _write(path: Path, value: Any) -> None:
    path.write_text(
        json.dumps(value, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
        newline="\n",
    )


def _release_roots(values: list[str]) -> dict[str, Path]:
    result: dict[str, Path] = {}
    for value in values:
        family_id, separator, raw_path = value.partition("=")
        if not separator or not family_id or not raw_path:
            raise ValueError("--release-root must be FAMILY_ID=PATH")
        if family_id in result:
            raise ValueError(f"duplicate release root for {family_id}")
        result[family_id] = Path(raw_path).resolve()
    return result


def _release_archives(values: list[str]) -> dict[str, str]:
    result: dict[str, str] = {}
    for value in values:
        family_id, separator, archive_spec = value.partition("=")
        if not separator or not family_id or not archive_spec:
            raise ValueError("--release-archive must be FAMILY_ID=ZIP[!NESTED_ZIP]")
        if family_id in result:
            raise ValueError(f"duplicate release archive for {family_id}")
        result[family_id] = archive_spec
    return result


def _extract_release_metadata(
    archive_spec: str,
    *,
    release_directory: str,
    expected_package_sha256: str,
    temporary_root: Path,
) -> tuple[Path, dict[str, Any]]:
    raw_archive, marker, nested_entry = archive_spec.partition("!")
    archive_path = Path(raw_archive).resolve()
    outer_sha = _sha256(archive_path)
    source: zipfile.ZipFile | None = None
    nested_sha: str | None = None
    nested_buffer: io.BytesIO | None = None
    outer = zipfile.ZipFile(archive_path)
    try:
        if marker:
            matches = [entry for entry in outer.infolist() if entry.filename == nested_entry]
            if len(matches) != 1:
                raise ValueError(f"nested release archive not found exactly once: {nested_entry}")
            nested_bytes = outer.read(matches[0])
            nested_sha = hashlib.sha256(nested_bytes).hexdigest()
            if nested_sha != expected_package_sha256:
                raise ValueError(
                    f"nested release package SHA mismatch: {nested_sha} != {expected_package_sha256}"
                )
            nested_buffer = io.BytesIO(nested_bytes)
            source = zipfile.ZipFile(nested_buffer)
        else:
            if outer_sha != expected_package_sha256:
                raise ValueError(
                    f"release package SHA mismatch: {outer_sha} != {expected_package_sha256}"
                )
            source = outer

        assert source is not None

        extracted_root = temporary_root / release_directory
        selected: dict[str, zipfile.ZipInfo] = {}
        allowed = re.compile(
            r"^(manifest_index\.jsonl|release_set\.json|source_metadata\.json|"
            r"runlists/shard-(01|02|03|04)\.txt|"
            r"releases/shard-(01|02|03|04)/release\.json|"
            r"locks/shard-(01|02|03|04)/cell_plan_lock\.json)$"
        )
        prefix = f"{release_directory}/"
        for entry in source.infolist():
            normalized = entry.filename.replace("\\", "/")
            position = normalized.find(prefix)
            if position < 0 or entry.is_dir():
                continue
            relative = normalized[position + len(prefix) :]
            if allowed.fullmatch(relative):
                if relative in selected:
                    raise ValueError(f"duplicate release metadata entry: {relative}")
                selected[relative] = entry
        required = {
            "manifest_index.jsonl",
            *{f"runlists/shard-{shard:02d}.txt" for shard in range(1, 5)},
            *{
                f"releases/shard-{shard:02d}/release.json"
                for shard in range(1, 5)
            },
            *{
                f"locks/shard-{shard:02d}/cell_plan_lock.json"
                for shard in range(1, 5)
            },
        }
        missing = sorted(required - set(selected))
        if missing:
            raise ValueError(f"release package lacks metadata entries: {missing}")
        for relative, entry in selected.items():
            target = extracted_root.joinpath(*relative.split("/"))
            target.parent.mkdir(parents=True, exist_ok=True)
            with source.open(entry) as input_stream, target.open("wb") as output_stream:
                while chunk := input_stream.read(1024 * 1024):
                    output_stream.write(chunk)
        return extracted_root, {
            "archive_name": archive_path.name,
            "outer_archive_sha256": outer_sha,
            "nested_entry": nested_entry or None,
            "release_package_sha256": nested_sha or outer_sha,
            "selected_entries": sorted(selected),
        }
    finally:
        if marker and source is not None:
            source.close()
        outer.close()
        if nested_buffer is not None:
            nested_buffer.close()


def _enrich_family(
    family: dict[str, Any], root: Path, report: dict[str, Any], *, source: Any = None
) -> None:
    if not root.is_dir():
        raise ValueError(f"release root does not exist: {root}")
    family_id = str(family["family_id"])
    manifest_index = root / "manifest_index.jsonl"
    if not manifest_index.is_file():
        raise ValueError(f"{family_id} lacks manifest_index.jsonl")
    manifest_index_sha = _sha256(manifest_index)
    family["manifest_index_sha256"] = manifest_index_sha
    shard_contracts: dict[str, Any] = {}
    release_files: list[dict[str, Any]] = []
    for shard_number in range(1, 5):
        shard = f"{shard_number:02d}"
        release_path = root / "releases" / f"shard-{shard}" / "release.json"
        runlist_path = root / "runlists" / f"shard-{shard}.txt"
        release = _read(release_path)
        if release.get("cell_plan_family") != family["cell_plan_family"]:
            raise ValueError(f"{family_id} shard {shard} cell-plan family mismatch")
        if release.get("protocol", {}).get("sha256") != family["protocol_checksum"]:
            raise ValueError(f"{family_id} shard {shard} protocol mismatch")
        if release.get("manifest_index", {}).get("sha256") != manifest_index_sha:
            raise ValueError(f"{family_id} shard {shard} manifest index mismatch")
        if (
            release.get("runtime_image", {}).get("identity")
            != family["image"]["release_execution_image"]
        ):
            raise ValueError(f"{family_id} shard {shard} execution image mismatch")
        runlist_sha = _sha256(runlist_path)
        manifest_list_checksum = "TBD"
        contract = {
            "release_id": release["release_id"],
            "release_checksum": release["release_checksum"],
            "cell_plan_checksum": release["cell_plan_checksum"],
            "manifest_list_checksum": manifest_list_checksum,
            "runlist_file_sha256": runlist_sha,
        }
        previous = family.get("shard_contracts", {}).get(shard, {})
        previous_release = previous.get("release_checksum")
        if previous_release not in {None, "TBD", contract["release_checksum"]}:
            raise ValueError(f"{family_id} shard {shard} release checksum changed")
        lock_descriptor = release.get("cell_plan_lock")
        lock_path = root / "locks" / f"shard-{shard}" / "cell_plan_lock.json"
        if lock_path.is_file():
            lock = _read(lock_path)
            if (
                not isinstance(lock_descriptor, Mapping)
                or lock_descriptor.get("sha256") != lock.get("lock_checksum")
            ):
                raise ValueError(f"{family_id} shard {shard} lock identity mismatch")
            provenance = lock.get("cell_plan", {}).get("provenance", {})
            manifest_list_checksum = str(
                provenance.get("manifest_list_checksum", "TBD")
            )
            contract["manifest_list_checksum"] = manifest_list_checksum
        shard_contracts[shard] = contract
        release_files.append(
            {
                "shard": shard,
                "release_path": f"releases/shard-{shard}/release.json",
                "release_file_sha256": _sha256(release_path),
                "runlist_path": f"runlists/shard-{shard}.txt",
                "runlist_sha256": runlist_sha,
                "lock_present": lock_path.is_file(),
            }
        )
    family["shard_contracts"] = shard_contracts
    release_set = root / "release_set.json"
    if release_set.is_file():
        release_set_sha = _sha256(release_set)
        previous_set = family.get("release_set_checksum")
        if previous_set not in {None, "TBD", release_set_sha}:
            raise ValueError(f"{family_id} release-set checksum changed")
        family["release_set_checksum"] = release_set_sha
    report["families"].append(
        {
            "family_id": family_id,
            "release_root": str(family["release_directory"]),
            "source": source,
            "manifest_index_sha256": manifest_index_sha,
            "releases": release_files,
        }
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--proposal-root", required=True, type=Path)
    parser.add_argument("--output-root", required=True, type=Path)
    parser.add_argument("--release-root", action="append", default=[])
    parser.add_argument("--release-archive", action="append", default=[])
    args = parser.parse_args()
    proposal_root = args.proposal_root.resolve()
    output_root = args.output_root.resolve()
    if output_root.exists():
        raise ValueError(f"output root already exists: {output_root}")
    roots = _release_roots(args.release_root)
    archives = _release_archives(args.release_archive)
    overlap = set(roots).intersection(archives)
    if overlap:
        raise ValueError(f"family supplied as both root and archive: {sorted(overlap)}")
    lock_path = proposal_root / "PACKAGE_LOCK.proposed.json"
    raw_path = proposal_root / "RAW_AVAILABILITY.proposed.json"
    lock = _read(lock_path)
    raw = _read(raw_path)
    report: dict[str, Any] = {
        "schema": "pact.replication-intake-enrichment/v1",
        "input_lock_sha256": _sha256(lock_path),
        "input_raw_availability_sha256": _sha256(raw_path),
        "families": [],
    }
    families = lock.get("families")
    if not isinstance(families, list):
        raise ValueError("normalized lock families must be a list")
    by_id = {str(item.get("family_id")): item for item in families}
    with tempfile.TemporaryDirectory(
        prefix="pact-release-metadata-", dir=output_root.parent
    ) as temporary:
        temporary_root = Path(temporary)
        for family_id, root in roots.items():
            family = by_id.get(family_id)
            if not isinstance(family, dict):
                raise ValueError(f"unknown family in --release-root: {family_id}")
            _enrich_family(family, root, report, source={"kind": "directory"})
        for family_id, archive_spec in archives.items():
            family = by_id.get(family_id)
            if not isinstance(family, dict):
                raise ValueError(f"unknown family in --release-archive: {family_id}")
            package = family.get("legacy_metadata", {}).get("release_package", {})
            expected_sha = package.get("sha256")
            if not isinstance(expected_sha, str):
                raise ValueError(f"{family_id} lacks expected release package SHA")
            extracted, source = _extract_release_metadata(
                archive_spec,
                release_directory=str(family["release_directory"]),
                expected_package_sha256=expected_sha,
                temporary_root=temporary_root / family_id,
            )
            _enrich_family(family, extracted, report, source=source)
    output_root.mkdir(parents=True)
    _write(output_root / "PACKAGE_LOCK.proposed.json", lock)
    _write(output_root / "RAW_AVAILABILITY.proposed.json", raw)
    _write(output_root / "ENRICHMENT_REPORT.json", report)
    print(json.dumps({"status": "PASS", "output_root": str(output_root)}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
