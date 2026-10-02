#!/usr/bin/env python3
"""Receive one operator closure archive immutably and inspect its raw evidence."""

from __future__ import annotations

import argparse
import gzip
import hashlib
import io
import json
import re
import shutil
import subprocess
import tarfile
import tempfile
import zipfile
from contextlib import contextmanager
from pathlib import Path
from typing import Any, BinaryIO, Iterator, Mapping


RAW_RE = re.compile(
    r"(?:^|/)(ep-[0-9a-f]+)/(?:[^/]+/)*([^/]+)/gamma-[^/]+/"
    r"slot-[^/]+/rep-[^/]+/events\.jsonl(?:\.gz)?$"
)
EPISODE_RE = re.compile(r"(ep-[0-9a-f]+)\.json")


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _load_object(path: Path) -> dict[str, Any]:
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


class ArchiveSource:
    names: list[str]

    def open(self, name: str) -> BinaryIO:
        raise NotImplementedError

    def close(self) -> None:
        pass


class ZipSource(ArchiveSource):
    def __init__(self, path: Path) -> None:
        self.archive = zipfile.ZipFile(path)
        self.names = [item.filename for item in self.archive.infolist() if not item.is_dir()]

    def open(self, name: str) -> BinaryIO:
        return self.archive.open(name)

    def close(self) -> None:
        self.archive.close()


class TarSource(ArchiveSource):
    def __init__(self, path: Path) -> None:
        self.archive = tarfile.open(path, mode="r:*")
        self.names = [item.name for item in self.archive.getmembers() if item.isfile()]

    def open(self, name: str) -> BinaryIO:
        stream = self.archive.extractfile(self.archive.getmember(name))
        if stream is None:
            raise ValueError(f"cannot read archive entry: {name}")
        return stream

    def close(self) -> None:
        self.archive.close()


class BsdtarSource(ArchiveSource):
    """Read 7z through bsdtar without expanding it in the workspace."""

    def __init__(self, path: Path) -> None:
        self.path = path
        result = subprocess.run(
            ["tar", "-tf", str(path)], check=True, capture_output=True, text=True
        )
        self.names = [line for line in result.stdout.splitlines() if not line.endswith("/")]

    def open(self, name: str) -> BinaryIO:
        result = subprocess.run(
            ["tar", "-xOf", str(self.path), name], check=True, capture_output=True
        )
        return io.BytesIO(result.stdout)


@contextmanager
def _archive_source(path: Path) -> Iterator[tuple[ArchiveSource, str | None]]:
    nested_name: str | None = None
    temporary: tempfile.TemporaryDirectory[str] | None = None
    if zipfile.is_zipfile(path):
        outer = ZipSource(path)
        direct_raw = [name for name in outer.names if name.endswith(("events.jsonl", "events.jsonl.gz"))]
        nested = [name for name in outer.names if name.endswith((".tar.gz", ".tgz"))]
        if direct_raw or not nested:
            source: ArchiveSource = outer
        elif len(nested) == 1:
            nested_name = nested[0]
            temporary = tempfile.TemporaryDirectory(prefix="pact-closure-")
            nested_path = Path(temporary.name) / Path(nested_name).name
            with outer.open(nested_name) as input_stream, nested_path.open("wb") as output_stream:
                shutil.copyfileobj(input_stream, output_stream, length=1024 * 1024)
            outer.close()
            source = TarSource(nested_path)
        else:
            outer.close()
            raise ValueError("archive has raw only in multiple nested tarballs")
    elif tarfile.is_tarfile(path):
        source = TarSource(path)
    elif path.suffix.lower() == ".7z":
        source = BsdtarSource(path)
    else:
        raise ValueError(f"unsupported closure archive: {path.name}")
    try:
        yield source, nested_name
    finally:
        source.close()
        if temporary is not None:
            temporary.cleanup()


def _json_entry(source: ArchiveSource, name: str) -> dict[str, Any]:
    with source.open(name) as stream:
        value = json.loads(stream.read().decode("utf-8"))
    if not isinstance(value, dict):
        raise ValueError(f"expected JSON object in {name}")
    return value


def _line_count(source: ArchiveSource, name: str) -> int:
    with source.open(name) as stream:
        return sum(1 for line in stream if line.strip())


def _first_event(source: ArchiveSource, name: str) -> dict[str, Any]:
    with source.open(name) as raw:
        stream: BinaryIO = gzip.GzipFile(fileobj=raw) if name.endswith(".gz") else raw
        line = stream.readline()
    if not line:
        raise ValueError(f"empty raw trace: {name}")
    value = json.loads(line.decode("utf-8"))
    if not isinstance(value, dict):
        raise ValueError(f"first raw event is not an object: {name}")
    return value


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


