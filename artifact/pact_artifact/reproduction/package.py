"""Read-only verification for the immutable PACT replication package.

The verifier deliberately has two phases.  ``intake`` reports missing payloads
without blessing a proposed package; ``final`` requires a locked identity table,
an exhaustive artifact manifest, and matching checksums.
"""

from __future__ import annotations

import csv
import hashlib
import json
import math
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Any

EXIT_OK = 0
EXIT_INVALID = 2
EXIT_INCOMPLETE = 3
EXIT_USAGE = 4

SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
DIGEST_RE = re.compile(r"^sha256:[0-9a-f]{64}$")
GIT_REVISION_RE = re.compile(r"^[0-9a-f]{40}$")
RAW_STATUSES = frozenset(
    {
        "RAW_COMPLETE",
        "RAW_PARTIAL",
        "JOURNAL_CSV_ONLY",
        "MISSING",
        "INVALID_IDENTITY",
        "DUPLICATE_CANDIDATE",
        "SUPERSEDED",
        "UNINSPECTED_ARCHIVE",
    }
)
CANONICAL_FAMILIES: dict[str, dict[str, Any]] = {
    "primary-r2": {
        "cell_plan_family": "primary_gamma",
        "evidence_class": "confirmatory",
        "inference_class": "confirmatory",
        "shards": 4,
        "manifests_per_shard": 972,
        "cells_per_shard": 175_932,
        "total_cells": 703_728,
        "methods": (
            "pact",
            "independent_choice",
            "fixed_order_greedy",
            "conflict_aware_greedy",
            "central_greedy",
            "ilp",
        ),
    },
    "ablation-core-r2": {
        "cell_plan_family": "primary_ablation_core",
        "evidence_class": "confirmatory",
        "inference_class": "confirmatory",
        "shards": 4,
        "manifests_per_shard": 972,
        "cells_per_shard": 139_968,
        "total_cells": 559_872,
        "methods": (
            "pact",
            "pact_no_prices",
            "pact_congestion_only",
            "pact_conflict_only",
        ),
    },
    "log-linear-r2": {
        "cell_plan_family": "log_linear_exploratory",
        "evidence_class": "confirmatory",
        "inference_class": "exploratory_sensitivity",
        "shards": 4,
        "manifests_per_shard": 243,
        "cells_per_shard": 2_916,
        "total_cells": 11_664,
        "methods": ("pact", "pact_log_linear"),
    },
    "established-baseline-r1": {
        "cell_plan_family": "established_baseline_exploratory",
        "evidence_class": "confirmatory",
        "inference_class": "exploratory_sensitivity",
        "shards": 4,
        "manifests_per_shard": 243,
        "cells_per_shard": 4_374,
        "total_cells": 17_496,
        "methods": ("pact", "alns", "dgls"),
    },
}


@dataclass(slots=True)
class PackageReport:
    phase: str
    package_root: str
    status: str = "PASS"
    errors: list[str] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    checked_files: int = 0
    checked_bytes: int = 0

    @property
    def exit_code(self) -> int:
        if self.errors:
            return EXIT_INVALID
        if self.missing:
            return EXIT_INCOMPLETE
        return EXIT_OK

    def finish(self) -> PackageReport:
        self.status = (
            "INVALID" if self.errors else "INCOMPLETE" if self.missing else "PASS"
        )
        return self

    def as_dict(self) -> dict[str, Any]:
        return {
            "schema": "pact.replication-verification/v1",
            "phase": self.phase,
            "package_root": self.package_root,
            "status": self.status,
            "checked_files": self.checked_files,
            "checked_bytes": self.checked_bytes,
            "errors": self.errors,
            "missing": self.missing,
            "warnings": self.warnings,
        }


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _load_json(path: Path, label: str, report: PackageReport) -> Any | None:
    if not path.is_file():
        report.missing.append(f"missing {label}: {path.name}")
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        report.errors.append(f"invalid {label}: {exc}")
        return None


