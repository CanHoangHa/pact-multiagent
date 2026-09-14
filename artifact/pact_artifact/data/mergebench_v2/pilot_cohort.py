"""Deterministic small-cohort selection for offline PACT experiments."""

from __future__ import annotations

import hashlib
from collections import defaultdict
from typing import Any, Iterable, Mapping


COHORT_VERSION = "pilot-cohort-v1"
COHORT_SEED = "PACT_MERGEBENCH_PILOT_COHORT_V1"
ECOSYSTEMS = ("python", "java", "js_ts", "c_cpp")


def ecosystem_for_partition(partition: str | None) -> str | None:
    language = str(partition or "").split("/", 1)[0].lower()
    mapping = {
        "python": "python",
        "java": "java",
        "javascript": "js_ts",
        "typescript": "js_ts",
        "c": "c_cpp",
        "cpp": "c_cpp",
        "csharp": "csharp",
    }
    # C# is intentionally explicit and is not one of the four pilot
    # ecosystems.  Returning it here lets callers reject it visibly instead
    # of silently folding it into C/C++.
    return mapping.get(language)


def _digest(ecosystem: str, uid: str) -> str:
    return hashlib.sha256(f"{COHORT_SEED}|{ecosystem}|{uid}".encode("utf-8")).hexdigest()


def _support_stratum(row: Mapping[str, Any]) -> int:
    exact = int(row.get("official_exact_count", 0) or 0)
    raw = int(row.get("raw_case_count", 0) or 0)
    if exact > 0 and raw > 0:
        return 0
    if raw > 0:
        return 1
    return 2


def _contrastive_discovery(rows: list[dict[str, Any]], count: int) -> list[dict[str, Any]]:
    strata: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        strata[_support_stratum(row)].append(row)
    for values in strata.values():
        values.sort(key=lambda row: (_digest(row["ecosystem"], row["repository_uid"]), row["repository_uid"]))

    chosen: list[dict[str, Any]] = []
    cursor = 0
    while len(chosen) < count and any(strata.values()):
        bucket = cursor % 3
        if strata[bucket]:
            chosen.append(strata[bucket].pop(0))
        cursor += 1
        if cursor > count * 12 and not any(strata[b] for b in range(3)):
            break
    if len(chosen) < count:
        remaining = sorted(
            (row for values in strata.values() for row in values),
            key=lambda row: (_digest(row["ecosystem"], row["repository_uid"]), row["repository_uid"]),
        )
        chosen.extend(remaining[: count - len(chosen)])
    return chosen[:count]


def build_pilot_cohort(
    rows: Iterable[Mapping[str, Any]],
    *,
    per_ecosystem: int = 8,
    discovery_per_ecosystem: int = 6,
    heldout_per_ecosystem: int = 2,
    max_cases_per_repo: int = 8,
) -> dict[str, Any]:
    if discovery_per_ecosystem + heldout_per_ecosystem != per_ecosystem:
        raise ValueError("cohort split must equal per-ecosystem total")

    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    seen: set[str] = set()
    for source in rows:
        row = dict(source)
        uid = str(row.get("repository_uid", ""))
        ecosystem = ecosystem_for_partition(row.get("partition") or row.get("partition_id"))
        if not uid or not ecosystem or uid in seen or not row.get("artifact_valid", True):
            continue
        row["repository_uid"] = uid
        row["ecosystem"] = ecosystem
        seen.add(uid)
        grouped[ecosystem].append(row)

    selected: list[dict[str, Any]] = []
    for ecosystem in ECOSYSTEMS:
        available = grouped.get(ecosystem, [])
        if len(available) < per_ecosystem:
            raise ValueError(f"ecosystem {ecosystem} has {len(available)} eligible repositories, need {per_ecosystem}")
        discovery = _contrastive_discovery(available, discovery_per_ecosystem)
        chosen_uids = {row["repository_uid"] for row in discovery}
        remaining = [row for row in available if row["repository_uid"] not in chosen_uids]
        heldout = sorted(
            remaining,
            key=lambda row: (_digest(ecosystem + "|heldout", row["repository_uid"]), row["repository_uid"]),
        )[:heldout_per_ecosystem]
        for split, values in (("discovery", discovery), ("held_out", heldout)):
            for row in values:
                selected.append({
                    **row,
                    "split": split,
                    "max_cases": max_cases_per_repo,
                    "cohort_rank_digest": _digest(ecosystem, row["repository_uid"]),
                })

    selected.sort(key=lambda row: (ECOSYSTEMS.index(row["ecosystem"]), row["split"], row["repository_uid"]))
    return {
        "schema": "pact.mergebench-v2-pilot-cohort/1",
        "cohort_version": COHORT_VERSION,
        "seed": COHORT_SEED,
        "ecosystems": list(ECOSYSTEMS),
        "per_ecosystem": per_ecosystem,
        "discovery_per_ecosystem": discovery_per_ecosystem,
        "heldout_per_ecosystem": heldout_per_ecosystem,
        "max_cases_per_repo": max_cases_per_repo,
        "repositories": selected,
    }
