"""Streaming-friendly coverage analysis over compact repository summaries."""

from __future__ import annotations

import hashlib
import json
import random
import statistics
from pathlib import Path
from typing import Any, Mapping


USABLE_STATUSES = {"REPLAY_COMPLETE", "REPLAY_PARTIAL", "NO_MERGES_FOUND"}


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    with Path(path).open(encoding="utf-8") as stream:
        for line in stream:
            if line.strip():
                rows.append(json.loads(line))
    return rows


def _selection_uids(value: Path | Mapping[str, Any]) -> set[str]:
    manifest = json.loads(Path(value).read_text(encoding="utf-8")) if isinstance(value, Path) else value
    return {str(row["repository_uid"]) for row in manifest.get("repositories", [])}


def _metric(rows: list[dict[str, Any]]) -> dict[str, Any]:
    values = [(str(row["repository_uid"]), int(row.get("raw_case_count", 0) or 0)) for row in rows]
    ordered = sorted(values, key=lambda item: (-item[1], item[0]))
    counts = [count for _, count in values]
    nonzero = [count for count in counts if count > 0]
    total = sum(counts)

    def share(limit: int) -> float:
        return sum(count for _, count in ordered[:limit]) / total if total else 0.0

    statuses: dict[str, int] = {}
    for row in rows:
        status = str(row.get("status", row.get("terminal_status", "UNKNOWN")))
        statuses[status] = statuses.get(status, 0) + 1
    return {
        "repositories": len(rows),
        "repos_with_cases": len(nonzero),
        "repo_nonzero_rate": len(nonzero) / len(rows) if rows else 0.0,
        "raw_cases": total,
        "median_cases_per_nonzero_repo": statistics.median(nonzero) if nonzero else 0,
        "mean_cases_per_nonzero_repo": statistics.mean(nonzero) if nonzero else 0.0,
        "max_cases_per_repo": max(counts) if counts else 0,
        "top1_share": share(1),
        "top5_share": share(5),
        "top10_share": share(10),
        "top20_share": share(20),
        "top20_repositories": [{"repository_uid": uid, "raw_cases": count} for uid, count in ordered[:20]],
        "statuses": statuses,
        "values": values,
    }


def _partition_metrics(rows: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    partitions = sorted({str(row.get("partition_id", "UNKNOWN")) for row in rows})
    total_cases = sum(int(row.get("raw_case_count", 0) or 0) for row in rows)
    result: dict[str, dict[str, Any]] = {}
    for partition in partitions:
        selected = [row for row in rows if str(row.get("partition_id", "UNKNOWN")) == partition]
        metric = _metric(selected)
        usable = sum(str(row.get("status")) in USABLE_STATUSES for row in selected)
        failures = len(selected) - usable
        result[partition] = {
            "selected_repositories": len(selected),
            "usable_repositories": usable,
            "repositories_with_cases": metric["repos_with_cases"],
            "nonzero_rate": metric["repo_nonzero_rate"],
            "raw_cases": metric["raw_cases"],
            "failure_rate": failures / len(selected) if selected else 0.0,
            "case_share": metric["raw_cases"] / total_cases if total_cases else 0.0,
        }
    return result


def _percentile(values: list[float], fraction: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    index = (len(ordered) - 1) * fraction
    lower = int(index)
    upper = min(lower + 1, len(ordered) - 1)
    return ordered[lower] + (ordered[upper] - ordered[lower]) * (index - lower)


def _bootstrap(rows: list[dict[str, Any]], *, seed: int, replicates: int) -> dict[str, list[float]]:
    if not rows:
        return {}
    rng = random.Random(seed)
    result = {key: [] for key in ("repo_nonzero_rate", "median_cases_per_nonzero_repo", "mean_cases_per_nonzero_repo", "top10_concentration")}
    for _ in range(replicates):
        sample = [rows[rng.randrange(len(rows))] for _ in rows]
        metric = _metric(sample)
        result["repo_nonzero_rate"].append(float(metric["repo_nonzero_rate"]))
        result["median_cases_per_nonzero_repo"].append(float(metric["median_cases_per_nonzero_repo"]))
        result["mean_cases_per_nonzero_repo"].append(float(metric["mean_cases_per_nonzero_repo"]))
        result["top10_concentration"].append(float(metric["top10_share"]))
    return {
        key: [_percentile(values, 0.025), _percentile(values, 0.975)]
        for key, values in result.items()
    }


def analyze_summary(
    summary_path: Path,
    selections: Mapping[int, Path | Mapping[str, Any]],
    *,
    bootstrap_seed: int = 800,
    bootstrap_replicates: int = 500,
) -> dict[str, Any]:
    rows = _read_jsonl(Path(summary_path))
    by_uid = {str(row["repository_uid"]): row for row in rows}
    uid_sets = {int(target): _selection_uids(value) for target, value in selections.items()}
    metrics: dict[str, dict[str, Any]] = {}
    partition_metrics: dict[str, dict[str, dict[str, Any]]] = {}
    for target, uids in sorted(uid_sets.items()):
        selected = [by_uid[uid] for uid in sorted(uids) if uid in by_uid]
        metrics[str(target)] = _metric(selected)
        partition_metrics[str(target)] = _partition_metrics(selected)

    new_201_400 = uid_sets.get(400, set()) - uid_sets.get(200, set())
    new_401_800 = uid_sets.get(800, set()) - uid_sets.get(400, set())
    bootstrap_target = max(uid_sets) if uid_sets else 0
    result = {
        "schema": "pact.mergebench-v2-pilot-coverage/1",
        "summary_path": str(summary_path),
        "targets": sorted(uid_sets),
        "metrics": metrics,
        "partitions": partition_metrics,
        "new_201_400": _metric([by_uid[uid] for uid in sorted(new_201_400) if uid in by_uid]),
        "new_401_800": _metric([by_uid[uid] for uid in sorted(new_401_800) if uid in by_uid]),
        "bootstrap_seed": bootstrap_seed,
        "bootstrap_replicates": bootstrap_replicates,
        "bootstrap": _bootstrap(
            [by_uid[uid] for uid in sorted(uid_sets.get(bootstrap_target, set())) if uid in by_uid],
            seed=bootstrap_seed,
            replicates=bootstrap_replicates,
        ),
        "failure_sensitivity_800": {
            "complete_plus_partial": _metric([
                by_uid[uid] for uid in sorted(uid_sets.get(800, set()))
                if uid in by_uid and by_uid[uid].get("status") in {"REPLAY_COMPLETE", "REPLAY_PARTIAL"}
            ]),
            "complete_only": _metric([
                by_uid[uid] for uid in sorted(uid_sets.get(800, set()))
                if uid in by_uid and by_uid[uid].get("status") == "REPLAY_COMPLETE"
            ]),
        },
    }
    result["hash"] = hashlib.sha256(json.dumps(result, sort_keys=True, default=str).encode("utf-8")).hexdigest()
    return result


def write_coverage_report(result: Mapping[str, Any], output: Path) -> None:
    Path(output).parent.mkdir(parents=True, exist_ok=True)
    Path(output).write_text(json.dumps(result, indent=2, sort_keys=True, default=str) + "\n", encoding="utf-8")