def _safe_relative_path(value: Any) -> str:
    if not isinstance(value, str) or not value:
        raise ValueError("path must be a non-empty string")
    if "\\" in value:
        raise ValueError("path must use POSIX separators")
    path = PurePosixPath(value)
    if path.is_absolute() or any(part in {"", ".", ".."} for part in path.parts):
        raise ValueError("path must be normalized and relative")
    return str(path)


def _resolve_payload(root: Path, relative: str) -> Path:
    candidate = root.joinpath(*PurePosixPath(relative).parts)
    resolved_root = root.resolve()
    resolved = candidate.resolve(strict=False)
    try:
        resolved.relative_to(resolved_root)
    except ValueError as exc:
        raise ValueError("path escapes package root") from exc
    return candidate


def _family_items(lock: Mapping[str, Any], report: PackageReport) -> list[Mapping[str, Any]]:
    raw = lock.get("families")
    if isinstance(raw, Mapping):
        items: list[Mapping[str, Any]] = []
        for family_id, value in raw.items():
            if not isinstance(value, Mapping):
                report.errors.append(f"family {family_id!r} must be an object")
                continue
            item = dict(value)
            item.setdefault("family_id", family_id)
            items.append(item)
        return items
    if isinstance(raw, list):
        items = []
        for index, item in enumerate(raw):
            if not isinstance(item, Mapping):
                report.errors.append(f"family entry {index} must be an object")
            else:
                items.append(item)
        return items
    report.errors.append("PACKAGE_LOCK.families must be an object or list")
    return []


def _require_sha(value: Any, field_name: str, report: PackageReport, *, digest: bool = False) -> None:
    pattern = DIGEST_RE if digest else SHA256_RE
    if not isinstance(value, str) or not pattern.fullmatch(value):
        report.errors.append(f"{field_name} must match {pattern.pattern}")


def _require_git_revision(value: Any, field_name: str, report: PackageReport) -> None:
    if not isinstance(value, str) or not GIT_REVISION_RE.fullmatch(value):
        report.errors.append(f"{field_name} must be a 40-character lowercase Git SHA")


def _sha_or_missing(
    value: Any,
    field_name: str,
    phase: str,
    report: PackageReport,
    *,
    digest: bool = False,
) -> None:
    if phase == "intake" and value in {None, "", "TBD"}:
        report.missing.append(field_name)
        return
    _require_sha(value, field_name, report, digest=digest)


def _git_revision_or_missing(
    value: Any, field_name: str, phase: str, report: PackageReport
) -> None:
    if phase == "intake" and value in {None, "", "TBD"}:
        report.missing.append(field_name)
        return
    _require_git_revision(value, field_name, report)


