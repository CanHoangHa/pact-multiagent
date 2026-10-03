#!/usr/bin/env python3
"""Derive an anonymous PROPOSED package from an immutable finalized parent RC."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
from pathlib import Path

from prepare_staging_revision import json_bytes

REMAPPED_PARENT = {
    "PACKAGE_LOCK.proposed.json": "reports/pre-finalization/PACKAGE_LOCK.proposed.json",
    "RAW_AVAILABILITY.proposed.json": "reports/pre-finalization/RAW_AVAILABILITY.proposed.json",
    "README-HANDOFF.txt": "reports/pre-finalization/README-HANDOFF.txt",
}
TEXT_SUFFIXES = {".json", ".md", ".ps1", ".py", ".sh", ".toml", ".txt", ".yaml", ".yml"}
SOURCE_REFERENCE_REPLACEMENTS = {
    "expected/statistics/primary.json": "artifact/results/statistics/confirmatory-v6-active-v5-r2-primary.json",
    "expected/statistics/log-linear.json": "artifact/results/statistics/confirmatory-v6-active-v5-r2-log-linear.json",
}


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _portable_string(value: str) -> str:
    normalized = value.replace("\\", "/")
    marker = "/artifact/results/"
    if marker in normalized:
        return "artifact/results/" + normalized.split(marker, 1)[1]
    if re.match(r"^[A-Za-z]:/Users/[^/]+/", normalized, re.IGNORECASE):
        return f"<HOST_PATH>/{Path(normalized).name}"
    if re.match(r"^/(home/[^/]+|mnt/[A-Za-z])(/|$)", normalized, re.IGNORECASE):
        return f"<HOST_PATH>/{Path(normalized).name}"
    return value


def _portable_json(value):
    if isinstance(value, dict):
        return {key: _portable_json(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_portable_json(item) for item in value]
    if isinstance(value, str):
        return _portable_string(value)
    return value


def _sanitize_text(data: bytes, suffix: str) -> bytes:
    if suffix == ".json":
        value = json.loads(data)
        portable = _portable_json(value)
        return data if portable == value else json_bytes(portable)
    text = data.decode("utf-8")
    text = re.sub(r"[A-Za-z]:\\Users\\[^\\\s'\"]+", "<HOST_PATH>", text, flags=re.IGNORECASE)
    text = re.sub(r"/home/[A-Za-z0-9._-]+/[^\s'\"`]+", "<HOST_PATH>", text, flags=re.IGNORECASE)
    text = re.sub(r"/mnt/[A-Za-z]/[^\s'\"`]+", "<HOST_PATH>", text, flags=re.IGNORECASE)
    return text.encode("utf-8")


def _git(source: Path, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=source, check=True, capture_output=True, text=True).stdout.strip()


def derive(parent: Path, output: Path, source: Path) -> dict[str, object]:
    parent, output, source = parent.resolve(), output.resolve(), source.resolve()
    if output.exists():
        raise FileExistsError("derived proposal output must be new")
    if _git(source, "status", "--porcelain"):
        raise ValueError("source checkout must be clean")
    commit = _git(source, "rev-parse", "HEAD")
    manifest_path = parent / "reports/pre-finalization/ARTIFACT_MANIFEST.proposed.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    output.mkdir(parents=True)
    entries: dict[str, dict[str, object]] = {}
    omitted_archives: list[dict[str, str]] = []
    refreshed: list[str] = []
    sanitized: list[str] = []
    for old in manifest["files"]:
        relative = str(old["path"])
        source_relative = REMAPPED_PARENT.get(relative, relative)
        original = parent / source_relative
        if not original.is_file() or original.stat().st_size != old["size_bytes"] or sha256(original) != old["sha256"]:
            raise ValueError(f"parent payload differs from embedded proposal manifest: {relative}")
        if relative.endswith(".zip") and "/source/submission-source-" in f"/{relative}":
            omitted_archives.append({"path": relative, "sha256": str(old["sha256"])})
            continue
        target = output / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        os.link(original, target)
        entry = dict(old)
        source_candidate = source / relative
        if old.get("role") in {"reproduction_tooling", "reproduction_library_or_test"} and source_candidate.is_file():
            temporary = target.with_name(target.name + ".new")
            shutil.copyfile(source_candidate, temporary)
            os.replace(temporary, target)
            refreshed.append(relative)
        elif relative in SOURCE_REFERENCE_REPLACEMENTS:
            temporary = target.with_name(target.name + ".new")
            shutil.copyfile(source / SOURCE_REFERENCE_REPLACEMENTS[relative], temporary)
            os.replace(temporary, target)
            sanitized.append(relative)
        elif target.suffix.lower() in TEXT_SUFFIXES and target.stat().st_size <= 20 * 1024 * 1024:
            before = target.read_bytes()
            after = _sanitize_text(before, target.suffix.lower())
            if after != before:
                temporary = target.with_name(target.name + ".new")
                temporary.write_bytes(after)
                os.replace(temporary, target)
                sanitized.append(relative)
        entry["sha256"], entry["size_bytes"] = sha256(target), target.stat().st_size
        entries[relative] = entry

    for relative, role in (
        ("reproduce/audit_anonymity.py", "reproduction_tooling"),
        ("reproduce/derive_anonymous_proposal.py", "reproduction_tooling"),
        ("artifact/tests/coordination/test_anonymity_audit.py", "reproduction_library_or_test"),
    ):
        target = output / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source / relative, target)
        entries[relative] = {"path": relative, "role": role, "sha256": sha256(target), "size_bytes": target.stat().st_size}
        refreshed.append(relative)

    patch = output / "reports/UNCOMMITTED_TOOLING.patch"
    patch.parent.mkdir(parents=True, exist_ok=True)
    patch.write_bytes(b"")
    if "reports/UNCOMMITTED_TOOLING.patch" in entries:
        entries["reports/UNCOMMITTED_TOOLING.patch"].update(sha256=sha256(patch), size_bytes=0)

    derivation = {
        "schema": "pact.anonymous-proposal-derivation/v1",
        "status": "PROPOSED_NOT_FINAL",
        "parent_package_version": json.loads((parent / "PACKAGE_LOCK.json").read_text())["package_version"],
        "parent_artifact_manifest_sha256": sha256(parent / "ARTIFACT_MANIFEST.json"),
        "source_commit": commit,
        "scientific_rows_modified": False,
        "refreshed_files": sorted(set(refreshed)),
        "sanitized_metadata_files": sorted(set(sanitized)),
        "omitted_historical_source_archives": omitted_archives,
    }
    derivation_path = output / "reports/ANONYMITY_DERIVATION.json"
    derivation_path.write_bytes(json_bytes(derivation))
    entries["reports/ANONYMITY_DERIVATION.json"] = {
        "path": "reports/ANONYMITY_DERIVATION.json", "role": "package_metadata",
        "sha256": sha256(derivation_path), "size_bytes": derivation_path.stat().st_size,
    }
    final_manifest = {"schema": manifest["schema"], "files": sorted(entries.values(), key=lambda item: str(item["path"]).encode())}
    raw = json_bytes(final_manifest)
    (output / "ARTIFACT_MANIFEST.proposed.json").write_bytes(raw)
    sums = {str(item["path"]): str(item["sha256"]) for item in final_manifest["files"]}
    sums["ARTIFACT_MANIFEST.proposed.json"] = hashlib.sha256(raw).hexdigest()
    (output / "SHA256SUMS.proposed.txt").write_text(
        "".join(f"{sums[path]}  {path}\n" for path in sorted(sums, key=str.encode)), encoding="utf-8", newline="\n")
    return derivation


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--parent-root", type=Path, required=True)
    parser.add_argument("--output-root", type=Path, required=True)
    parser.add_argument("--source-root", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(derive(args.parent_root, args.output_root, args.source_root), indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
