#!/usr/bin/env python3
"""Export a PROPOSED revision, verifying each payload while streaming it.

This does not promote a proposal to an RC and never overwrites an archive.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import zipfile
from pathlib import Path

from review_staging_archive import CONTROLS, _relative


def export(root: Path, destination: Path) -> dict:
    root, destination = root.resolve(), destination.resolve()
    if root == destination or root in destination.parents:
        raise ValueError("archive must be outside the proposed package")
    if destination.exists() or destination.with_suffix(destination.suffix + ".sha256").exists():
        raise FileExistsError("refusing to overwrite archive or checksum receipt")
    lock = json.loads((root / "PACKAGE_LOCK.proposed.json").read_text(encoding="utf-8"))
    if lock.get("status") != "PROPOSED" or (root / "PACKAGE_LOCK.json").exists():
        raise ValueError("only an explicitly PROPOSED package can be exported here")
    manifest = json.loads((root / "ARTIFACT_MANIFEST.proposed.json").read_text(encoding="utf-8"))
    if manifest.get("schema") != "pact.replication-artifact-manifest/v1":
        raise ValueError("incompatible artifact manifest schema")
    expected = {}
    for entry in manifest["files"]:
        relative = _relative(entry["path"])
        if relative in expected or relative in CONTROLS:
            raise ValueError("duplicate or control path in artifact manifest")
        expected[relative] = (entry["sha256"], entry["size_bytes"])
    for relative in CONTROLS:
        data = (root / relative).read_bytes()
        expected[relative] = (hashlib.sha256(data).hexdigest(), len(data))
    sums = {}
    for line in (root / "SHA256SUMS.proposed.txt").read_text(encoding="utf-8").splitlines():
        match = re.fullmatch(r"([0-9a-f]{64})  (.+)", line)
        if not match:
            raise ValueError("invalid checksum control line")
        sha, relative = match.groups()
        relative = _relative(relative)
        if relative in sums:
            raise ValueError("duplicate checksum path")
        sums[relative] = sha
    checked_controls = set(expected) - {"SHA256SUMS.proposed.txt"}
    if set(sums) != checked_controls or any(sums[name] != expected[name][0] for name in checked_controls):
        raise ValueError("checksum control disagrees with manifest")
    actual = {p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file()}
    if actual != set(expected):
        raise ValueError("unmanifested or missing proposed payloads")
    destination.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(destination, "x", compression=zipfile.ZIP_DEFLATED, compresslevel=1, allowZip64=True) as archive:
        for index, relative in enumerate(sorted(expected, key=str.encode)):
            source = root / relative
            if source.is_symlink() or any(p.is_symlink() for p in source.parents if root in p.parents):
                raise ValueError(f"symlink rejected: {relative}")
            info = zipfile.ZipInfo(root.name + "/" + relative, date_time=(1980, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info._compresslevel = 1
            info.create_system = 3
            info.external_attr = 0o100644 << 16
            digest, size = hashlib.sha256(), 0
            with source.open("rb") as reader, archive.open(info, "w", force_zip64=True) as writer:
                for block in iter(lambda: reader.read(1024 * 1024), b""):
                    digest.update(block)
                    size += len(block)
                    writer.write(block)
            if (digest.hexdigest(), size) != expected[relative]:
                raise ValueError(f"payload changed during export: {relative}; archive is incomplete, do not distribute")
            if index % 20 == 0:
                print(f"exported {index + 1}/{len(expected)}", flush=True)
    digest = hashlib.sha256()
    with destination.open("rb") as reader:
        for block in iter(lambda: reader.read(1024 * 1024), b""):
            digest.update(block)
    sha = digest.hexdigest()
    destination.with_suffix(destination.suffix + ".sha256").write_text(
        f"{sha}  {destination.name}\n", encoding="utf-8")
    return {"status": "PROPOSED_NOT_RC1", "archive": str(destination), "sha256": sha,
            "size_bytes": destination.stat().st_size, "verified_payloads": len(expected)}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--package-root", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    print(json.dumps(export(args.package_root, args.output), indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
