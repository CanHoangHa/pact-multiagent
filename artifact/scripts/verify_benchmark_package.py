"""Verify or deterministically refresh compact candidate-package checksums."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
DEFAULT_PACKAGE = ROOT / (
    "artifact/interaction_graph_v3/workload_revision_v3/"
    "benchmark_package_highs_v1_20260917"
)


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def verify(package: Path, *, rewrite_metadata: bool = False) -> dict[str, object]:
    manifest_path = package / "package_manifest.json"
    payload = json.loads(manifest_path.read_text(encoding="utf-8"))
    declared = payload.get("files")
    if not isinstance(declared, list):
        raise ValueError("package manifest files must be a list")

    actual: list[dict[str, object]] = []
    missing: list[str] = []
    mismatches: list[str] = []
    for entry in declared:
        relative = str(entry["path"])
        path = package / relative
        if not path.is_file():
            missing.append(relative)
            continue
        measured = {
            "path": relative,
            "sha256": _sha256(path),
            "bytes": path.stat().st_size,
        }
        actual.append(measured)
        if (
            measured["sha256"] != entry.get("sha256")
            or measured["bytes"] != entry.get("bytes")
        ):
            mismatches.append(relative)

    actual.sort(key=lambda item: str(item["path"]))
    expected_lines = "".join(
        f"{entry['sha256']}  {entry['path']}\n" for entry in actual
    )
    checksum_path = package / "checksums.sha256"
    checksum_matches = (
        checksum_path.is_file()
        and checksum_path.read_text(encoding="utf-8").replace("\r\n", "\n")
        == expected_lines
    )

    if rewrite_metadata:
        if missing:
            raise FileNotFoundError(
                "cannot rewrite with missing files: " + ", ".join(missing)
            )
        payload["files"] = actual
        manifest_path.write_text(
            json.dumps(payload, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
            newline="\n",
        )
        checksum_path.write_text(expected_lines, encoding="utf-8", newline="\n")
        mismatches = []
        checksum_matches = True

    return {
        "schema": "pact.benchmark-package-verification/v1",
        "status": (
            "PASS" if not missing and not mismatches and checksum_matches else "FAIL"
        ),
        "package": str(package),
        "declared_files": len(declared),
        "verified_files": len(actual),
        "missing": missing,
        "mismatches": mismatches,
        "checksums_file_matches": checksum_matches,
        "metadata_rewritten": rewrite_metadata,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--package", type=Path, default=DEFAULT_PACKAGE)
    parser.add_argument("--rewrite-metadata", action="store_true")
    args = parser.parse_args(argv)
    report = verify(args.package.resolve(), rewrite_metadata=args.rewrite_metadata)
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0 if report["status"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
