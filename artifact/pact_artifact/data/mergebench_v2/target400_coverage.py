"""Coverage analysis for frozen cumulative target200/target400 runs."""
from __future__ import annotations

import hashlib
import json
import random
import re
import statistics
from pathlib import Path


VALID_REPLAY = {"REPLAY_COMPLETE", "REPLAY_PARTIAL", "NO_MERGES_FOUND"}


def _load(path: Path):
    return json.loads(Path(path).read_text(encoding="utf-8"))

_SCALARS = ("repository", "repository_uid", "language", "status", "conflict_blocks",
            "merges_inspected", "merges_replayed", "conflicting_merges", "merge_failures", "hunk_count")


def _artifact(root: Path, row: dict):
    p = row.get("artifact_path")
    if not p:
        return None
    path = root / p
    if not path.exists():
        return None
    # Read only small chunks and extract top-level scalar fields.  Raw merge,
    # conflict, hunk and provenance payloads are intentionally never loaded.
    patterns = {key: re.compile(rb'"' + key.encode() + rb'"\s*:\s*(?:"([^"]*)"|(-?\d+))') for key in _SCALARS}
    found = {}
    carry = b""
    with path.open("rb") as stream:
        while True:
            chunk = stream.read(1024 * 1024)
            if not chunk:
                break
            data = carry + chunk
            for key, pattern in patterns.items():
                if key not in found:
                    match = pattern.search(data)
                    if match:
                        found[key] = match.group(1).decode("utf-8", "replace") if match.group(1) is not None else int(match.group(2))
            if len(found) == len(patterns):
                break
            carry = data[-512:]
    return found


def _metrics(rows: list[dict], root: Path) -> dict:
    values = []
    for row in rows:
        a = _artifact(root, row)
        values.append((row["repository"], int((a or {}).get("conflict_blocks", 0) or 0)))
    nz = [v for _, v in values if v > 0]
    ordered = sorted(values, key=lambda x: (-x[1], x[0]))
    total = sum(v for _, v in values)
    def share(n): return sum(v for _, v in ordered[:n]) / total if total else 0.0
    return {"raw_cases": total, "repos_with_cases": sum(v > 0 for _, v in values),
            "repo_count": len(rows), "nonzero_rate": (sum(v > 0 for _, v in values) / len(rows) if rows else 0),
            "median_nonzero": statistics.median(nz) if nz else 0,
            "mean_nonzero": statistics.mean(nz) if nz else 0,
            "max_cases": max(nz) if nz else 0,
            "top1_share": share(1), "top5_share": share(5), "top10_share": share(10),
            "top20_share": share(20), "top10": ordered[:10], "values": values}


def _bootstrap(values: list[int], seed: int = 400, reps: int = 500):
    rng = random.Random(seed)
    if not values:
        return {}
    stats = {"nonzero_rate": [], "median_nonzero": [], "top10_share": []}
    n = len(values)
    for _ in range(reps):
        sample = [values[rng.randrange(n)] for _ in range(n)]
        nz = [v for v in sample if v > 0]
        total = sum(sample)
        stats["nonzero_rate"].append(len(nz) / n)
        stats["median_nonzero"].append(statistics.median(nz) if nz else 0)
        stats["top10_share"].append(sum(sorted(sample, reverse=True)[:10]) / total if total else 0)
    return {k: [statistics.quantiles(v, n=20)[0], statistics.quantiles(v, n=20)[-1]] for k, v in stats.items()}


