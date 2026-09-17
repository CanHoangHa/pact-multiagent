"""Verify a versioned pilot bundle without extracting or executing outcomes."""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import posixpath
import sys
import zipfile
from pathlib import Path, PurePosixPath

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT / "artifact") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "artifact"))

from pact_artifact.coordination import load_parameters
from pact_artifact.coordination.workload import EpisodeManifest


class BundleVerificationError(ValueError):
    """The pilot archive does not satisfy its own integrity contract."""


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise BundleVerificationError(message)


def verify_bundle(
    bundle_path: Path,
    *,
    parameters_path: Path,
    expected_sha256: str | None = None,
) -> dict[str, object]:
    bundle_sha256 = hashlib.sha256(bundle_path.read_bytes()).hexdigest()
    if expected_sha256 is not None:
        _require(
            bundle_sha256 == expected_sha256.lower(),
            f"bundle SHA-256 mismatch: {bundle_sha256} != {expected_sha256.lower()}",
        )

    parameters = load_parameters(parameters_path)
    with zipfile.ZipFile(bundle_path) as archive:
        names = archive.namelist()
        _require(len(names) == len(set(names)), "ZIP contains duplicate entry names")
        roots = {PurePosixPath(name).parts[0] for name in names}
        _require(len(roots) == 1, f"ZIP must contain exactly one top-level root: {roots}")
        root = next(iter(roots)) + "/"

        def read(relative: str) -> bytes:
            name = root + relative
            try:
                return archive.read(name)
            except KeyError as exc:
                raise BundleVerificationError(f"ZIP is missing {name}") from exc

        lock = json.loads(read("pilot_lock.json"))
        outputs = lock.get("outputs")
        _require(isinstance(outputs, dict), "pilot lock has no outputs mapping")
        mismatches = []
        for relative, expected in outputs.items():
            actual = hashlib.sha256(read(relative)).hexdigest()
            if actual != expected:
                mismatches.append(relative)
        _require(not mismatches, f"pilot lock mismatch: {mismatches[:5]}")

        text_paths = [
            relative
            for relative in outputs
            if PurePosixPath(relative).suffix in {".json", ".jsonl", ".txt"}
        ]
        crlf = [relative for relative in text_paths if b"\r\n" in read(relative)]
        _require(not crlf, f"locked text entries are not LF-normalized: {crlf}")

        index_rows = [
            json.loads(line)
            for line in read("manifest_index.jsonl").decode("utf-8").splitlines()
            if line.strip()
        ]
        index_paths = {row["manifest_path"] for row in index_rows}
        _require(
            len(index_paths) == len(index_rows), "manifest index contains duplicate paths"
        )
        episode_ids: set[str] = set()
        repositories: set[str] = set()
        for row in index_rows:
            payload = json.loads(gzip.decompress(read(row["manifest_path"])))
            manifest = EpisodeManifest.from_json(payload)
            manifest.validate()
            manifest.require_parameters_binding(parameters.file_checksum)
            _require(
                manifest.checksum() == row["manifest_checksum"],
                f"manifest checksum mismatch for {row['manifest_path']}",
            )
            _require(
                manifest.episode_id == row["episode_id"],
                f"episode identity mismatch for {row['manifest_path']}",
            )
            _require(
                manifest.episode_id not in episode_ids,
                f"duplicate episode id {manifest.episode_id}",
            )
            episode_ids.add(manifest.episode_id)
            repositories.add(manifest.repository)

        shard_entries: list[str] = []
        shard_sizes: list[int] = []
        shard_names = sorted(
            name[len(root) :]
            for name in names
            if name.startswith(root + "shards/shard-") and name.endswith(".txt")
        )
        for shard_name in shard_names:
            entries = [
                line.strip()
                for line in read(shard_name).decode("utf-8").splitlines()
                if line.strip() and not line.lstrip().startswith("#")
            ]
            normalized = [
                posixpath.normpath(
                    posixpath.join(PurePosixPath(shard_name).parent.as_posix(), entry)
                )
                for entry in entries
            ]
            _require(
                len(normalized) == len(set(normalized)),
                f"{shard_name} contains duplicate manifests",
            )
            shard_entries.extend(normalized)
            shard_sizes.append(len(normalized))
        _require(shard_names, "bundle contains no shard lists")
        _require(
            len(shard_entries) == len(set(shard_entries)),
            "manifest shards are not disjoint",
        )
        _require(
            set(shard_entries) == index_paths,
            "manifest shards do not exactly cover the manifest index",
        )

    return {
        "schema": "pact.pilot-bundle-verification/v1",
        "status": "PASS",
        "bundle": str(bundle_path).replace("\\", "/"),
        "bundle_sha256": bundle_sha256,
        "locked_outputs": len(outputs),
        "manifests_loaded_and_bound": len(index_rows),
        "repositories": len(repositories),
        "shards": shard_sizes,
        "shards_disjoint_and_complete": True,
        "locked_text_lf_normalized": True,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundle", type=Path, required=True)
    parser.add_argument(
        "--parameters", type=Path, default=Path("artifact/configs/parameters.yaml")
    )
    parser.add_argument("--expected-sha256")
    args = parser.parse_args()
    try:
        report = verify_bundle(
            args.bundle,
            parameters_path=args.parameters,
            expected_sha256=args.expected_sha256,
        )
    except (
        OSError,
        ValueError,
        TypeError,
        KeyError,
        gzip.BadGzipFile,
        zipfile.BadZipFile,
    ) as exc:
        print(f"PILOT BUNDLE: FAIL: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