def _validate_lock(lock: Mapping[str, Any], phase: str, report: PackageReport) -> None:
    if lock.get("schema") != "pact.replication-package-lock/v1":
        report.errors.append("PACKAGE_LOCK.schema must be pact.replication-package-lock/v1")
    expected_status = "LOCKED" if phase == "final" else {"PROPOSED", "LOCKED"}
    status = lock.get("status")
    if (phase == "final" and status != expected_status) or (
        phase == "intake" and status not in expected_status
    ):
        report.errors.append(f"PACKAGE_LOCK.status is not valid for {phase}: {status!r}")
    if lock.get("comparison_policy_version") != "pact.replication-comparison-policy/v1":
        report.errors.append("PACKAGE_LOCK must bind comparison policy v1")
    raw_policy = lock.get("raw_missing_policy")
    if not isinstance(raw_policy, Mapping):
        report.errors.append("PACKAGE_LOCK.raw_missing_policy must be an object")
    elif (
        raw_policy.get("analysis_reproduction_minimum") != "JOURNAL_CSV_ONLY"
        or raw_policy.get("raw_replay_requires") != "RAW_COMPLETE"
        or raw_policy.get("missing_raw_is_analysis_pass") is not True
    ):
        report.errors.append("PACKAGE_LOCK.raw_missing_policy does not match the frozen policy")
    source = lock.get("submission_source")
    if not isinstance(source, Mapping):
        report.errors.append("PACKAGE_LOCK.submission_source must be an object")
    else:
        _git_revision_or_missing(
            source.get("commit"), "submission_source.commit", phase, report
        )
        _sha_or_missing(
            source.get("tree_sha256"),
            "submission_source.tree_sha256",
            phase,
            report,
        )

    families = _family_items(lock, report)
    ids = [item.get("family_id") for item in families]
    if len(ids) != len(set(ids)):
        report.errors.append("PACKAGE_LOCK contains duplicate family_id values")
    if set(ids) != set(CANONICAL_FAMILIES):
        report.errors.append(
            "PACKAGE_LOCK must contain exactly: "
            + ", ".join(sorted(CANONICAL_FAMILIES))
        )
    for item in families:
        family_id = item.get("family_id")
        expected = CANONICAL_FAMILIES.get(str(family_id))
        if expected is None:
            report.errors.append(f"unknown family_id: {family_id!r}")
            continue
        for field_name in (
            "cell_plan_family",
            "evidence_class",
            "inference_class",
            "shards",
            "manifests_per_shard",
            "cells_per_shard",
            "total_cells",
        ):
            if item.get(field_name) != expected[field_name]:
                report.errors.append(
                    f"{family_id}.{field_name}: {item.get(field_name)!r} != "
                    f"{expected[field_name]!r}"
                )
        if tuple(item.get("methods", ())) != expected["methods"]:
            report.errors.append(f"{family_id}.methods do not match the frozen order")
        source_revision = item.get("source_revision")
        _git_revision_or_missing(
            source_revision, f"{family_id}.source_revision", phase, report
        )
        execution_revision = item.get("execution_revision")
        _git_revision_or_missing(
            execution_revision, f"{family_id}.execution_revision", phase, report
        )
        shard_contracts = item.get("shard_contracts")
        if not isinstance(shard_contracts, Mapping) or set(shard_contracts) != {
            "01",
            "02",
            "03",
            "04",
        }:
            if phase == "final":
                report.errors.append(
                    f"{family_id}.shard_contracts must contain exactly 01 through 04"
                )
            else:
                report.missing.append(f"{family_id}.shard_contracts[01..04]")
        else:
            release_ids: set[str] = set()
            for shard, contract in shard_contracts.items():
                if not isinstance(contract, Mapping):
                    report.errors.append(
                        f"{family_id}.shard_contracts.{shard} must be an object"
                    )
                    continue
                release_id = contract.get("release_id")
                if phase == "intake" and release_id in {None, "", "TBD"}:
                    report.missing.append(
                        f"{family_id}.shard_contracts.{shard}.release_id"
                    )
                elif not isinstance(release_id, str) or not release_id:
                    report.errors.append(
                        f"{family_id}.shard_contracts.{shard}.release_id is required"
                    )
                else:
                    release_ids.add(release_id)
                for field_name in (
                    "release_checksum",
                    "cell_plan_checksum",
                    "manifest_list_checksum",
                    "runlist_file_sha256",
                ):
                    _sha_or_missing(
                        contract.get(field_name),
                        f"{family_id}.shard_contracts.{shard}.{field_name}",
                        phase,
                        report,
                    )
            if phase == "final" and len(release_ids) != 4:
                report.errors.append(
                    f"{family_id}.shard_contracts release IDs must be unique"
                )
        if family_id in {"log-linear-r2", "established-baseline-r1"}:
            release_set_checksum = item.get("release_set_checksum")
            _sha_or_missing(
                release_set_checksum,
                f"{family_id}.release_set_checksum",
                phase,
                report,
            )
        for field_name in (
            "protocol_checksum",
            "manifest_index_sha256",
            "parameters_checksum",
            "repo_tree_sha256",
        ):
            value = item.get(field_name)
            _sha_or_missing(value, f"{family_id}.{field_name}", phase, report)
        image = item.get("image")
        if not isinstance(image, Mapping):
            report.errors.append(f"{family_id}.image must be an object")
            continue
        for field_name in (
            "image_id",
            "image_config_digest",
            "image_manifest_digest",
            "release_execution_image",
        ):
            value = image.get(field_name)
            _sha_or_missing(
                value,
                f"{family_id}.image.{field_name}",
                phase,
                report,
                digest=True,
            )
        image_index_digest = image.get("image_index_digest")
        if image_index_digest not in (None, "", "TBD"):
            _sha_or_missing(
                image_index_digest,
                f"{family_id}.image.image_index_digest",
                phase,
                report,
                digest=True,
            )
        tar_sha = image.get("tar_sha256")
        _sha_or_missing(
            tar_sha, f"{family_id}.image.tar_sha256", phase, report
        )
        tar_size = image.get("tar_size_bytes")
        if not isinstance(tar_size, int) or isinstance(tar_size, bool) or tar_size <= 0:
            if phase == "intake" and tar_size in {None, "", "TBD"}:
                report.missing.append(f"{family_id}.image.tar_size_bytes")
            else:
                report.errors.append(f"{family_id}.image.tar_size_bytes must be positive")