def analyze(root: Path, target200_freeze: Path, target400_freeze: Path,
            selection100: Path, selection200: Path, selection400: Path) -> dict:
    root = Path(root)
    f200, f400 = _load(target200_freeze / "target_200_freeze.json"), _load(target400_freeze / "target_400_freeze.json")
    rows400 = f400["accounting"]
    by_uid = {r["repository_uid"]: r for r in rows400}
    selections = {n: _load(p)["repositories"] for n, p in ((100, selection100), (200, selection200), (400, selection400))}
    rows = {n: [by_uid[r["repository_uid"]] for r in selections[n]] for n in selections}
    metrics = {str(n): _metrics(rows[n], root) for n in rows}
    old_uids = {r["repository_uid"] for r in selections[200]}
    new_rows = [r for r in rows[400] if r["repository_uid"] not in old_uids]
    partitions = {}
    for part in sorted({r.get("partition_id") for r in rows[400]}):
        pr = [r for r in rows[400] if r.get("partition_id") == part]
        p200 = [r for r in rows[200] if r.get("partition_id") == part]
        def pstat(rr):
            m = _metrics(rr, root)
            m.update({"selected": len(rr), "replayable": sum(r.get("status") in VALID_REPLAY for r in rr),
                      "failure_rate": sum(r.get("status") not in VALID_REPLAY for r in rr) / len(rr) if rr else 0})
            return {k: v for k, v in m.items() if k != "values"}
        partitions[part] = {"200": pstat(p200), "400": pstat(pr)}
    return {"schema": "pact.mergebench-v2-target400-coverage/1", "bootstrap_seed": 400,
            "bootstrap_replicates": 500, "official_source_cases": 12331,
            "metrics": metrics, "new_201_400": _metrics(new_rows, root),
            "partitions": partitions,
            "bootstrap_400": _bootstrap([v for _, v in metrics["400"]["values"]]),
            "failure_sensitivity": {
                "complete_plus_partial": _metrics([r for r in rows[400] if r.get("status") in {"REPLAY_COMPLETE", "REPLAY_PARTIAL"}], root),
                "complete_only": _metrics([r for r in rows[400] if r.get("status") == "REPLAY_COMPLETE"], root)},
            "hash": hashlib.sha256(json.dumps(metrics, sort_keys=True).encode()).hexdigest()}


def write_repository_table(root: Path, target400_freeze: Path, selection100: Path,
                           selection200: Path, selection400: Path, output: Path) -> int:
    freeze = _load(Path(target400_freeze) / "target_400_freeze.json")
    memberships = {n: {r["repository_uid"] for r in _load(p)["repositories"]}
                   for n, p in ((100, selection100), (200, selection200), (400, selection400))}
    rows = freeze["accounting"]
    with Path(output).open("w", encoding="utf-8") as stream:
        for row in rows:
            a = _artifact(Path(root), row) or {}
            value = {"repository_uid": row["repository_uid"], "repository": row["repository"],
                     "partition": row.get("partition_id"), "language": (row.get("partition_id") or "").split("/", 1)[0],
                     "selected_100": row["repository_uid"] in memberships[100],
                     "selected_200": row["repository_uid"] in memberships[200],
                     "selected_400": row["repository_uid"] in memberships[400],
                     "terminal_status": row.get("status"), "raw_case_count": int(a.get("conflict_blocks", 0) or 0),
                     "candidate_count": int(a.get("merges_inspected", 0) or 0),
                     "merge_replayed_count": int(a.get("merges_replayed", 0) or 0),
                     "conflicting_merge_count": (int(a["conflicting_merges"]) if "conflicting_merges" in a else None),
                     "artifact_valid": bool(row.get("artifact_path") and a)}
            stream.write(json.dumps(value, ensure_ascii=False, sort_keys=True) + "\n")
    return len(rows)


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", type=Path, required=True); ap.add_argument("--target200-freeze", type=Path, required=True)
    ap.add_argument("--target400-freeze", type=Path, required=True); ap.add_argument("--selection100", type=Path, required=True)
    ap.add_argument("--selection200", type=Path, required=True); ap.add_argument("--selection400", type=Path, required=True)
    ap.add_argument("--output", type=Path, required=True)
    ap.add_argument("--table-output", type=Path)
    a = ap.parse_args()
    result = analyze(a.root, a.target200_freeze, a.target400_freeze, a.selection100, a.selection200, a.selection400)
    if a.table_output:
        write_repository_table(a.root, a.target400_freeze, a.selection100, a.selection200, a.selection400, a.table_output)
    a.output.parent.mkdir(parents=True, exist_ok=True)
    a.output.write_text(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(result["hash"])
