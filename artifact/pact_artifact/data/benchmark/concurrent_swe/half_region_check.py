"""N=64-only confirmatory check for the delta~=0.5 neighborhood."""
from __future__ import annotations

import argparse
import json
import time
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq

from . import confirmatory_adaptive as adaptive


N = 64
PRIMARY_TARGETS = tuple(k / 64 for k in range(29, 36))
EXTENSION_TARGETS = tuple(k / 64 for k in range(36, 39))
REGIONS = ((0.45, 0.50), (0.50, 0.55), (0.45, 0.55), (0.45, 0.60))
SCREEN = {"starts": 4, "swaps": 2, "frontier": 128}
STRONG = {"starts": 8, "swaps": 4, "frontier": 256}
SEED = 20260910


def region(value: float) -> str | None:
    for lo, hi in REGIONS:
        if lo <= value < hi:
            return f"[{lo:.2f},{hi:.2f})"
    return None


def _read(path: Path, cols: list[str]) -> list[dict[str, Any]]:
    return pq.read_table(path, columns=cols).to_pylist()


def _write(rows: list[dict[str, Any]], path: Path) -> None:
    if rows:
        pq.write_table(pa.Table.from_pylist(rows), path, compression="zstd")


def _support(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out = []
    for lo, hi in REGIONS:
        rr = [r for r in rows if lo <= r["achieved_delta"] < hi]
        by_repo: dict[str, list[dict[str, Any]]] = {}
        for r in rr:
            by_repo.setdefault(r["repository_id"], []).append(r)
        out.append({
            "N": N, "region": f"[{lo:.2f},{hi:.2f})",
            "repository_support_count": len(by_repo),
            "multiple_witness_repository_count": sum(len(v) >= 2 for v in by_repo.values()),
            "small_support_count": sum(v[0]["repo_size_stratum"] == "SMALL" for v in by_repo.values()),
            "medium_support_count": sum(v[0]["repo_size_stratum"] == "MEDIUM" for v in by_repo.values()),
            "large_support_count": sum(v[0]["repo_size_stratum"] == "LARGE" for v in by_repo.values()),
            "witness_count": len(rr), "unresolved_repository_count": 0,
            "maximum_possible_support": len(by_repo), "support_reaches_20": len(by_repo) >= 20,
        })
    return out


def _collect(out: Path) -> list[dict[str, Any]]:
    rows = []
    for p in (out / "checkpoints").glob("*.json"):
        try:
            r = json.loads(p.read_text(encoding="utf-8"))
            if r.get("N") == N and r.get("status") == "COMPLETE":
                rows.append(r)
        except (OSError, json.JSONDecodeError):
            pass
    chosen = {}
    for r in rows:
        key = (r["repository_id"], r["N"], r["target_delta"])
        if key not in chosen or r.get("phase") == "strong":
            chosen[key] = r
    return list(chosen.values())


def run(root: Path, workers: int = 4) -> dict[str, Any]:
    started = time.perf_counter()
    base = root / "interaction_graph_v1"
    source = base / "benchmark_sampling"
    out = base / "overlap_feasibility_confirmatory" / "delta_half_check"
    (out / "checkpoints").mkdir(parents=True, exist_ok=True)
    repos = _read(source / "selected_repositories.parquet", ["repository_id", "repository_size_stratum"])
    counts: dict[str, int] = {}
    for r in _read(source / "task_overlap_nodes.parquet", ["repository_id"]):
        counts[r["repository_id"]] = counts.get(r["repository_id"], 0) + 1
    repos = [{**r, "candidate_task_count": counts.get(r["repository_id"], 0)} for r in repos]
    feasible = [r for r in repos if r["candidate_task_count"] >= N]
    if len(repos) != 64 or len(feasible) != 57:
        raise ValueError("selected or N=64-feasible population changed")

    # Reuse the proven adaptive worker/checkpoint engine in this isolated dir.
    screen = adaptive._run_phase(out, feasible, N, PRIMARY_TARGETS, SCREEN, workers, None, "screen")
    rows = _collect(out)
    support = _support(rows)
    c = next(x for x in support if x["region"] == "[0.45,0.55)")
    extension = []
    if c["repository_support_count"] < 20:
        extension = adaptive._run_phase(out, feasible, N, EXTENSION_TARGETS, SCREEN, workers, None, "screen")
        rows = _collect(out)
        support = _support(rows)
    # Strong escalation is only for a borderline primary region; if all
    # feasible repositories were screened, the counting bound is decisive.
    strong = []
    c = next(x for x in support if x["region"] == "[0.45,0.55)")
    if 15 <= c["repository_support_count"] < 20:
        # Re-run only repositories not currently supporting C, using strong
        # settings. Their checkpoint namespace is separate and resumable.
        supported = {r["repository_id"] for r in rows if 0.45 <= r.get("achieved_delta", -1) < 0.55}
        negative = [r for r in feasible if r["repository_id"] not in supported]
        strong = adaptive._run_phase(out, negative, N, PRIMARY_TARGETS + EXTENSION_TARGETS,
                                     STRONG, workers, None, "strong")
        rows = _collect(out)
        support = _support(rows)

    _write(rows, out / "n64_half_region_targets.parquet")
    _write(support, out / "n64_half_region_support.parquet")
    previous_witnesses = _read(base / "overlap_feasibility/repo_n_intermediate_witnesses.parquet",
                               ["repository_id", "N", "metric", "achieved_value"])
    previous_frontier = _read(base / "overlap_feasibility/repo_n_extreme_frontier.parquet",
                              ["repository_id", "N", "metric", "achieved_value"])
    existing_rows = previous_witnesses + previous_frontier
    cross = {}
    for lo, hi in REGIONS:
        name = f"[{lo:.2f},{hi:.2f})"
        vals = {}
        for n in [4, 8, 16, 32]:
            vals[n] = len({r["repository_id"] for r in existing_rows
                           if r["metric"] == "delta" and r["N"] == n and lo <= r["achieved_value"] < hi})
        vals[64] = len({r["repository_id"] for r in rows if lo <= r["achieved_delta"] < hi})
        cross[name] = {"support_by_N": {str(n): vals.get(n, 0) for n in [4, 8, 16, 32, 64]},
                       "min_support": min(vals.get(n, 0) for n in [4, 8, 16, 32, 64])}
    summary = {"status": "COMPLETE", "N": 64, "workers": workers,
               "feasible_repositories": len(feasible), "primary_targets": list(PRIMARY_TARGETS),
               "extension_targets": list(EXTENSION_TARGETS), "completed_cells": len(rows),
               "screen_cells": len(screen), "extension_cells": len(extension), "strong_cells": len(strong),
               "support": support, "cross_N": cross, "threshold_labels_created": False,
               "previous_audit_modified": False, "runtime_seconds": time.perf_counter() - started}
    (out / "cross_n_half_region_support.json").write_text(json.dumps(cross, indent=2), encoding="utf-8")
    (out / "half_region_summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    manifest = {"schema": "pact.concurrent-swesmith-delta-half-check/v1", **summary,
                "checkpoint_granularity": "repository,N,target_delta", "screen_budget": SCREEN,
                "strong_budget": STRONG, "outputs": [p.name for p in out.iterdir() if p.name != "checkpoints"]}
    (out / "half_region_manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return summary


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--workers", type=int, default=4)
    a = ap.parse_args()
    print(json.dumps(run(Path(__file__).resolve().parents[4], max(1, a.workers)), indent=2))