def _manifest_entries(manifest: Mapping[str, Any], report: PackageReport) -> list[Mapping[str, Any]]:
    if manifest.get("schema") != "pact.replication-artifact-manifest/v1":
        report.errors.append(
            "ARTIFACT_MANIFEST.schema must be pact.replication-artifact-manifest/v1"
        )
    entries = manifest.get("files")
    if not isinstance(entries, list):
        report.errors.append("ARTIFACT_MANIFEST.files must be a list")
        return []
    return [entry for entry in entries if isinstance(entry, Mapping)]


def _verify_manifest(root: Path, manifest: Mapping[str, Any], report: PackageReport) -> set[str]:
    paths: set[str] = set()
    folded: set[str] = set()
    for index, entry in enumerate(_manifest_entries(manifest, report)):
        try:
            relative = _safe_relative_path(entry.get("path"))
            candidate = _resolve_payload(root, relative)
        except ValueError as exc:
            report.errors.append(f"manifest file {index}: {exc}")
            continue
        if relative in {"ARTIFACT_MANIFEST.json", "SHA256SUMS.txt"}:
            report.errors.append(f"manifest must not hash control file {relative}")
        if relative in paths or relative.casefold() in folded:
            report.errors.append(f"duplicate/case-colliding manifest path: {relative}")
            continue
        paths.add(relative)
        folded.add(relative.casefold())
        expected_sha = entry.get("sha256")
        _require_sha(expected_sha, f"manifest[{relative}].sha256", report)
        expected_size = entry.get("size_bytes")
        if not candidate.is_file():
            report.missing.append(relative)
            continue
        if candidate.is_symlink():
            report.errors.append(f"payload must not be a symlink: {relative}")
            continue
        actual_size = candidate.stat().st_size
        if expected_size != actual_size:
            report.errors.append(
                f"size mismatch for {relative}: {actual_size} != {expected_size}"
            )
        actual_sha = sha256_file(candidate)
        if actual_sha != expected_sha:
            report.errors.append(
                f"SHA-256 mismatch for {relative}: {actual_sha} != {expected_sha}"
            )
        report.checked_files += 1
        report.checked_bytes += actual_size
    actual_payload = {
        path.relative_to(root).as_posix()
        for path in root.rglob("*")
        if path.is_file()
        and path.relative_to(root).as_posix()
        not in {"ARTIFACT_MANIFEST.json", "SHA256SUMS.txt"}
    }
    unmanifested = sorted(actual_payload - paths)
    if unmanifested:
        report.errors.append(f"unmanifested package files: {unmanifested}")
    return paths