def _expected_identity(family: Mapping[str, Any], shard: str) -> dict[str, Any]:
    contract = family["shard_contracts"][shard]
    return {
        "cell_plan_checksum": contract["cell_plan_checksum"],
        "cell_plan_family": family["cell_plan_family"],
        "execution_image": family["image"]["release_execution_image"],
        "execution_revision": family["execution_revision"],
        "inference_class": family["inference_class"],
        "manifest_list_checksum": contract["manifest_list_checksum"],
        "parameters_checksum": family["parameters_checksum"],
        "protocol_checksum": family["protocol_checksum"],
        "release_checksum": contract["release_checksum"],
        "release_id": contract["release_id"],
        "repo_tree_checksum": family["repo_tree_sha256"],
    }


def _metadata_identity(metadata: Mapping[str, Any]) -> dict[str, Any]:
    release = metadata.get("release", {})
    run = metadata.get("run_identity", {})
    return {
        "cell_plan_family": release.get("cell_plan_family"),
        "execution_image": run.get("execution_image"),
        "execution_revision": run.get("source_revision"),
        "inference_class": release.get("inference_class"),
        "protocol_checksum": metadata.get("protocol_checksum"),
        "release_checksum": release.get("release_checksum"),
        "release_id": release.get("release_id"),
        "repo_tree_checksum": run.get("repo_tree_sha256"),
    }


def _mismatches(actual: Mapping[str, Any], expected: Mapping[str, Any]) -> list[str]:
    return [
        f"{key}: {actual.get(key)!r} != {value!r}"
        for key, value in expected.items()
        if actual.get(key) != value
    ]


