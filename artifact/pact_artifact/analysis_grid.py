"""Frozen runlist and complete-grid validation for production analysis.

The runlist report is the boundary between a planned workload and an analysis
claim.  This module deliberately does not discover manifests from a checkout:
every path and digest must be declared by, and remain bound to, the report.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

from .coordination.parameters import load_parameters
from .coordination.protocol import RuntimeProtocol, method_registry_checksum


_SHA256 = 64
_PILOT_SLOTS = (0, 1, 2, 3, 4, 5)


def _digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _canonical(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def _universe_digest(values: Iterable[Mapping[str, Any]]) -> str:
    payload = [
        _canonical(
            {
                key: value[key]
                for key in ("manifest_checksum", "episode_id", "repository", "evidence_class")
                if key in value
            }
        )
        for value in values
    ]
    return hashlib.sha256("\n".join(sorted(payload)).encode("utf-8")).hexdigest()


def _safe_resolve(raw: str | Path, *, base_dir: Path, label: str) -> Path:
    value = Path(raw)
    if value.is_absolute():
        raise ValueError(f"{label} must be relative to declared artifact_base_dir")
    lexical = base_dir / value
    cursor = base_dir
    for part in value.parts:
        if part in {"", "."}:
            continue
        if part == "..":
            cursor = cursor.parent
        else:
            cursor = cursor / part
        if cursor.is_symlink():
            raise ValueError(f"{label} must not traverse a symlink")
    candidate = lexical.resolve(strict=False)
    root = base_dir.resolve()
    try:
        candidate.relative_to(root)
    except ValueError as error:
        raise ValueError(f"{label} escapes declared artifact_base_dir") from error
    return candidate


def _bound_path(raw: str, *, base_dir: Path, local_dir: Path, label: str) -> Path:
    """Resolve local report paths first, then repository-root paths."""

    local = local_dir / raw
    if not Path(raw).is_absolute() and local.exists():
        return _safe_resolve(str(local.relative_to(base_dir)), base_dir=base_dir, label=label)
    return _safe_resolve(raw, base_dir=base_dir, label=label)


def _require_digest(value: Any, label: str) -> str:
    digest = str(value or "").lower()
    if len(digest) != _SHA256 or any(char not in "0123456789abcdef" for char in digest):
        raise ValueError(f"{label} must be a SHA-256 digest")
    return digest


def _manifest_payload(path: Path) -> Mapping[str, Any]:
    raw = path.read_bytes()
    if path.suffix == ".gz":
        import gzip

        raw = gzip.decompress(raw)
    payload = json.loads(raw.decode("utf-8"))
    if not isinstance(payload, Mapping):
        raise ValueError(f"manifest is not a mapping: {path}")
    return payload


def _manifest_identity(path: Path, declared_checksum: str | None) -> dict[str, str]:
    payload = _manifest_payload(path)
    episode_id = str(payload.get("episode_id", "")).strip()
    repository = str(payload.get("repository", "")).strip()
    notes = payload.get("notes", {})
    if not isinstance(notes, Mapping):
        notes = {}
    evidence = str(payload.get("evidence_class", notes.get("evidence_class", ""))).strip()
    if not episode_id or not repository or not evidence:
        raise ValueError(f"manifest lacks episode_id/repository/evidence_class: {path}")
    # Real EpisodeManifest checksums are the canonical serialized JSON digest.
    from .coordination.workload import EpisodeManifest

    try:
        checksum = EpisodeManifest.from_json(payload, validate=False).checksum()
    except (KeyError, TypeError, ValueError):
        serialized = json.dumps(payload, sort_keys=True, indent=2) + "\n"
        checksum = hashlib.sha256(serialized.encode("utf-8")).hexdigest()
    if declared_checksum is not None and checksum != declared_checksum:
        raise ValueError(f"manifest semantic checksum mismatch: {path}")
    return {
        "manifest_checksum": checksum,
        "episode_id": episode_id,
        "repository": repository,
        "evidence_class": evidence,
        "path": str(path),
    }


def _runlist_entries(path: Path) -> list[tuple[str, str | None]]:
    entries: list[tuple[str, str | None]] = []
    for line_number, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        value = raw.strip()
        if not value or value.startswith("#"):
            continue
        try:
            item = json.loads(value)
        except json.JSONDecodeError:
            item = value
        if isinstance(item, str):
            entries.append((item, None))
            continue
        if not isinstance(item, Mapping):
            raise ValueError(f"runlist record is invalid at {path}:{line_number}")
        raw_path = item.get("path", item.get("manifest_path"))
        if not isinstance(raw_path, str) or not raw_path.strip():
            raise ValueError(f"runlist record lacks path at {path}:{line_number}")
        checksum = item.get("manifest_checksum", item.get("sha256"))
        entries.append((raw_path, str(checksum) if checksum is not None else None))
    if not entries:
        raise ValueError(f"runlist is empty: {path}")
    return entries


@dataclass(frozen=True)
class FrozenRunlist:
    report_path: str
    report_sha256: str
    base_dir: str
    manifests: tuple[Mapping[str, str], ...]
    runlists: tuple[Mapping[str, Any], ...]
    universe_digest: str

    @property
    def manifest_count(self) -> int:
        return len(self.manifests)


def load_frozen_runlist_report(
    report_path: str | Path, *, artifact_base_dir: str | Path | None = None
) -> FrozenRunlist:
    """Load and verify one frozen runlist report and all of its bound artifacts."""

    raw_report = Path(report_path)
    if raw_report.is_symlink():
        raise ValueError("runlist report must not be a symlink")
    report = raw_report.resolve()
    if not report.is_file():
        raise ValueError("runlist report must be a regular file")
    payload = json.loads(report.read_text(encoding="utf-8"))
    if not isinstance(payload, Mapping):
        raise ValueError("runlist report must be a mapping")
    status = payload.get("status", payload.get("validation_status"))
    if status != "PASS":
        raise ValueError(f"runlist report status is not PASS: {status!r}")
    if payload.get("exhaustive_union") is not True:
        raise ValueError("runlist report is not exhaustive")
    if payload.get("disjoint_union") is not True:
        raise ValueError("runlist report is not disjoint")
    entries = payload.get("runlists")
    if not isinstance(entries, list) or not entries:
        raise ValueError("runlist report contains no runlists")

    if artifact_base_dir is None:
        # Checked-in runlists use repository-root-relative manifest paths.  A
        # temporary/frozen external report instead keeps all paths beside the
        # report, so retain that local default when no repository ``artifact``
        # marker is present.
        artifact_parent = next(
            (candidate.parent for candidate in report.parents if candidate.name == "artifact"),
            None,
        )
        base = artifact_parent or report.parent
    else:
        raw_base = Path(artifact_base_dir)
        if raw_base.is_symlink():
            raise ValueError("artifact_base_dir must not be a symlink")
        base = (report.parent / raw_base if not raw_base.is_absolute() else raw_base).resolve()
    if not base.is_dir():
        raise ValueError("artifact_base_dir must be an existing non-symlink directory")
    try:
        report.relative_to(base)
    except ValueError as error:
        raise ValueError("runlist report is outside declared artifact_base_dir") from error

    manifests: list[Mapping[str, str]] = []
    seen: set[str] = set()
    verified_runlists: list[Mapping[str, Any]] = []
    for index, item in enumerate(entries):
        if not isinstance(item, Mapping):
            raise ValueError(f"runlists[{index}] must be a mapping")
        raw_path = item.get("runlist", item.get("path", item.get("runlist_path")))
        if not isinstance(raw_path, str) or not raw_path.strip():
            raise ValueError(f"runlists[{index}] lacks path")
        runlist = _bound_path(
            raw_path,
            base_dir=base,
            local_dir=report.parent,
            label=f"runlists[{index}]",
        )
        if not runlist.is_file():
            raise ValueError(f"runlist does not exist: {runlist}")
        declared_runlist_digest = _require_digest(
            item.get("runlist_sha256", item.get("sha256")),
            f"runlists[{index}].runlist_sha256",
        )
        if _digest(runlist) != declared_runlist_digest:
            raise ValueError(f"runlist checksum mismatch: {runlist}")
        records = _runlist_entries(runlist)
        source_shards = item.get("source_shards", {})
        verified_source_shards: list[Mapping[str, Any]] = []
        if source_shards:
            if not isinstance(source_shards, Mapping):
                raise ValueError(f"runlists[{index}].source_shards must be a mapping")
            for shard_name, shard_item in source_shards.items():
                if not isinstance(shard_item, Mapping):
                    raise ValueError(f"source shard {shard_name} must be a mapping")
                shard_raw_path = shard_item.get("path")
                if not isinstance(shard_raw_path, str) or not shard_raw_path.strip():
                    raise ValueError(f"source shard {shard_name} lacks path")
                shard = _bound_path(
                    shard_raw_path,
                    base_dir=base,
                    local_dir=report.parent,
                    label=f"source shard {shard_name}",
                )
                if not shard.is_file() or shard.is_symlink():
                    raise ValueError(f"source shard is not a safe regular file: {shard}")
                shard_digest = _require_digest(
                    shard_item.get("sha256"), f"source shard {shard_name}.sha256"
                )
                if _digest(shard) != shard_digest:
                    raise ValueError(f"source shard checksum mismatch: {shard}")
                shard_count = shard_item.get("manifest_count")
                if isinstance(shard_count, bool) or not isinstance(shard_count, int):
                    raise ValueError(f"source shard {shard_name}.manifest_count must be an integer")
                actual_shard_count = sum(
                    1 for line in shard.read_text(encoding="utf-8").splitlines()
                    if line.strip() and not line.lstrip().startswith("#")
                )
                if shard_count != actual_shard_count:
                    raise ValueError(f"source shard count mismatch: {shard}")
                verified_source_shards.append(
                    {
                        "name": str(shard_name),
                        "path": str(shard),
                        "sha256": shard_digest,
                        "manifest_count": shard_count,
                    }
                )
        declared_count = item.get("manifest_count")
        if isinstance(declared_count, bool) or not isinstance(declared_count, int):
            raise ValueError(f"runlists[{index}].manifest_count must be an integer")
        if declared_count != len(records):
            raise ValueError(f"runlist count mismatch: {runlist}")
        declared_ids = item.get("manifest_ids")
        declared_checksums = item.get("manifest_sha256")
        if declared_ids is not None and len(declared_ids) != len(records):
            raise ValueError(f"runlists[{index}].manifest_ids count mismatch")
        if declared_checksums is not None and len(declared_checksums) != len(records):
            raise ValueError(f"runlists[{index}].manifest_sha256 count mismatch")
        for position, (raw_manifest, record_checksum) in enumerate(records):
            manifest = _bound_path(
                raw_manifest,
                base_dir=base,
                local_dir=runlist.parent,
                label="manifest path",
            )
            if not manifest.is_file() or manifest.is_symlink():
                raise ValueError(f"manifest path is not a safe regular file: {manifest}")
            declared = record_checksum
            if declared_checksums is not None:
                declared = str(declared_checksums[position])
            if declared is not None:
                declared = _require_digest(declared, "manifest checksum")
            identity = _manifest_identity(manifest, declared)
            if declared_ids is not None:
                expected_id = str(declared_ids[position])
                if expected_id not in {identity["manifest_checksum"], identity["episode_id"], manifest.stem}:
                    raise ValueError(f"manifest id mismatch: {manifest}")
            key = identity["manifest_checksum"]
            if key in seen:
                raise ValueError(f"duplicate manifest in frozen runlists: {key}")
            seen.add(key)
            manifests.append(identity)
        verified_runlists.append(
            {
                "path": str(runlist),
                "sha256": declared_runlist_digest,
                "manifest_count": len(records),
                "source_shards": verified_source_shards,
            }
        )

    total = payload.get("total_manifests")
    if total is not None and total != len(manifests):
        raise ValueError("runlist report total_manifests mismatch")
    return FrozenRunlist(
        report_path=str(report),
        report_sha256=_digest(report),
        base_dir=str(base),
        manifests=tuple(manifests),
        runlists=tuple(verified_runlists),
        universe_digest=_universe_digest(manifests),
    )


def build_expected_universe(
    frozen: FrozenRunlist,
    protocol: RuntimeProtocol,
    *,
    gamma: float,
    seed_slots: Sequence[int] | None = None,
) -> frozenset[tuple[str, str, str, int, int]]:
    methods = tuple(protocol.primary_methods + protocol.ablation_methods)
    slots = tuple(protocol.seed_slots if seed_slots is None else seed_slots)
    return frozenset(
        (
            str(manifest["manifest_checksum"]),
            method,
            str(float(gamma)),
            int(slot),
            repetition,
        )
        for manifest in frozen.manifests
        for method in methods
        for slot in slots
        for repetition in range(protocol.repetitions)
    )


def validate_complete_grid(
    rows: Sequence[Mapping[str, Any]],
    protocol: RuntimeProtocol,
    frozen: FrozenRunlist,
    *,
    gamma: float,
    evidence_class: str | None = None,
) -> dict[str, Any]:
    """Require exact manifest/method/gamma/slot/repetition coverage."""

    slots = tuple(protocol.seed_slots)
    if evidence_class == "pilot" and slots != _PILOT_SLOTS:
        raise ValueError(f"pilot grid must use exactly six runtime slots, got {slots}")
    expected_parameters = load_parameters(gamma=gamma)
    expected_registry = method_registry_checksum(protocol)
    expected = build_expected_universe(frozen, protocol, gamma=gamma)
    identity = {str(item["manifest_checksum"]): item for item in frozen.manifests}
    observed: set[tuple[str, str, str, int, int]] = set()
    for row in rows:
        for key in (
            "manifest_checksum",
            "episode_id",
            "repository",
            "evidence_class",
            "method",
            "gamma",
            "seed_slot",
            "repetition_index",
            "runtime_protocol_version",
            "protocol_checksum",
            "parameters_checksum",
            "parameters_file_checksum",
            "method_registry_checksum",
        ):
            if not str(row.get(key, "")).strip():
                raise ValueError(f"production grid row is missing {key}")
        if str(row["runtime_protocol_version"]) != protocol.protocol_version:
            raise ValueError("production grid runtime protocol version mismatch")
        if str(row["protocol_checksum"]) != protocol.checksum:
            raise ValueError("production grid protocol checksum mismatch")
        if str(row["method_registry_checksum"]) != expected_registry:
            raise ValueError("production grid method registry checksum mismatch")
        manifest_key = str(row["manifest_checksum"])
        expected_manifest = identity.get(manifest_key)
        if expected_manifest is None:
            raise ValueError(f"row contains manifest outside frozen runlist: {manifest_key}")
        for field in ("episode_id", "repository", "evidence_class"):
            if str(row[field]) != str(expected_manifest[field]):
                raise ValueError(f"row {field} disagrees with frozen manifest: {manifest_key}")
        if evidence_class is not None and str(row["evidence_class"]) != evidence_class:
            raise ValueError(f"row evidence class is not {evidence_class!r}")
        try:
            cell = (
                manifest_key,
                str(row["method"]),
                str(float(row["gamma"])),
                int(row["seed_slot"]),
                int(row["repetition_index"]),
            )
        except (TypeError, ValueError) as error:
            raise ValueError("production grid row has invalid cell identity") from error
        if str(row["parameters_checksum"]) != expected_parameters.checksum:
            raise ValueError("production grid parameters checksum mismatch")
        if str(row["parameters_file_checksum"]) != expected_parameters.file_checksum:
            raise ValueError("production grid parameters file checksum mismatch")
        if cell in observed:
            raise ValueError(f"duplicate production grid row: {cell}")
        observed.add(cell)
    missing = expected - observed
    extra = observed - expected
    if missing or extra:
        raise ValueError(
            "production grid is not exhaustive: "
            f"missing={len(missing)}, extra={len(extra)}"
        )
    return {
        "report_path": frozen.report_path,
        "report_sha256": frozen.report_sha256,
        "artifact_base_dir": frozen.base_dir,
        "runlists": [dict(item) for item in frozen.runlists],
        "runlist_universe_digest": frozen.universe_digest,
        "manifest_identities": [
            {
                key: manifest[key]
                for key in ("manifest_checksum", "episode_id", "repository", "evidence_class")
            }
            for manifest in frozen.manifests
        ],
        "manifest_count": frozen.manifest_count,
        "method_count": len(protocol.primary_methods + protocol.ablation_methods),
        "gamma": float(gamma),
        "seed_slots": list(slots),
        "repetitions": protocol.repetitions,
        "expected_row_count": len(expected),
        "observed_row_count": len(observed),
        "pilot_runtime_seed_slots": list(_PILOT_SLOTS),
        "confirmatory_repository_recommendation": [20, 40],
        "confirmatory_seed_slot_recommendation": [6, 12],
        "recommendation_scope": "post_pilot_confirmatory_protocol_freeze",
    }


# Short aliases keep the boundary easy to discover for callers and tests.
load_frozen_runlist = load_frozen_runlist_report