def _parse_sha256s(path: Path, report: PackageReport) -> dict[str, str]:
    result: dict[str, str] = {}
    if not path.is_file():
        report.missing.append("SHA256SUMS.txt")
        return result
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeDecodeError) as exc:
        report.errors.append(f"cannot read SHA256SUMS.txt: {exc}")
        return result
    for line_number, line in enumerate(lines, 1):
        match = re.fullmatch(r"([0-9a-f]{64})  (.+)", line)
        if not match:
            report.errors.append(f"invalid SHA256SUMS.txt line {line_number}")
            continue
        digest, raw_path = match.groups()
        try:
            relative = _safe_relative_path(raw_path)
        except ValueError as exc:
            report.errors.append(f"SHA256SUMS line {line_number}: {exc}")
            continue
        if relative == "SHA256SUMS.txt":
            report.errors.append("SHA256SUMS.txt must not hash itself")
        if relative in result:
            report.errors.append(f"duplicate SHA256SUMS path: {relative}")
        result[relative] = digest
    return result


def _verify_sums(root: Path, paths: set[str], report: PackageReport) -> None:
    sums = _parse_sha256s(root / "SHA256SUMS.txt", report)
    expected_paths = paths | {"ARTIFACT_MANIFEST.json"}
    if set(sums) != expected_paths:
        missing = sorted(expected_paths - set(sums))
        extra = sorted(set(sums) - expected_paths)
        if missing:
            report.errors.append(f"SHA256SUMS is missing paths: {missing}")
        if extra:
            report.errors.append(f"SHA256SUMS has unmanifested paths: {extra}")
    for relative, expected in sums.items():
        try:
            candidate = _resolve_payload(root, relative)
        except ValueError as exc:
            report.errors.append(f"SHA256SUMS {relative}: {exc}")
            continue
        if candidate.is_file() and sha256_file(candidate) != expected:
            report.errors.append(f"SHA256SUMS mismatch: {relative}")


def _verify_raw_availability(root: Path, report: PackageReport) -> None:
    _verify_raw_availability_path(root / "RAW_AVAILABILITY.json", report, require_complete=True)


def _verify_raw_availability_path(
    path: Path, report: PackageReport, *, require_complete: bool
) -> None:
    payload = _load_json(path, "raw availability", report)
    if payload is None:
        return
    if not isinstance(payload, Mapping) or payload.get("schema") != "pact.replication-raw-availability/v1":
        report.errors.append(
            "RAW_AVAILABILITY.schema must be pact.replication-raw-availability/v1"
        )
    records = payload.get("records") if isinstance(payload, Mapping) else None
    if not isinstance(records, list):
        report.errors.append("RAW_AVAILABILITY.records must be a list")
        return
    seen: set[tuple[str, str]] = set()
    for index, record in enumerate(records):
        if not isinstance(record, Mapping):
            report.errors.append(f"raw record {index} must be an object")
            continue
        key = (str(record.get("family_id")), str(record.get("shard")))
        if key in seen:
            report.errors.append(f"duplicate raw availability record: {key}")
        seen.add(key)
        if key[0] not in CANONICAL_FAMILIES:
            report.errors.append(f"unknown raw family: {key[0]}")
        if record.get("status") not in RAW_STATUSES:
            report.errors.append(f"invalid raw status for {key}: {record.get('status')}")
        if record.get("verification") not in {"reported", "verified"}:
            report.errors.append(f"raw record {key} must state reported/verified")
        elif record.get("verification") != "verified":
            report.missing.append(f"raw availability not verified: {key}")
    expected = {
        (family_id, f"{shard:02d}")
        for family_id in CANONICAL_FAMILIES
        for shard in range(1, 5)
    }
    if require_complete and seen != expected:
        report.errors.append(
            "RAW_AVAILABILITY must contain exactly one record for each of 16 family/shards"
        )


