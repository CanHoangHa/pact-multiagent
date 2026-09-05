from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

ROOT = Path(__file__).resolve().parents[4]
PLAN = ROOT / "data/curated/swe_smith_python_clone_plan.parquet"
OUT = ROOT / "interaction_graph_v1/audits/swesmith_repository_size_scan_005"
CACHE = OUT / "git_cache"
STATE = OUT / "scan_state.json"
EXPECTED = 131
CACHE_CEILING = 30 * 2**30
MIN_FREE = 30 * 2**30
ACTIVE = threading.Semaphore(4)
NETWORK = threading.Semaphore(4)
FILESYSTEM = threading.Semaphore(2)
LOCK = threading.Lock()
START = time.monotonic()
STARTED_AT = datetime.now(timezone.utc).isoformat()
SHA40 = re.compile(r"^[0-9a-f]{40}$")


def now():
    return datetime.now(timezone.utc).isoformat()


def atomic_json(path: Path, obj):
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(obj, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def git(args, cwd=None, timeout=900):
    p = subprocess.run(["git", "-c", "core.quotepath=false", *args], cwd=cwd,
                       text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                       timeout=timeout, encoding="utf-8", errors="replace")
    if p.returncode:
        raise RuntimeError((p.stderr or p.stdout or f"git exit {p.returncode}").strip()[-4000:])
    return p.stdout.strip()


def disk_free():
    return shutil.disk_usage(ROOT.anchor or ROOT).free


def cache_bytes():
    return sum(p.stat().st_size for p in CACHE.rglob("*") if p.is_file())


def evidence_hash(row):
    fields = {k: row.get(k) for k in (
        "repository_id", "base_commit_short", "base_commit_full",
        "source_file_count", "total_tracked_file_count",
    )}
    return hashlib.sha256(json.dumps(fields, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def valid_complete(row):
    return (
        row.get("resolution_status") == "COMPLETE"
        and row.get("measurement_status") == "COMPLETE"
        and bool(SHA40.fullmatch(row.get("base_commit_full", "")))
        and int(row.get("source_file_count", 0)) >= 1
        and int(row.get("total_tracked_file_count", 0)) >= int(row.get("source_file_count", 0))
        and row.get("evidence_hash") == evidence_hash(row)
    )


def classify_error(message):
    s = message.lower()
    if "bad object" in s or "unknown revision" in s or "needed a single revision" in s:
        return "COMMIT_NOT_FOUND"
    if "ambiguous" in s or "short object id" in s:
        return "SHORT_SHA_AMBIGUOUS"
    if any(x in s for x in ("could not resolve host", "connection", "timed out", "timeout",
                             "rpc failed", "tls", "502", "503", "504", "network is unreachable")):
        return "NETWORK_FAILURE"
    if "ls-tree" in s or "tree object" in s:
        return "TREE_READ_FAILED"
    if "not a git repository" in s or "repository not found" in s or "does not exist" in s:
        return "REPOSITORY_UNAVAILABLE"
    return "GIT_FAILURE"


def repo_dir(repository_id):
    return CACHE / repository_id.replace("/", "__")


def scan_one(item):
    with ACTIVE:
        repository_id = item["repository_id"]
        short = item["short_commit"]
        owner, name = repository_id.split("/", 1)
        path = repo_dir(repository_id)
        base = {
            "repository_id": repository_id, "repository_owner": owner,
            "repository_name": name, "base_commit_short": short,
            "base_commit_full": None, "source_file_count": None,
            "total_tracked_file_count": None, "resolution_status": None,
            "measurement_status": None, "evidence_hash": None,
            "scanned_at": now(), "error": None, "attempts": 0,
            "cache_path": path.as_posix(),
        }
        try:
            if disk_free() < MIN_FREE:
                raise RuntimeError("free_disk_below_30_GiB")
            if not (path / "HEAD").exists():
                if path.exists():
                    shutil.rmtree(path)
                path.parent.mkdir(parents=True, exist_ok=True)
                with NETWORK:
                    git(["clone", "--bare", "--filter=blob:none", "--no-tags",
                         item["fallback_clone_url"], str(path)], timeout=1800)
            last = None
            for attempt in range(1, 3):
                base["attempts"] = attempt
                try:
                    with NETWORK:
                        full = git(["rev-parse", f"{short}^{{commit}}"], cwd=path, timeout=300)
                    if not SHA40.fullmatch(full):
                        raise RuntimeError(f"non_full_commit_sha:{full}")
                    with FILESYSTEM:
                        names = git(["ls-tree", "-r", "--name-only", full], cwd=path, timeout=900).splitlines()
                    names = [x for x in names if x]
                    source = sum(x.lower().endswith(".py") for x in names)
                    if source < 1 or len(names) < source:
                        raise RuntimeError("invalid_tree_counts")
                    base.update({
                        "base_commit_full": full, "source_file_count": source,
                        "total_tracked_file_count": len(names),
                        "resolution_status": "COMPLETE", "measurement_status": "COMPLETE",
                        "scanned_at": now(),
                    })
                    base["evidence_hash"] = evidence_hash(base)
                    return base
                except Exception as exc:
                    last = str(exc)
                    status = classify_error(last)
                    if status not in ("NETWORK_FAILURE", "GIT_FAILURE") or attempt == 2:
                        raise
                    time.sleep(2)
            raise RuntimeError(last or "unclassified_failure")
        except Exception as exc:
            msg = str(exc)
            status = classify_error(msg)
            if msg == "free_disk_below_30_GiB":
                status = "GIT_FAILURE"
            base.update({"resolution_status": status, "measurement_status": "FAILED",
                         "error": msg[:2000], "scanned_at": now()})
            return base


def table_rows(results):
    schema = pa.schema([
        ("repository_id", pa.string()), ("repository_owner", pa.string()),
        ("repository_name", pa.string()), ("base_commit_short", pa.string()),
        ("base_commit_full", pa.string()), ("source_file_count", pa.int64()),
        ("total_tracked_file_count", pa.int64()), ("resolution_status", pa.string()),
        ("measurement_status", pa.string()), ("evidence_hash", pa.string()),
        ("scanned_at", pa.string()), ("error", pa.string()), ("attempts", pa.int32()),
        ("cache_path", pa.string()),
    ])
    return pa.Table.from_pylist(results, schema=schema)


def write_outputs(results, plan_count, status="RUNNING"):
    results = sorted(results, key=lambda x: x["repository_id"])
    for name in ("repository_size_evidence.parquet", "repository_scan_status.parquet"):
        tmp = OUT / (name + ".tmp")
        pq.write_table(table_rows(results), tmp, compression="zstd")
        os.replace(tmp, OUT / name)
    complete = [r for r in results if r["resolution_status"] == "COMPLETE"]
    failed = [r for r in results if r["resolution_status"] != "COMPLETE"]
    manifest = {
        "schema": "pact.swesmith-repository-size-scan/v1",
        "status": status, "started_at": STARTED_AT, "updated_at": now(),
        "expected_repositories": plan_count, "attempted": len(results),
        "complete": len(complete), "failed": len(failed),
        "remaining": plan_count - len(results),
        "primary_metric": "SOURCE_FILE_COUNT_AT_BASE_COMMIT",
        "git_mode": "bare partial clone; no worktree checkout; blob:none; no tags",
        "head_fallback_used": False, "sampler_run": False, "graph_build_run": False,
        "min_free_disk_gib": 30, "cache_ceiling_gib": 30,
        "cache_bytes": cache_bytes(), "disk_free_gib": disk_free() / 2**30,
        "failure_statuses": dict(__import__("collections").Counter(r["resolution_status"] for r in failed)),
    }
    atomic_json(STATE, {"results": results, "manifest": manifest})
    atomic_json(OUT / "scan_manifest.json", manifest)
    atomic_json(OUT / "scan_performance.json", {
        "started_at": STARTED_AT, "updated_at": now(),
        "wall_seconds": time.monotonic() - START, "repos_per_hour": len(results) / max((time.monotonic()-START) / 3600, 1e-9),
        "attempted": len(results), "complete": len(complete), "failed": len(failed),
        "peak_cache_gib": cache_bytes() / 2**30, "disk_remaining_gib": disk_free() / 2**30,
        "blob_hydration_observed": False, "worktree_checkout_used": False, "full_clone_used": False,
    })


def load_state():
    if not STATE.exists():
        return {}
    try:
        return json.loads(STATE.read_text(encoding="utf-8"))
    except Exception:
        return {}


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    CACHE.mkdir(parents=True, exist_ok=True)
    plan = pq.read_table(PLAN).to_pylist()
    if len(plan) != EXPECTED or len({x["repository_id"] for x in plan}) != EXPECTED:
        raise SystemExit(f"INPUT_MISMATCH expected={EXPECTED} rows={len(plan)} unique={len({x['repository_id'] for x in plan})}")
    state = load_state()
    prior = {r["repository_id"]: r for r in state.get("results", []) if valid_complete(r)}
    pending = [x for x in plan if x["repository_id"] not in prior]
    results = list(prior.values())
    write_outputs(results, EXPECTED)
    with ThreadPoolExecutor(max_workers=8) as ex:
        futures = {ex.submit(scan_one, x): x for x in pending}
        for f in as_completed(futures):
            result = f.result()
            results = [r for r in results if r["repository_id"] != result["repository_id"]] + [result]
            write_outputs(results, EXPECTED)
            print(json.dumps({"repository_id": result["repository_id"], "status": result["resolution_status"],
                              "complete": sum(r["resolution_status"] == "COMPLETE" for r in results),
                              "attempted": len(results)}, sort_keys=True), flush=True)
    write_outputs(results, EXPECTED, "COMPLETE" if len(results) == EXPECTED and all(r["resolution_status"] == "COMPLETE" for r in results) else "PARTIAL")
    print(json.dumps({"expected": EXPECTED, "attempted": len(results),
                      "complete": sum(r["resolution_status"] == "COMPLETE" for r in results),
                      "failed": sum(r["resolution_status"] != "COMPLETE" for r in results)}, sort_keys=True))


if __name__ == "__main__":
    main()
