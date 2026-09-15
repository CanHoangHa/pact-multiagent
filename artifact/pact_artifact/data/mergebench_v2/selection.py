"""Frozen, metadata-only repository selection for Merge-Bench collection."""
from __future__ import annotations

import hashlib
import json
import os
from collections import defaultdict
from pathlib import Path
from typing import Iterable, Mapping

from . import PIPELINE_VERSION, SCHEMA_VERSION
from .runtime import canonical_remote_identity, repository_uid


SELECTION_VERSION = "selection-v1"
SELECTION_SEED = "PACT_MERGEBENCH_SELECTION_V1"
PARTITION_ORDER = (
    "c/test", "cpp/test", "csharp/test", "go/test", "javascript/test",
    "typescript/test", "java/train", "java/test", "php/test", "python/test",
    "ruby/test", "rust/test",
)
OFFICIAL_CASE_COUNTS = {
    "c/test": 630, "cpp/test": 787, "csharp/test": 889, "go/test": 676,
    "javascript/test": 759, "typescript/test": 799, "java/train": 3424,
    "java/test": 1663, "php/test": 574, "python/test": 761, "ruby/test": 653,
    "rust/test": 716,
}
FROZEN_QUOTAS = {
    "c/test": {"target_020": 1, "target_100": 5, "target_200": 10},
    "cpp/test": {"target_020": 1, "target_100": 6, "target_200": 13},
    "csharp/test": {"target_020": 2, "target_100": 7, "target_200": 14},
    "go/test": {"target_020": 1, "target_100": 6, "target_200": 11},
    "javascript/test": {"target_020": 1, "target_100": 6, "target_200": 12},
    "typescript/test": {"target_020": 1, "target_100": 6, "target_200": 13},
    "java/train": {"target_020": 6, "target_100": 28, "target_200": 56},
    "java/test": {"target_020": 3, "target_100": 14, "target_200": 27},
    "php/test": {"target_020": 1, "target_100": 5, "target_200": 9},
    "python/test": {"target_020": 1, "target_100": 6, "target_200": 12},
    "ruby/test": {"target_020": 1, "target_100": 5, "target_200": 11},
    "rust/test": {"target_020": 1, "target_100": 6, "target_200": 12, "target_400": 24},
}
FROZEN_QUOTAS["c/test"]["target_400"] = 20
FROZEN_QUOTAS["cpp/test"]["target_400"] = 26
FROZEN_QUOTAS["csharp/test"]["target_400"] = 28
FROZEN_QUOTAS["go/test"]["target_400"] = 22
FROZEN_QUOTAS["javascript/test"]["target_400"] = 24
FROZEN_QUOTAS["typescript/test"]["target_400"] = 26
FROZEN_QUOTAS["java/train"]["target_400"] = 112
FROZEN_QUOTAS["java/test"]["target_400"] = 54
FROZEN_QUOTAS["php/test"]["target_400"] = 18
FROZEN_QUOTAS["python/test"]["target_400"] = 24
FROZEN_QUOTAS["ruby/test"]["target_400"] = 22
for _partition, _values in FROZEN_QUOTAS.items():
    _values["target_800"] = _values["target_400"] * 2
TARGETS = ("target_020", "target_100", "target_200", "target_400", "target_800")
SOURCE_FILE_PARTITIONS = {
    "builder_input_repos_reaper_C_0_1000.csv": "c/test",
    "builder_input_repos_reaper_C++_0_1000.csv": "cpp/test",
    "builder_input_repos_reaper_C#_0_1000.csv": "csharp/test",
    "builder_input_repos_github_Go_0_1000.csv": "go/test",
    "builder_input_repos_github_Javascript_0_1000.csv": "javascript/test",
    "builder_input_repos_github_Typescript_0_1000.csv": "typescript/test",
    "builder_input_repos_reaper_Java_0_1000.csv": "java/train",
    "builder_input_repos_reaper_Java_1000_1200.csv": "java/test",
    "builder_input_repos_reaper_PHP_0_1000.csv": "php/test",
    "builder_input_repos_reaper_Python_0_1000.csv": "python/test",
    "builder_input_repos_reaper_Ruby_0_1000.csv": "ruby/test",
    "builder_input_repos_github_Rust_0_1000.csv": "rust/test",
}


def partition_for_source_file(source_file: str) -> str:
    try:
        return SOURCE_FILE_PARTITIONS[str(source_file)]
    except KeyError as exc:
        raise ValueError(f"candidate source file is outside frozen selection frame: {source_file!r}") from exc


def rank_candidate(row: Mapping[str, object]) -> str:
    partition = str(row["partition_id"])
    identity = str(row.get("canonical_repository_identity") or canonical_remote_identity(str(row["repository"])))
    payload = f"{SELECTION_SEED}|{partition}|{identity}"
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _canonical_row(row: Mapping[str, object]) -> dict:
    value = dict(row)
    value["partition_id"] = str(value["partition_id"])
    value["repository"] = str(value["repository"]).strip()
    value["canonical_repository_identity"] = canonical_remote_identity(value["repository"])
    value["repository_uid"] = repository_uid(value["canonical_repository_identity"])
    value["ranking_digest"] = rank_candidate(value)
    return value