def inspect_archive(
    archive: Path,
    *,
    family: Mapping[str, Any],
    shard: str,
    release_package: Path,
    scan_events: bool,
) -> dict[str, Any]:
    expected_cells = int(family["cells_per_shard"])
    expected_methods = [str(item) for item in family["methods"]]
    expected_per_method = expected_cells // len(expected_methods)
    expected_identity = _expected_identity(family, shard)
    runlist = _runlist_episodes(release_package, str(family["release_directory"]), shard)
    with _archive_source(archive) as (source, nested_name):
        raw = sorted(name for name in source.names if name.endswith(("events.jsonl", "events.jsonl.gz")))
        journals = sorted(name for name in source.names if name.endswith(".journal.jsonl"))
        metadata_entries = sorted(name for name in source.names if name.endswith("extension-metadata.json"))
        csv_entries = sorted(name for name in source.names if name.endswith(".csv"))
        methods = {method: 0 for method in expected_methods}
        episodes: set[str] = set()
        path_errors: list[str] = []
        parsed: list[tuple[str, str, str]] = []
        for name in raw:
            match = RAW_RE.search(name.replace("\\", "/"))
            if match is None:
                path_errors.append(name)
                continue
            episode, method = match.groups()
            episodes.add(episode)
            if method not in methods:
                path_errors.append(name)
                continue
            methods[method] += 1
            parsed.append((name, episode, method))

        count_errors: list[str] = []
        if len(raw) != expected_cells:
            count_errors.append(f"raw traces {len(raw)} != {expected_cells}")
        for method in expected_methods:
            if methods[method] != expected_per_method:
                count_errors.append(f"{method} traces {methods[method]} != {expected_per_method}")
        missing_episodes = sorted(runlist - episodes)
        extra_episodes = sorted(episodes - runlist)
        if len(episodes) != int(family["manifests_per_shard"]):
            count_errors.append(f"raw episodes {len(episodes)} != {family['manifests_per_shard']}")
        if missing_episodes or extra_episodes:
            count_errors.append("raw episode set differs from canonical runlist")

        metadata: dict[str, Any] | None = None
        metadata_errors: list[str] = []
        if len(metadata_entries) == 1:
            metadata = _json_entry(source, metadata_entries[0])
            available_identity = _metadata_identity(metadata)
            metadata_errors.extend(
                _mismatches(
                    available_identity,
                    {
                        key: expected_identity[key]
                        for key, value in available_identity.items()
                        if value is not None
                    },
                )
            )
            if metadata.get("status") != "completed":
                metadata_errors.append(f"metadata status is {metadata.get('status')!r}")
            if metadata.get("completed_cells") != expected_cells:
                metadata_errors.append("metadata completed_cells mismatch")
            if metadata.get("expected_cells") != expected_cells:
                metadata_errors.append("metadata expected_cells mismatch")
        elif len(metadata_entries) > 1:
            metadata_errors.append("multiple extension metadata files")

        journal_lines = _line_count(source, journals[0]) if len(journals) == 1 else None
        if journal_lines is not None and journal_lines != expected_cells:
            metadata_errors.append(f"journal lines {journal_lines} != {expected_cells}")

        event_errors: list[str] = []
        if scan_events:
            for name, episode, method in parsed:
                try:
                    event = _first_event(source, name)
                    differences = _mismatches(event, expected_identity)
                    if event.get("episode_id") != episode:
                        differences.append("episode_id differs from trace path")
                    if event.get("method") != method:
                        differences.append("method differs from trace path")
                    if event.get("event_type") != "episode_started":
                        differences.append("first event is not episode_started")
                    if differences:
                        event_errors.append(f"{name}: {'; '.join(differences)}")
                except (OSError, UnicodeDecodeError, json.JSONDecodeError, ValueError) as error:
                    event_errors.append(f"{name}: {error}")

        raw_complete = not count_errors and not path_errors
        identity_complete = not event_errors and (
            scan_events or (metadata is not None and not metadata_errors)
        )
        raw_status = (
            "RAW_COMPLETE"
            if raw_complete
            else "RAW_PARTIAL"
            if raw
            else "JOURNAL_CSV_ONLY"
            if journals or csv_entries
            else "MISSING"
        )
        closure_status = (
            "COMPLETE"
            if len(journals) == 1 and len(metadata_entries) == 1 and not metadata_errors
            else "RAW_ONLY"
            if raw
            else "RESULTS_ONLY"
            if journals or csv_entries
            else "EMPTY"
        )
        return {
            "archive": {
                "filename": archive.name,
                "nested_archive": nested_name,
                "sha256": _sha256(archive),
                "size_bytes": archive.stat().st_size,
            },
            "family_id": family["family_id"],
            "shard": shard,
            "raw_status": raw_status,
            "verification": "verified" if raw_complete and identity_complete else "reported",
            "transport_checksum_verified": False,
            "closure_status": closure_status,
            "counts": {
                "archive_files": len(source.names),
                "raw_traces": len(raw),
                "raw_episodes": len(episodes),
                "methods": methods,
                "journals": len(journals),
                "journal_lines": journal_lines,
                "metadata_files": len(metadata_entries),
                "csv_files": len(csv_entries),
            },
            "identity": {
                "event_headers_scanned": len(parsed) if scan_events else 0,
                "event_identity_error_count": len(event_errors),
                "metadata_identity_checked": metadata is not None,
                "metadata_identity_error_count": len(metadata_errors),
                "canonical_runlist_match": not missing_episodes and not extra_episodes,
            },
            "errors": {
                "count": count_errors,
                "path": path_errors[:20],
                "metadata": metadata_errors[:20],
                "event_identity": event_errors[:20],
            },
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
    parser.add_argument("--scan-event-identities", action="store_true")
    args = parser.parse_args()

    archive = args.archive.resolve()
    output_root = args.output_root.resolve()
    if output_root.exists():
        raise ValueError(f"intake output already exists: {output_root}")
    actual_sha = _sha256(archive)
    if args.expected_sha256 and actual_sha != args.expected_sha256.lower():
        raise ValueError(f"closure SHA-256 mismatch: {actual_sha} != {args.expected_sha256}")

    original = output_root / "original"
    inspection = output_root / "inspection"
    original.mkdir(parents=True)
    inspection.mkdir(parents=True)
    received = original / archive.name
    shutil.copyfile(archive, received)

    family = _family(_load_object(args.package_lock), args.family_id)
    report = inspect_archive(
        received,
        family=family,
        shard=args.shard,
        release_package=args.release_package.resolve(),
        scan_events=args.scan_event_identities,
    )
    report["schema"] = "pact.replication-closure-inspection/v1"
    report["archive"]["operator_transmitted_sha256"] = args.expected_sha256
    report["transport_checksum_verified"] = bool(args.expected_sha256)
    _write_json(inspection / "INSPECTION.json", report)
    receipt = {
        "schema": "pact.replication-intake-receipt/v1",
        "family_id": args.family_id,
        "shard": args.shard,
        "archive_path": f"original/{archive.name}",
        "receipt_sha256": actual_sha,
        "receipt_size_bytes": archive.stat().st_size,
        "raw_status": report["raw_status"],
        "verification": report["verification"],
        "closure_status": report["closure_status"],
        "transport_checksum_verified": report["transport_checksum_verified"],
        "inspection_path": "inspection/INSPECTION.json",
    }
    _write_json(output_root / "RECEIPT.json", receipt)
    (output_root / "RECEIPT.SHA256.txt").write_text(
        f"{actual_sha}  original/{archive.name}\n", encoding="utf-8", newline="\n"
    )
    print(
        f"{args.family_id}/shard-{args.shard}: {report['raw_status']} "
        f"verification={report['verification']} closure={report['closure_status']}"
    )
    return 0 if report["verification"] == "verified" else 3


if __name__ == "__main__":
    raise SystemExit(main())