def _scan_result_rows(
    root: Path,
    manifest: Mapping[str, Any],
    lock: Mapping[str, Any],
    report: PackageReport,
) -> None:
    """Check canonical identity/count fields without loading large CSVs into memory."""
    by_family: dict[str, dict[str, Any]] = {}
    lock_families = {
        str(item.get("family_id")): item for item in _family_items(lock, report)
    }
    seen_family_shards: set[tuple[str, str]] = set()
    row_roles = {
        "released_rows": None,
        "primary_episode_csv": "primary-r2",
        "core_ablation_episode_csv": "ablation-core-r2",
        "log_linear_episode_csv": "log-linear-r2",
        "established_episode_csv": "established-baseline-r1",
    }
    for entry in _manifest_entries(manifest, report):
        role = str(entry.get("role"))
        if role not in row_roles:
            continue
        family_id = str(entry.get("family_id") or row_roles[role])
        if row_roles[role] is not None and family_id != row_roles[role]:
            report.errors.append(f"{role} is assigned to wrong family {family_id!r}")
            continue
        shard = str(entry.get("shard"))
        expected = CANONICAL_FAMILIES.get(family_id)
        if expected is None:
            report.errors.append(f"released_rows has unknown family_id {family_id!r}")
            continue
        family_lock = lock_families.get(family_id, {})
        shard_contracts = family_lock.get("shard_contracts", {})
        shard_contract = (
            shard_contracts.get(shard, {})
            if isinstance(shard_contracts, Mapping)
            else {}
        )
        family_shard = (family_id, shard)
        if family_shard in seen_family_shards:
            report.errors.append(f"multiple released_rows files for {family_id} shard {shard}")
        seen_family_shards.add(family_shard)
        try:
            relative = _safe_relative_path(entry.get("path"))
            path = _resolve_payload(root, relative)
        except ValueError as exc:
            report.errors.append(f"released_rows path: {exc}")
            continue
        if not path.is_file() or path.suffix.lower() != ".csv":
            continue
        key_set: set[tuple[str, ...]] = set()
        methods: set[str] = set()
        count = 0
        with path.open("r", encoding="utf-8", newline="") as stream:
            reader = csv.DictReader(stream)
            required = {
                "episode_id",
                "method",
                "gamma",
                "seed_slot",
                "repetition_index",
                "cell_plan_family",
            }
            missing_columns = required - set(reader.fieldnames or ())
            if missing_columns:
                report.errors.append(f"{relative} lacks columns {sorted(missing_columns)}")
                continue
            for row_number, row in enumerate(reader, 2):
                count += 1
                method = row["method"]
                methods.add(method)
                key = (
                    family_id,
                    shard,
                    row["episode_id"],
                    method,
                    row["gamma"],
                    row["seed_slot"],
                    row["repetition_index"],
                )
                if key in key_set:
                    report.errors.append(f"duplicate cell key in {relative}:{row_number}")
                    break
                key_set.add(key)
                if row["cell_plan_family"] != expected["cell_plan_family"]:
                    report.errors.append(f"wrong cell_plan_family in {relative}:{row_number}")
                    break
                if row.get("evidence_class") and row["evidence_class"] != expected["evidence_class"]:
                    report.errors.append(f"wrong evidence_class in {relative}:{row_number}")
                    break
                if (
                    "inference_class" in row
                    and row["inference_class"]
                    and row["inference_class"] != expected["inference_class"]
                ):
                    report.errors.append(f"wrong inference_class in {relative}:{row_number}")
                    break
                identity_checks = {
                    "execution_revision": family_lock.get("execution_revision"),
                    "execution_image": (
                        family_lock.get("image", {}).get("release_execution_image")
                        if isinstance(family_lock.get("image"), Mapping)
                        else None
                    ),
                    "protocol_checksum": family_lock.get("protocol_checksum"),
                    "cell_plan_checksum": shard_contract.get("cell_plan_checksum"),
                    "parameters_checksum": family_lock.get("parameters_checksum"),
                }
                for field_name, expected_value in identity_checks.items():
                    if row.get(field_name) and expected_value and row[field_name] != expected_value:
                        report.errors.append(
                            f"wrong {field_name} in {relative}:{row_number}"
                        )
                        break
                release_id = shard_contract.get("release_id")
                if row.get("release_id") and row["release_id"] != release_id:
                    report.errors.append(f"wrong release_id in {relative}:{row_number}")
                    break
                for value in row.values():
                    if isinstance(value, str) and value.strip().lower() in {
                        "nan",
                        "+nan",
                        "-nan",
                        "inf",
                        "+inf",
                        "-inf",
                        "infinity",
                    }:
                        report.errors.append(f"non-finite value in {relative}:{row_number}")
                        break
        if count != expected["cells_per_shard"]:
            report.errors.append(
                f"{relative} has {count} rows; expected {expected['cells_per_shard']}"
            )
        if methods != set(expected["methods"]):
            report.errors.append(f"{relative} method set is {sorted(methods)}")
        aggregate = by_family.setdefault(family_id, {"rows": 0, "shards": set()})
        aggregate["rows"] += count
        aggregate["shards"].add(shard)
    for family_id, aggregate in by_family.items():
        expected = CANONICAL_FAMILIES[family_id]
        if len(aggregate["shards"]) == 4 and aggregate["rows"] != expected["total_cells"]:
            report.errors.append(
                f"{family_id} has {aggregate['rows']} total rows; expected {expected['total_cells']}"
            )