def select_candidates(rows: Iterable[Mapping[str, object]], *, target: str, include_reserve: bool = False):
    if target not in TARGETS:
        raise ValueError(f"unknown selection target: {target}")
    grouped: dict[str, list[dict]] = defaultdict(list)
    invalid: list[dict] = []
    for original in rows:
        try:
            value = _canonical_row(original)
            if value["partition_id"] not in PARTITION_ORDER:
                raise ValueError("unknown partition")
            grouped[value["partition_id"]].append(value)
        except (KeyError, TypeError, ValueError) as exc:
            value = dict(original)
            value.update({
                "eligibility_status": "PRE_REPLAY_INELIGIBLE",
                "exclusion_reason": f"canonical_identity_invalid:{exc}",
                "replacement_for": None,
                "replacement_rank": None,
            })
            invalid.append(value)

    selected: list[dict] = []
    reserve: list[dict] = invalid
    selected_identities: set[str] = set()
    for partition in PARTITION_ORDER:
        ranked = sorted(grouped.get(partition, []), key=lambda row: (row["ranking_digest"], row["canonical_repository_identity"]))
        quota = FROZEN_QUOTAS[partition][target]
        accepted = 0
        skipped_before_accept = 0
        for rank, value in enumerate(ranked, 1):
            identity = value["canonical_repository_identity"]
            if identity in selected_identities:
                duplicate = dict(value)
                duplicate.update({
                    "selected_rank": rank,
                    "eligibility_status": "PRE_REPLAY_INELIGIBLE",
                    "exclusion_reason": "duplicate_canonical_repository_identity",
                    "replacement_for": f"{partition}:{rank}",
                    "replacement_rank": None,
                })
                reserve.append(duplicate)
                skipped_before_accept += 1
                continue
            if accepted >= quota:
                extra = dict(value)
                extra.update({"selected_rank": rank, "eligibility_status": "ELIGIBLE_NOT_SELECTED", "exclusion_reason": None,
                              "replacement_for": None, "replacement_rank": None})
                reserve.append(extra)
                continue
            chosen = dict(value)
            chosen.update({"selected_rank": rank, "eligibility_status": "ELIGIBLE_SELECTED",
                           "exclusion_reason": None, "replacement_for": None, "replacement_rank": None})
            selected.append(chosen)
            selected_identities.add(identity)
            accepted += 1
        if accepted < quota:
            raise ValueError(f"partition {partition} has only {accepted} eligible candidates for {target}, need {quota}")
    selected.sort(key=lambda row: (PARTITION_ORDER.index(row["partition_id"]), row["selected_rank"], row["canonical_repository_identity"]))
    reserve.sort(key=lambda row: (PARTITION_ORDER.index(row.get("partition_id", PARTITION_ORDER[0])) if row.get("partition_id") in PARTITION_ORDER else len(PARTITION_ORDER), row.get("selected_rank") or 0, row.get("canonical_repository_identity", "")))
    return (selected, reserve) if include_reserve else selected


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def load_candidate_rows(path: Path) -> list[dict]:
    import pyarrow.parquet as pq

    rows = pq.read_table(path).to_pylist()
    return [dict(row, partition_id=partition_for_source_file(row["source_file"])) for row in rows]


def validate_official_counts(path: Path) -> dict[str, int]:
    import pyarrow.parquet as pq

    counts: dict[str, int] = defaultdict(int)
    for row in pq.read_table(path, columns=["language", "split"]).to_pylist():
        counts[f"{row['language']}/{row['split']}"] += 1
    actual = dict(counts)
    if actual != OFFICIAL_CASE_COUNTS:
        raise ValueError(f"official case counts differ from frozen V1 counts: {actual}")
    return actual


