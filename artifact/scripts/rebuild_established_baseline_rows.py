"""Rebuild established-baseline episode rows from retained canonical traces.

The closure archives are heterogeneous (ZIP, nested TAR.GZ, and 7z). Direct
ZIP/TAR payloads are streamed; compressed TAR and 7z payloads are expanded one
shard at a time into caller-selectable scratch space. Released archives are
never modified.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import zipfile
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from pathlib import Path, PurePosixPath
from typing import Any, BinaryIO

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "artifact"))

from pact_artifact.coordination import (  # noqa: E402
    EPISODE_COLUMNS,
    evaluate_trace,
    extension_episode,
    load_parameters,
)
from pact_artifact.coordination.protocol import load_runtime_protocol  # noqa: E402
from pact_artifact.coordination.release_contract import (
    contract_json_bytes,  # noqa: E402
)
from pact_artifact.coordination.workload.manifest import EpisodeManifest  # noqa: E402
from pact_artifact.established_baseline_analysis import (  # noqa: E402
    analyze_established_baseline_rows,
)

FAMILY_ID = "established-baseline-r1"
EXPECTED_METHODS = ("pact", "alns", "dgls")
TRACE_RE = re.compile(
    r"(?:^|/)(ep-[0-9a-f]+)/([^/]+)/gamma-([^/]+)/slot-([^/]+)/"
    r"rep-([^/]+)/events\.jsonl$"
)
EPISODE_RE = re.compile(r"(ep-[0-9a-f]+)\.json")


def _sha256_file(path: Path) -> str:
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


def _family(lock: Mapping[str, Any]) -> Mapping[str, Any]:
    raw = lock.get("families")
    if isinstance(raw, Mapping):
        value = raw.get(FAMILY_ID)
        if isinstance(value, Mapping):
            return value
    if isinstance(raw, list):
        matches = [item for item in raw if item.get("family_id") == FAMILY_ID]
        if len(matches) == 1 and isinstance(matches[0], Mapping):
            return matches[0]
    raise ValueError(f"package lock does not contain exactly one {FAMILY_ID}")


def _parse_closure(value: str) -> tuple[str, Path]:
    shard, separator, raw_path = value.partition("=")
    if separator != "=" or shard not in {"01", "02", "03", "04"}:
        raise argparse.ArgumentTypeError("closure must have the form 01=/path/archive")
    path = Path(raw_path).resolve()
    if not path.is_file():
        raise argparse.ArgumentTypeError(f"closure archive does not exist: {path}")
    return shard, path


def _runlist_episodes(release_package: Path, release_directory: str, shard: str) -> set[str]:
    suffix = f"{release_directory}/runlists/shard-{shard}.txt"
    with zipfile.ZipFile(release_package) as archive:
        matches = [
            item
            for item in archive.infolist()
            if item.filename.replace("\\", "/").endswith(suffix)
        ]
        if len(matches) != 1:
            raise ValueError(f"canonical runlist not found exactly once: {suffix}")
        text = archive.read(matches[0]).decode("utf-8")
    return {match.group(1) for match in EPISODE_RE.finditer(text)}


class FrozenManifests:
    def __init__(self, archive_path: Path) -> None:
        self.archive = zipfile.ZipFile(archive_path)
        self.entries: dict[str, zipfile.ZipInfo] = {}
        for item in self.archive.infolist():
            match = re.search(r"/manifests/(ep-[0-9a-f]+)\.json$", item.filename)
            if match:
                episode_id = match.group(1)
                if episode_id in self.entries:
                    raise ValueError(f"duplicate frozen manifest: {episode_id}")
                self.entries[episode_id] = item
        if not self.entries:
            raise ValueError("frozen-input archive contains no episode manifests")

    def load(self, episode_id: str) -> EpisodeManifest:
        item = self.entries.get(episode_id)
        if item is None:
            raise ValueError(f"frozen manifest is missing: {episode_id}")
        value = json.loads(self.archive.read(item).decode("utf-8"))
        if not isinstance(value, dict):
            raise ValueError(f"frozen manifest is not an object: {episode_id}")
        return EpisodeManifest.from_json(value)

    def close(self) -> None:
        self.archive.close()


class TraceSource:
    def names(self) -> list[str]:
        raise NotImplementedError

    @contextmanager
    def open(self, name: str) -> Iterator[BinaryIO]:
        raise NotImplementedError

    def close(self) -> None:
        pass


class ZipTraceSource(TraceSource):
    def __init__(self, path: Path) -> None:
        self.archive = zipfile.ZipFile(path)
        self.items = {
            item.filename: item
            for item in self.archive.infolist()
            if not item.is_dir() and item.filename.endswith("events.jsonl")
        }

    def names(self) -> list[str]:
        return sorted(self.items)

    @contextmanager
    def open(self, name: str) -> Iterator[BinaryIO]:
        with self.archive.open(self.items[name]) as stream:
            yield stream

    def close(self) -> None:
        self.archive.close()


class TarTraceSource(TraceSource):
    def __init__(self, path: Path) -> None:
        self.archive = tarfile.open(path, mode="r:*")
        self.items = {
            item.name: item
            for item in self.archive.getmembers()
            if item.isfile() and item.name.endswith("events.jsonl")
        }

    def names(self) -> list[str]:
        return sorted(self.items)

    @contextmanager
    def open(self, name: str) -> Iterator[BinaryIO]:
        stream = self.archive.extractfile(self.items[name])
        if stream is None:
            raise ValueError(f"cannot read trace from TAR: {name}")
        with stream:
            yield stream

    def close(self) -> None:
        self.archive.close()


class DirectoryTraceSource(TraceSource):
    def __init__(self, root: Path) -> None:
        self.root = root
        self.items = {
            path.relative_to(root).as_posix(): path
            for path in root.rglob("events.jsonl")
            if path.is_file()
        }

    def names(self) -> list[str]:
        return sorted(self.items)

    @contextmanager
    def open(self, name: str) -> Iterator[BinaryIO]:
        with self.items[name].open("rb") as stream:
            yield stream


def _extract_7z(archive_path: Path, destination: Path) -> None:
    candidates: list[list[str]] = []
    for executable in ("bsdtar", "tar"):
        if shutil.which(executable):
            candidates.append(
                [executable, "-xf", str(archive_path), "-C", str(destination)]
            )
    for executable in ("7zz", "7z"):
        if shutil.which(executable):
            candidates.append(
                [executable, "x", "-y", f"-o{destination}", str(archive_path)]
            )
    failures: list[str] = []
    for command in candidates:
        completed = subprocess.run(
            command,
            check=False,
            capture_output=True,
            text=True,
        )
        if completed.returncode == 0:
            return
        failures.append(f"{command[0]}: {completed.stderr.strip()}")
    detail = "; ".join(failures) if failures else "no bsdtar/7zz/7z/tar executable"
    raise ValueError(f"cannot extract 7z closure: {detail}")


def _extract_trace_tar(archive_path: Path, destination: Path) -> None:
    extracted = 0
    with tarfile.open(archive_path, mode="r|*") as archive:
        for member in archive:
            if not member.isfile() or not member.name.endswith("events.jsonl"):
                continue
            relative = PurePosixPath(member.name)
            if relative.is_absolute() or ".." in relative.parts:
                raise ValueError(f"unsafe trace path in TAR: {member.name}")
            stream = archive.extractfile(member)
            if stream is None:
                raise ValueError(f"cannot read trace from TAR: {member.name}")
            target = destination.joinpath(*relative.parts)
            target.parent.mkdir(parents=True, exist_ok=True)
            with stream, target.open("xb") as output:
                shutil.copyfileobj(stream, output, length=1024 * 1024)
            extracted += 1
    if extracted == 0:
        raise ValueError("nested TAR contains no events.jsonl traces")


@contextmanager
def _trace_source(
    archive_path: Path, scratch_root: Path | None
) -> Iterator[TraceSource]:
    temporary = tempfile.TemporaryDirectory(
        prefix="pact-established-replay-",
        dir=str(scratch_root) if scratch_root is not None else None,
    )
    temporary_root = Path(temporary.name)
    source: TraceSource | None = None
    try:
        if archive_path.suffix.lower() == ".7z":
            _extract_7z(archive_path, temporary_root)
            source = DirectoryTraceSource(temporary_root)
        elif zipfile.is_zipfile(archive_path):
            direct = ZipTraceSource(archive_path)
            if direct.names():
                source = direct
            else:
                nested_names = [
                    item.filename
                    for item in direct.archive.infolist()
                    if not item.is_dir() and item.filename.endswith((".tar.gz", ".tgz"))
                ]
                if len(nested_names) != 1:
                    direct.close()
                    raise ValueError("closure ZIP has neither direct traces nor one nested TAR.GZ")
                nested_path = temporary_root / Path(nested_names[0]).name
                with direct.archive.open(nested_names[0]) as input_stream, nested_path.open(
                    "wb"
                ) as output_stream:
                    shutil.copyfileobj(input_stream, output_stream, length=1024 * 1024)
                direct.close()
                trace_root = temporary_root / "traces"
                trace_root.mkdir()
                _extract_trace_tar(nested_path, trace_root)
                nested_path.unlink()
                source = DirectoryTraceSource(trace_root)
        elif tarfile.is_tarfile(archive_path):
            if archive_path.name.lower().endswith((".tar.gz", ".tgz")):
                trace_root = temporary_root / "traces"
                trace_root.mkdir()
                _extract_trace_tar(archive_path, trace_root)
                source = DirectoryTraceSource(trace_root)
            else:
                source = TarTraceSource(archive_path)
        else:
            raise ValueError(f"unsupported closure archive: {archive_path}")
        yield source
    finally:
        if source is not None:
            source.close()
        temporary.cleanup()


def _expected_identity(family: Mapping[str, Any], shard: str) -> dict[str, Any]:
    contracts = family.get("shard_contracts")
    if not isinstance(contracts, Mapping) or not isinstance(contracts.get(shard), Mapping):
        raise ValueError(f"package lock lacks shard contract {shard}")
    contract = contracts[shard]
    image = family.get("image")
    if not isinstance(image, Mapping):
        raise ValueError("package lock lacks established image identity")
    return {
        "cell_plan_checksum": contract.get("cell_plan_checksum"),
        "cell_plan_family": family.get("cell_plan_family"),
        "execution_image": image.get("release_execution_image"),
        "execution_revision": family.get("execution_revision"),
        "inference_class": family.get("inference_class"),
        "manifest_list_checksum": contract.get("manifest_list_checksum"),
        "parameters_checksum": family.get("parameters_checksum"),
        "protocol_checksum": family.get("protocol_checksum"),
        "release_checksum": contract.get("release_checksum"),
        "release_id": contract.get("release_id"),
        "repo_tree_checksum": family.get("repo_tree_sha256"),
    }


def _first_event(path: Path) -> dict[str, Any]:
    with path.open("r", encoding="utf-8") as stream:
        line = stream.readline()
    value = json.loads(line)
    if not isinstance(value, dict):
        raise ValueError("first event is not an object")
    return value


def _validate_trace_identity(
    event: Mapping[str, Any],
    *,
    expected: Mapping[str, Any],
    episode_id: str,
    method: str,
    gamma: float,
    seed_slot: int,
    repetition: int,
) -> None:
    differences = [
        f"{key}: {event.get(key)!r} != {value!r}"
        for key, value in expected.items()
        if event.get(key) != value
    ]
    controls = {
        "episode_id": episode_id,
        "method": method,
        "seed_slot": seed_slot,
        "repetition_index": repetition,
    }
    differences.extend(
        f"{key}: {event.get(key)!r} != {value!r}"
        for key, value in controls.items()
        if event.get(key) != value
    )
    metadata = event.get("metadata")
    observed_gamma = metadata.get("gamma") if isinstance(metadata, Mapping) else None
    if observed_gamma is None or float(observed_gamma) != gamma:
        differences.append(f"gamma: {observed_gamma!r} != {gamma!r}")
    if event.get("event_type") != "episode_started":
        differences.append("first event is not episode_started")
    if differences:
        raise ValueError("trace identity mismatch: " + "; ".join(differences))


def _write_report(path: Path, payload: Mapping[str, Any]) -> None:
    path.write_bytes(contract_json_bytes(dict(payload)))


def rebuild_rows(
    closures: Mapping[str, Path],
    *,
    package_lock: Path,
    release_package: Path,
    frozen_inputs_archive: Path,
    parameters_path: Path,
    protocol_path: Path,
    output_root: Path,
    scratch_root: Path | None,
    analysis_output: Path | None,
) -> dict[str, Any]:
    if not closures or set(closures) - {"01", "02", "03", "04"}:
        raise ValueError("closures must use shard IDs 01 through 04")
    if output_root.exists():
        raise FileExistsError(f"output root already exists: {output_root}")
    output_root.mkdir(parents=True)
    if scratch_root is not None:
        scratch_root.mkdir(parents=True, exist_ok=True)

    lock = _load_object(package_lock)
    family = _family(lock)
    protocol = load_runtime_protocol(protocol_path)
    primary_gamma = float(protocol.primary_gamma)
    parameters = load_parameters(parameters_path, gamma=primary_gamma)
    if parameters.checksum != family.get("parameters_checksum"):
        raise ValueError("parameters checksum differs from established package lock")
    manifests = FrozenManifests(frozen_inputs_archive)
    all_rows: list[dict[str, Any]] = []
    shard_reports: list[dict[str, Any]] = []
    seen_keys: set[tuple[str, str, float, int, int]] = set()
    try:
        for shard, closure in sorted(closures.items()):
            expected = _expected_identity(family, shard)
            authorized = _runlist_episodes(
                release_package, str(family["release_directory"]), shard
            )
            output = output_root / f"established-baseline-r1-shard-{shard}.csv"
            method_counts = {method: 0 for method in EXPECTED_METHODS}
            episodes: set[str] = set()
            row_count = 0
            with output.open("x", encoding="utf-8", newline="") as csv_stream:
                writer = csv.DictWriter(csv_stream, fieldnames=list(EPISODE_COLUMNS))
                writer.writeheader()
                with _trace_source(closure, scratch_root) as source:
                    names = source.names()
                    with tempfile.NamedTemporaryFile(
                        prefix="pact-trace-", suffix=".jsonl", delete=False,
                        dir=str(scratch_root) if scratch_root is not None else None,
                    ) as temporary_stream:
                        temporary_path = Path(temporary_stream.name)
                    try:
                        for name in names:
                            match = TRACE_RE.search(name.replace("\\", "/"))
                            if match is None:
                                raise ValueError(f"noncanonical trace path: {name}")
                            episode_id, method, raw_gamma, raw_slot, raw_repetition = match.groups()
                            gamma = float(raw_gamma)
                            seed_slot = int(raw_slot)
                            repetition = int(raw_repetition)
                            if method not in method_counts:
                                raise ValueError(f"unauthorized established method: {method}")
                            if episode_id not in authorized:
                                raise ValueError(f"trace episode is outside shard runlist: {episode_id}")
                            key = (episode_id, method, gamma, seed_slot, repetition)
                            if key in seen_keys:
                                raise ValueError(f"duplicate established cell: {key}")
                            seen_keys.add(key)
                            with source.open(name) as input_stream, temporary_path.open(
                                "wb"
                            ) as trace_stream:
                                shutil.copyfileobj(input_stream, trace_stream, length=1024 * 1024)
                            first = _first_event(temporary_path)
                            _validate_trace_identity(
                                first,
                                expected=expected,
                                episode_id=episode_id,
                                method=method,
                                gamma=gamma,
                                seed_slot=seed_slot,
                                repetition=repetition,
                            )
                            manifest = manifests.load(episode_id)
                            episode = extension_episode(
                                manifest,
                                parameters,
                                protocol,
                                method_id=method,
                                seed_slot=seed_slot,
                                repetition_index=repetition,
                            )
                            row = evaluate_trace(temporary_path, episode).as_dict()
                            writer.writerow({column: row[column] for column in EPISODE_COLUMNS})
                            all_rows.append(row)
                            episodes.add(episode_id)
                            method_counts[method] += 1
                            row_count += 1
                            if row_count % 250 == 0:
                                print(
                                    json.dumps(
                                        {"shard": shard, "evaluated_rows": row_count},
                                        sort_keys=True,
                                    ),
                                    flush=True,
                                )
                    finally:
                        temporary_path.unlink(missing_ok=True)
            expected_cells = int(family["cells_per_shard"])
            expected_per_method = expected_cells // len(EXPECTED_METHODS)
            if row_count != expected_cells:
                raise ValueError(f"shard {shard} rows {row_count} != {expected_cells}")
            if episodes != authorized:
                raise ValueError(f"shard {shard} episode set differs from its runlist")
            if any(value != expected_per_method for value in method_counts.values()):
                raise ValueError(f"shard {shard} method counts are wrong: {method_counts}")
            shard_reports.append(
                {
                    "shard": shard,
                    "closure": str(closure),
                    "closure_sha256": _sha256_file(closure),
                    "output": str(output),
                    "output_sha256": _sha256_file(output),
                    "rows": row_count,
                    "episodes": len(episodes),
                    "methods": method_counts,
                }
            )
    finally:
        manifests.close()

    complete = set(closures) == {"01", "02", "03", "04"}
    report: dict[str, Any] = {
        "schema": "pact.established-baseline-row-rebuild/v1",
        "status": "PASS" if complete else "PARTIAL_PASS",
        "family_id": FAMILY_ID,
        "release_package_sha256": _sha256_file(release_package),
        "frozen_inputs_sha256": _sha256_file(frozen_inputs_archive),
        "parameters_sha256": _sha256_file(parameters_path),
        "protocol_sha256": _sha256_file(protocol_path),
        "total_rows": len(all_rows),
        "shards": shard_reports,
    }
    if analysis_output is not None:
        if not complete:
            raise ValueError("analysis output requires all four established shards")
        expected_ids = sorted(
            episode_id
            for shard in ("01", "02", "03", "04")
            for episode_id in _runlist_episodes(
                release_package, str(family["release_directory"]), shard
            )
        )
        analysis = analyze_established_baseline_rows(
            [
                {
                    **row,
                    "manifest_id": row["episode_id"],
                }
                for row in all_rows
            ],
            expected_manifest_ids=expected_ids,
            bootstrap_samples=int(protocol.analysis["bootstrap_samples"]),
            bootstrap_seed=int(protocol.analysis["bootstrap_seed"]),
            confidence_level=float(protocol.analysis["confidence_level"]),
            expected_gamma=primary_gamma,
        )
        analysis["provenance"] = {
            "rebuild_report": str(output_root / "rebuild-report.json"),
            "release_package_sha256": report["release_package_sha256"],
            "frozen_inputs_sha256": report["frozen_inputs_sha256"],
            "shards": shard_reports,
        }
        analysis_output.parent.mkdir(parents=True, exist_ok=True)
        analysis_output.write_bytes(contract_json_bytes(analysis))
        report["analysis_output"] = str(analysis_output)
        report["analysis_sha256"] = _sha256_file(analysis_output)
    _write_report(output_root / "rebuild-report.json", report)
    return report


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--closure", action="append", required=True, type=_parse_closure)
    parser.add_argument("--package-lock", required=True, type=Path)
    parser.add_argument("--release-package", required=True, type=Path)
    parser.add_argument("--frozen-inputs-archive", required=True, type=Path)
    parser.add_argument("--parameters", required=True, type=Path)
    parser.add_argument("--protocol", required=True, type=Path)
    parser.add_argument("--output-root", required=True, type=Path)
    parser.add_argument("--scratch-root", type=Path)
    parser.add_argument("--analysis-output", type=Path)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    closures = dict(args.closure)
    if len(closures) != len(args.closure):
        raise SystemExit("duplicate --closure shard")
    try:
        report = rebuild_rows(
            closures,
            package_lock=args.package_lock.resolve(),
            release_package=args.release_package.resolve(),
            frozen_inputs_archive=args.frozen_inputs_archive.resolve(),
            parameters_path=args.parameters.resolve(),
            protocol_path=args.protocol.resolve(),
            output_root=args.output_root.resolve(),
            scratch_root=args.scratch_root.resolve() if args.scratch_root else None,
            analysis_output=args.analysis_output.resolve() if args.analysis_output else None,
        )
    except (OSError, ValueError, json.JSONDecodeError, zipfile.BadZipFile, tarfile.TarError) as exc:
        print(f"FAIL: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
