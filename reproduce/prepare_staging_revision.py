#!/usr/bin/env python3
"""Create a verified, normalized PROPOSED revision; never publish an RC.

Original ZIPs/closures are immutable. This tool repairs packaging, not source
governance: it does not invent reference results, select smoke cells, freeze a
submission commit, run benchmarks, or change experiment identities.
"""
from __future__ import annotations

import argparse
import copy
import hashlib
import json
import shutil
import stat
import subprocess
import zipfile
from pathlib import Path, PurePosixPath
from typing import Any

from review_staging_archive import CONTROLS, _relative, review_archive


def digest_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as source:
        for block in iter(lambda: source.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def json_bytes(value: Any) -> bytes:
    return (json.dumps(value, indent=2, sort_keys=True, ensure_ascii=False) + "\n").encode()


def is_cache(path: str) -> bool:
    return "__pycache__" in PurePosixPath(path).parts or path.endswith(".pyc")


def extract_verified(archive_path: Path, output: Path) -> tuple[dict, dict, list[str]]:
    if output.exists():
        raise FileExistsError(f"refusing to overwrite {output}")
    review = review_archive(archive_path, metadata_only=True)
    # Only generated caches may be omitted. Every other input error is fatal.
    fatal = [error for error in review["errors"] if not (
        error.startswith("unmanifested ZIP payload: ")
        and is_cache(error.removeprefix("unmanifested ZIP payload: "))
    )]
    if fatal:
        raise ValueError(f"input metadata invalid: {fatal}")
    with zipfile.ZipFile(archive_path) as archive:
        candidates = [n for n in archive.namelist() if n.endswith("ARTIFACT_MANIFEST.proposed.json")]
        candidates = [n for n in candidates if all(other.startswith(n.removesuffix("ARTIFACT_MANIFEST.proposed.json")) for other in candidates)]
        if len(candidates) != 1:
            raise ValueError("cannot identify unique active proposed manifest")
        name = candidates[0]
        prefix = name.removesuffix("ARTIFACT_MANIFEST.proposed.json")
        manifest = json.loads(archive.read(name))
        allowed = {entry["path"]: entry for entry in manifest["files"]}
        required_bytes = sum(entry["size_bytes"] for entry in allowed.values())
        parent = output.parent
        parent.mkdir(parents=True, exist_ok=True)
        if shutil.disk_usage(parent).free < required_bytes + 1024**3:
            raise ValueError("insufficient disk space for a separate derived staging revision")
        output.mkdir()
        omitted = []
        for item in archive.infolist():
            if item.filename.rstrip("/") == prefix.rstrip("/"):
                continue
            if not item.filename.startswith(prefix):
                raise ValueError("ZIP member outside staging root")
            relative = _relative(item.filename[len(prefix):].rstrip("/"))
            if stat.S_ISLNK(item.external_attr >> 16):
                raise ValueError(f"symlink member rejected: {relative}")
            if item.is_dir():
                continue
            if is_cache(relative):
                # Hash/CRC verification still applies to manifested cache bytes.
                if relative in allowed:
                    data = archive.read(item)
                    entry = allowed[relative]
                    if len(data) != entry["size_bytes"] or hashlib.sha256(data).hexdigest() != entry["sha256"]:
                        raise ValueError(f"cache payload checksum mismatch: {relative}")
                omitted.append(relative)
                continue
            if relative not in allowed and relative not in CONTROLS:
                raise ValueError(f"unmanifested payload: {relative}")
            target = output / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            h = hashlib.sha256()
            size = 0
            with archive.open(item) as source, target.open("xb") as sink:
                for block in iter(lambda: source.read(1024 * 1024), b""):
                    sink.write(block)
                    h.update(block)
                    size += len(block)
            if relative in allowed:
                entry = allowed[relative]
                if h.hexdigest() != entry["sha256"] or size != entry["size_bytes"]:
                    raise ValueError(f"payload checksum/size mismatch: {relative}")
                print(f"verified-copy {relative}", flush=True)
        manifest["files"] = [entry for entry in manifest["files"] if not is_cache(entry["path"])]
    return manifest, review, omitted


def _git(source: Path, *args: str) -> bytes:
    result = subprocess.run(["git", *args], cwd=source, capture_output=True, check=True)
    return result.stdout


def prepare(archive_path: Path, output: Path, source: Path, report_path: Path) -> dict:
    archive_path, output, source, report_path = [p.resolve() for p in (archive_path, output, source, report_path)]
    if report_path == output or output in report_path.parents or report_path == archive_path:
        raise ValueError("report must be outside both the derived package and input ZIP")
    if report_path.exists():
        raise FileExistsError(f"refusing to overwrite {report_path}")
    revision = _git(source, "rev-parse", "HEAD").decode().strip()
    manifest, input_review, omitted = extract_verified(archive_path, output)
    original_entries = copy.deepcopy(manifest["files"])
    entries = {item["path"]: item for item in manifest["files"]}
    original_lock = json.loads((output / "PACKAGE_LOCK.proposed.json").read_text(encoding="utf-8"))
    lock = copy.deepcopy(original_lock)

    def put(relative: str, data: bytes, role: str, **identity) -> None:
        relative = _relative(relative)
        target = output / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        entries[relative] = {"path": relative, "role": role, "size_bytes": len(data),
                             "sha256": hashlib.sha256(data).hexdigest(), **identity}

    # Retain superseded assembly metadata rather than silently rewriting its history.
    for relative in ["ARTIFACT_MANIFEST.proposed.json", "SHA256SUMS.proposed.txt",
                     "PACKAGE_LOCK.proposed.json", "README-HANDOFF.txt",
                     "reports/INTAKE_INVENTORY.json", "reports/FAMILY_VALIDATION.json",
                     "reports/MISSING_INPUTS.json", "reports/MISSING_INPUTS.md", "reports/TOOL_TESTS.json"]:
        existing = output / relative
        if existing.is_file():
            historical = "reports/historical-v8/" + relative
            put(historical, existing.read_bytes(), "historical_intake_metadata")
            if relative.startswith("reports/"):
                existing.unlink()
                entries.pop(relative, None)

    # Overlay only Git-tracked tooling from the exact revision, never ZIP-owned code.
    tracked = _git(source, "ls-files", "-z", "reproduce", "artifact/pact_artifact/reproduction",
                   "artifact/scripts/verify_runtime_image_archive.py",
                   "artifact/scripts/rebuild_established_baseline_rows.py",
                   "artifact/scripts/analyze_established_baseline_extension.py").decode().split("\0")
    tool_records = []
    for relative in sorted(filter(None, tracked)):
        if relative.startswith("reproduce/person1-snapshot-") or relative.endswith(".zip"):
            continue
        data = _git(source, "show", f"{revision}:{relative}")
        if relative in entries and (output / relative).read_bytes() != data:
            put("reports/historical-v8/tooling/" + relative, (output / relative).read_bytes(), "historical_tooling")
        put(relative, data, "reproduction_tooling")
        tool_records.append({"path": relative, "sha256": hashlib.sha256(data).hexdigest()})
    families = {item["family_id"]: item for item in lock["families"]}
    log_family = families["log-linear-r2"]
    releases = [entry["path"] for entry in entries.values()
                if entry["path"].startswith("families/log-linear-r2/inputs/") and entry["path"].endswith(".zip")]
    if len(releases) != 1:
        raise ValueError("expected exactly one log-linear release archive")
    release_relative = releases[0]
    if entries[release_relative]["sha256"] != log_family["legacy_metadata"]["release_package"]["sha256"]:
        raise ValueError("log-linear release archive SHA differs from package lock")
    entries[release_relative]["role"] = "release_archive"
    entries[release_relative]["family_id"] = "log-linear-r2"
    for entry in entries.values():
        if entry["path"].startswith("families/log-linear-r2/image/") and entry["path"].endswith(".image.json"):
            entry.update(role="docker_image_sidecar", family_id="log-linear-r2")
    release_records = []
    with zipfile.ZipFile(output / release_relative) as release:
        roots = [info.filename.removesuffix("release_set.json") for info in release.infolist()
                 if info.filename.endswith(log_family["release_directory"] + "/release_set.json")]
        if len(roots) != 1:
            raise ValueError("expected exactly one log-linear release-set root")
        root = roots[0]
        wanted = {root + "release_set.json": ("release_set_descriptor", None)}
        for shard in ("01", "02", "03", "04"):
            wanted[root + f"locks/shard-{shard}/cell_plan_lock.json"] = ("log_linear_cell_plan_lock", shard)
            wanted[root + f"releases/shard-{shard}/release.json"] = ("release_descriptor", shard)
            wanted[root + f"runlists/shard-{shard}.txt"] = ("release_runlist", shard)
        for member, (role, shard) in wanted.items():
            matches = [info for info in release.infolist() if info.filename == member]
            if len(matches) != 1 or matches[0].file_size > 128 * 1024**2:
                raise ValueError(f"missing/duplicate/oversized release metadata: {member}")
            data = release.read(matches[0])
            digest = hashlib.sha256(data).hexdigest()
            if role == "release_set_descriptor" and digest != log_family["release_set_checksum"]:
                raise ValueError("log-linear release-set byte checksum mismatch")
            if role == "release_runlist" and digest != log_family["shard_contracts"][shard]["runlist_file_sha256"]:
                raise ValueError(f"log-linear runlist checksum mismatch: {shard}")
            if role == "log_linear_cell_plan_lock":
                payload = json.loads(data)
                if payload.get("cell_plan_checksum") != log_family["shard_contracts"][shard]["cell_plan_checksum"]:
                    raise ValueError(f"log-linear cell-plan checksum mismatch: {shard}")
            destination = "families/log-linear-r2/release-view/" + member[len(root):]
            identity = {"family_id": "log-linear-r2"}
            if shard:
                identity["shard"] = shard
            put(destination, data, role, **identity)
            release_records.append({"member": member, "path": destination, "sha256": digest})

    missing_roles = ["expected_primary_summary", "expected_core_ablation_summary",
                     "expected_log_linear_summary", "expected_pact_reference_report",
                     "smoke_contract", "full_rerun_contract"]
    present_roles = {item["role"] for item in entries.values()}
    missing_roles = [role for role in missing_roles if role not in present_roles]
    blockers = ["Team-approved final submission commit/tree and exact source archive; do not freeze the old candidate",
                "Original released reference JSONs: " + ", ".join(role for role in missing_roles if role.startswith("expected_")),
                "Approved smoke/full argv contracts bound to the final submission commit",
                "Final package verification, analysis comparison, smoke execution and clean-room acceptance"]
    lock["unresolved_blockers"] = blockers
    lock["status"] = "PROPOSED"
    # Preserve source candidate/TBD and every runtime/image identity exactly.
    put("PACKAGE_LOCK.proposed.json", json_bytes(lock), "package_lock_proposal")
    provenance = {"schema": "pact.staging-revision/v1", "status": "PROPOSED_NOT_RC1",
                  "input_archive_sha256": digest_file(archive_path),
                  "input_archive_size_bytes": archive_path.stat().st_size,
                  "input_manifest_sha256": digest_file(output / "reports/historical-v8/ARTIFACT_MANIFEST.proposed.json"),
                  "tooling_source_revision": revision, "tooling_files": tool_records,
                  "omitted_generated_caches": sorted(omitted), "normalized_log_linear_metadata": release_records,
                  "original_operator_closures_unchanged": all(
                      entries[item["path"]]["sha256"] == item["sha256"]
                      for item in original_entries if item["role"] == "operator_closure_archive"),
                  "runtime_families_unchanged": lock["families"] == original_lock["families"],
                  "submission_source_unchanged": lock["submission_source"] == original_lock["submission_source"],
                  "missing_roles": missing_roles,
                  "gates_not_performed": ["final verification", "analysis comparison", "smoke/full execution", "paper build", "clean-room"]}
    put("reports/STAGING_REVISION.json", json_bytes(provenance), "intake_report")
    put("reports/MISSING_INPUTS.json", json_bytes({"status": "PROPOSED_NOT_RC1", "missing_roles": missing_roles, "blockers": blockers}), "intake_report")
    put("README-HANDOFF.txt", (
        "Derived staging v9: PROPOSED_NOT_RC1. Original v8 ZIP and operator archives are unchanged.\n"
        f"Reproduction tooling revision: {revision}. This is not the final submission commit.\n"
        "Established evaluator input/summary retained; log-linear release metadata normalized.\n"
        "Read reports/STAGING_REVISION.json and reports/MISSING_INPUTS.json. Historical metadata is audit-only.\n"
        "No full benchmark, smoke, analysis comparison or clean-room PASS is claimed.\n"
    ).encode(), "package_metadata")
    manifest["files"] = sorted(entries.values(), key=lambda item: item["path"].encode())
    manifest_data = json_bytes(manifest)
    (output / "ARTIFACT_MANIFEST.proposed.json").write_bytes(manifest_data)
    sums = {item["path"]: item["sha256"] for item in manifest["files"]}
    sums["ARTIFACT_MANIFEST.proposed.json"] = hashlib.sha256(manifest_data).hexdigest()
    sums_data = "".join(f"{sums[path]}  {path}\n" for path in sorted(sums, key=str.encode)).encode()
    (output / "SHA256SUMS.proposed.txt").write_bytes(sums_data)
    result = {"status": "PROPOSED_NOT_RC1", "input_metadata_review": input_review,
              "output_root": str(output), "manifest_entries": len(entries),
              "manifest_sha256": hashlib.sha256(manifest_data).hexdigest(),
              "sums_sha256": hashlib.sha256(sums_data).hexdigest(), "provenance": provenance}
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_bytes(json_bytes(result))
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", required=True, type=Path)
    parser.add_argument("--output-root", required=True, type=Path)
    parser.add_argument("--source-root", required=True, type=Path)
    parser.add_argument("--report", required=True, type=Path)
    args = parser.parse_args()
    result = prepare(args.archive, args.output_root, args.source_root, args.report)
    print(json.dumps({key: result[key] for key in ("status", "output_root", "manifest_entries", "manifest_sha256", "sums_sha256")}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