def generate_selection_v1(candidate_index_path: Path, official_cases_path: Path, output_dir: Path) -> dict:
    candidate_index_path = Path(candidate_index_path).resolve()
    official_cases_path = Path(official_cases_path).resolve()
    rows = load_candidate_rows(candidate_index_path)
    official_counts = validate_official_counts(official_cases_path)
    selected_by_target = {}
    reserves_by_target = {}
    for target in TARGETS:
        selected, reserve = select_candidates(rows, target=target, include_reserve=True)
        selected_by_target[target] = selected
        reserves_by_target[target] = reserve
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    specification = {
        "design_id": "PACT_MERGEBENCH_REPOSITORY_SELECTION_V1",
        "selection_version": SELECTION_VERSION,
        "candidate_index_path": str(candidate_index_path),
        "candidate_index_sha256": _sha256_file(candidate_index_path),
        "official_cases_path": str(official_cases_path),
        "official_cases_sha256": _sha256_file(official_cases_path),
        "canonicalization_rule": "runtime.canonical_remote_identity/v1",
        "ranking_algorithm": "SHA256(seed|partition_id|canonical_repository_identity), ascending; identity ascending tie-break",
        "ranking_seed": SELECTION_SEED,
        "partition_order": list(PARTITION_ORDER),
        "official_case_counts": official_counts,
        "quotas": FROZEN_QUOTAS,
        "pipeline_version": PIPELINE_VERSION,
        "schema_version": SCHEMA_VERSION,
        "targets": {target: len(selected_by_target[target]) for target in TARGETS},
    }
    (output_dir / "selection_spec.json").write_text(json.dumps(specification, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    for target in TARGETS:
        manifest = {
            "schema": "pact.mergebench-v2-selection-manifest/1",
            "design_id": specification["design_id"],
            "selection_version": SELECTION_VERSION,
            "target": target,
            "selection_spec": "selection_spec.json",
            "repositories": selected_by_target[target],
            "reserve": reserves_by_target[target],
        }
        (output_dir / f"{target}.json").write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return specification


def generate_selection_400(candidate_index_path: Path, official_cases_path: Path, output_dir: Path) -> dict:
    """Write target400 extension artifacts without changing frozen old files."""
    candidate_index_path = Path(candidate_index_path).resolve()
    official_cases_path = Path(official_cases_path).resolve()
    rows = load_candidate_rows(candidate_index_path)
    official_counts = validate_official_counts(official_cases_path)
    selected, reserve = select_candidates(rows, target="target_400", include_reserve=True)
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    spec = {
        "design_id": "PACT_MERGEBENCH_REPOSITORY_SELECTION_V1",
        "selection_version": SELECTION_VERSION,
        "extension_target": "target_400",
        "candidate_index_path": str(candidate_index_path),
        "candidate_index_sha256": _sha256_file(candidate_index_path),
        "official_cases_path": str(official_cases_path),
        "official_cases_sha256": _sha256_file(official_cases_path),
        "canonicalization_rule": "runtime.canonical_remote_identity/v1",
        "ranking_algorithm": "SHA256(seed|partition_id|canonical_repository_identity), ascending; identity ascending tie-break",
        "ranking_seed": SELECTION_SEED,
        "partition_order": list(PARTITION_ORDER),
        "official_case_counts": official_counts,
        "quotas": {partition: values["target_400"] for partition, values in FROZEN_QUOTAS.items()},
        "pipeline_version": PIPELINE_VERSION,
        "schema_version": SCHEMA_VERSION,
        "target_count": len(selected),
    }
    (output_dir / "selection_400_spec.json").write_text(json.dumps(spec, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    manifest = {
        "schema": "pact.mergebench-v2-selection-manifest/1",
        "design_id": spec["design_id"], "selection_version": SELECTION_VERSION,
        "target": "target_400", "selection_spec": "selection_400_spec.json",
        "repositories": selected, "reserve": reserve,
    }
    (output_dir / "target_400.json").write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return spec


def generate_selection_800(candidate_index_path: Path, official_cases_path: Path, output_dir: Path) -> dict:
    """Write only the target800 extension, preserving prior frozen manifests."""
    candidate_index_path = Path(candidate_index_path).resolve()
    official_cases_path = Path(official_cases_path).resolve()
    rows = load_candidate_rows(candidate_index_path)
    official_counts = validate_official_counts(official_cases_path)
    selected, reserve = select_candidates(rows, target="target_800", include_reserve=True)
    if len(selected) != 800:
        raise ValueError(f"target800 selection must contain 800 repositories, got {len(selected)}")
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    spec = {
        "design_id": "PACT_MERGEBENCH_REPOSITORY_SELECTION_V1",
        "selection_version": SELECTION_VERSION,
        "extension_target": "target_800",
        "candidate_index_path": str(candidate_index_path),
        "candidate_index_sha256": _sha256_file(candidate_index_path),
        "official_cases_path": str(official_cases_path),
        "official_cases_sha256": _sha256_file(official_cases_path),
        "canonicalization_rule": "runtime.canonical_remote_identity/v1",
        "ranking_algorithm": "SHA256(seed|partition_id|canonical_repository_identity), ascending; identity ascending tie-break",
        "ranking_seed": SELECTION_SEED,
        "partition_order": list(PARTITION_ORDER),
        "official_case_counts": official_counts,
        "quotas": {partition: values["target_800"] for partition, values in FROZEN_QUOTAS.items()},
        "pipeline_version": PIPELINE_VERSION,
        "schema_version": SCHEMA_VERSION,
        "target_count": len(selected),
    }
    (output_dir / "selection_800_spec.json").write_text(json.dumps(spec, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    manifest = {
        "schema": "pact.mergebench-v2-selection-manifest/1",
        "design_id": spec["design_id"], "selection_version": SELECTION_VERSION,
        "target": "target_800", "selection_spec": "selection_800_spec.json",
        "repositories": selected, "reserve": reserve,
    }
    (output_dir / "target_800.json").write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return spec