def _verify_deep_roles_and_images(
    root: Path,
    manifest: Mapping[str, Any],
    lock: Mapping[str, Any],
    report: PackageReport,
) -> None:
    entries = _manifest_entries(manifest, report)
    roles = [str(entry.get("role")) for entry in entries]
    required_counts = {
        "primary_episode_csv": 4,
        "core_ablation_episode_csv": 4,
        "log_linear_episode_csv": 4,
        "log_linear_cell_plan_lock": 4,
        "established_episode_csv": 4,
        "operator_closure_archive": 16,
        "frozen_inputs_archive": 1,
        "runtime_protocol": 1,
        "docker_image_tar": 4,
        "expected_primary_summary": 1,
        "expected_core_ablation_summary": 1,
        "expected_log_linear_summary": 1,
        "expected_pact_reference_report": 1,
        "expected_established_summary": 1,
        "smoke_contract": 1,
        "full_rerun_contract": 1,
    }
    for role, expected_count in required_counts.items():
        actual_count = roles.count(role)
        if actual_count != expected_count:
            report.errors.append(
                f"role {role} occurs {actual_count} times; expected {expected_count}"
            )

    submission = lock.get("submission_source")
    submission_commit = (
        submission.get("commit") if isinstance(submission, Mapping) else None
    )
    for kind, role in (("smoke", "smoke_contract"), ("full", "full_rerun_contract")):
        matches = [entry for entry in entries if entry.get("role") == role]
        if len(matches) != 1:
            continue
        try:
            relative = _safe_relative_path(matches[0].get("path"))
            path = _resolve_payload(root, relative)
            contract = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError, json.JSONDecodeError) as exc:
            report.errors.append(f"cannot read {role}: {exc}")
            continue
        if not isinstance(contract, Mapping):
            report.errors.append(f"{role} must be a JSON object")
            continue
        if contract.get("schema") != "pact.replication-rerun-contract/v1":
            report.errors.append(f"{role} has incompatible schema")
        if contract.get("kind") != kind:
            report.errors.append(f"{role} kind must be {kind}")
        if contract.get("submission_commit") != submission_commit:
            report.errors.append(f"{role} is not bound to submission commit")
        steps = contract.get("steps")
        if not isinstance(steps, list) or not steps:
            report.errors.append(f"{role} must contain at least one step")

    family_locks = {
        str(item.get("family_id")): item for item in _family_items(lock, report)
    }
    image_entries = [entry for entry in entries if entry.get("role") == "docker_image_tar"]
    image_families = [str(entry.get("family_id")) for entry in image_entries]
    if set(image_families) != set(CANONICAL_FAMILIES) or len(image_families) != 4:
        report.errors.append("docker_image_tar entries must cover each canonical family once")
        return
    try:
        from scripts.verify_runtime_image_archive import verify_runtime_image_archive
    except ImportError as exc:
        report.errors.append(f"cannot load image archive verifier: {exc}")
        return
    for entry in image_entries:
        family_id = str(entry["family_id"])
        family = family_locks.get(family_id, {})
        image = family.get("image")
        if not isinstance(image, Mapping):
            continue
        try:
            relative = _safe_relative_path(entry.get("path"))
            archive = _resolve_payload(root, relative)
            verified = verify_runtime_image_archive(
                archive,
                str(image.get("image_manifest_digest")),
                expected_archive_sha256=str(image.get("tar_sha256")),
                expected_index_digest=(
                    str(image.get("image_index_digest"))
                    if image.get("image_index_digest") not in (None, "", "TBD")
                    else None
                ),
            )
        except (OSError, ValueError) as exc:
            report.errors.append(f"invalid image archive for {family_id}: {exc}")
            continue
        if verified["image_config_digest"] != image.get("image_config_digest"):
            report.errors.append(f"image config digest mismatch for {family_id}")
        if verified["image_manifest_digest"] != image.get("image_manifest_digest"):
            report.errors.append(
                f"image manifest digest mismatch for {family_id}; an OCI index digest "
                "must be recorded separately as image_index_digest"
            )
        locked_index = image.get("image_index_digest")
        verified_index = verified["image_index_digest"]
        if verified_index is not None and locked_index in (None, "", "TBD"):
            report.errors.append(
                f"nested image archive for {family_id} must record image_index_digest"
            )
        elif locked_index not in (None, "", "TBD") and verified_index != locked_index:
            report.errors.append(f"image index digest mismatch for {family_id}")
        if image.get("image_id") != verified["image_config_digest"]:
            report.errors.append(f"Docker image ID does not match config digest for {family_id}")


def verify_package(package_root: str | Path, *, phase: str = "final", scan_rows: bool = True) -> PackageReport:
    if phase not in {"intake", "final"}:
        raise ValueError("phase must be intake or final")
    root = Path(package_root)
    report = PackageReport(phase=phase, package_root=str(root.resolve()))
    if not root.is_dir():
        report.errors.append(f"package root is not a directory: {root}")
        return report.finish()

    lock_name = "PACKAGE_LOCK.json" if phase == "final" else "PACKAGE_LOCK.proposed.json"
    lock = _load_json(root / lock_name, "package lock", report)
    if isinstance(lock, Mapping):
        _validate_lock(lock, phase, report)

    if phase == "intake":
        raw = root / "RAW_AVAILABILITY.proposed.json"
        if raw.is_file():
            _verify_raw_availability_path(raw, report, require_complete=False)
        else:
            report.missing.append("missing raw availability: RAW_AVAILABILITY.proposed.json")
        return report.finish()

    manifest = _load_json(root / "ARTIFACT_MANIFEST.json", "artifact manifest", report)
    if isinstance(manifest, Mapping):
        paths = _verify_manifest(root, manifest, report)
        _verify_sums(root, paths, report)
        if scan_rows and isinstance(lock, Mapping):
            _verify_deep_roles_and_images(root, manifest, lock, report)
            _scan_result_rows(root, manifest, lock, report)
    _verify_raw_availability(root, report)
    return report.finish()


def floats_equal(left: float, right: float, *, rtol: float, atol: float) -> bool:
    """Comparison primitive used by reproduction tests and report comparators."""
    if not (math.isfinite(left) and math.isfinite(right)):
        return False
    return abs(left - right) <= atol + rtol * abs(right)
