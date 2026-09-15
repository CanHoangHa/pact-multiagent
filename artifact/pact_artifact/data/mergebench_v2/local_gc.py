"""Conservative local garbage-collection audit and execution.

Only explicitly classified, unreferenced pilot worktrees are deletable here.
Authoritative artifacts and reusable Git repositories are never candidates.
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import shutil
from datetime import datetime, timezone
from pathlib import Path


def size(path: Path) -> int:
    if path.is_file():
        return path.stat().st_size
    total = 0
    for current, _, files in os.walk(path):
        for name in files:
            try:
                total += (Path(current) / name).stat().st_size
            except OSError:
                pass
    return total


def cache_audit(project: Path, out: Path) -> list[dict]:
    cache = project / "artifact/mergebench_v2/cache"
    rows = []
    classes = {
        "git": ("Git repository/object cache", True, "history/co-change, AST, test and provenance enrichment", "HIGH", "KEEP"),
        "worktrees": ("historical pilot worktrees", False, "none in current target freezes; can be recloned", "LOW", "DELETE"),
        "parser": ("parser cache", False, "downstream parser rerun", "LOW", "DELETE_IF_SPACE_NEEDED"),
        "build": ("build cache", False, "downstream build/test rerun", "LOW", "DELETE_IF_SPACE_NEEDED"),
    }
    for name, (kind, referenced, future, cost, decision) in classes.items():
        root = cache / name
        if not root.exists():
            continue
        children = list(root.iterdir())
        if name == "worktrees":
            children = [p for p in children if p.name != ".gitkeep"]
        if not children:
            children = [root]
        for path in children:
            is_pilot = name == "worktrees" and path.name != ".gitkeep"
            rows.append({"path": str(path.resolve()), "size_bytes": size(path), "cache_type": kind,
                         "referenced_by": "none/current freezes" if not referenced else "runtime/cache consumers",
                         "future_reuse_phase": future, "rebuild_cost": cost,
                         "rebuildability": "deterministic" if not referenced else "rebuildable but network-dependent",
                         "decision": decision if is_pilot else ("KEEP" if referenced else decision),
                         "reason": "unreferenced historical pilot worktree" if is_pilot else "reusable cache or empty placeholder"})
    out.mkdir(parents=True, exist_ok=True)
    (out / "cache_reuse_audit.json").write_text(json.dumps({"schema": "pact.mergebench-v2-cache-reuse/1", "rows": rows}, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    with (out / "cache_reuse_audit.csv").open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]) if rows else ["path"])
        writer.writeheader(); writer.writerows(rows)
    return rows


def hygiene_audit(project: Path, out: Path) -> None:
    report = {
        "schema": "pact.mergebench-v2-repository-hygiene/1",
        "test_files_kept": "all current regression/functional/history tests; no source test deletion proven safe",
        "temporary_test_files_removed": [], "duplicate_tests_removed": [], "generated_test_output_removed": [],
        "docs_deleted": [], "source_repair_files_deleted": [], "source_repair_files_archived": [],
        "reason": "research docs, repair scripts and untracked working-tree files remain uncertain/valuable; no deletion",
    }
    (out / "repository_hygiene_audit.json").write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def execute(rows: list[dict], out: Path) -> list[dict]:
    deleted = []
    for row in rows:
        if row.get("decision") != "DELETE":
            continue
        path = Path(row["path"]).resolve()
        allowed_root = (path.parents[1] if path.parent.name == "worktrees" else None)
        worktree_root = Path(row["path"]).resolve().parent
        if worktree_root.name != "worktrees" or "mergebench_v2" not in str(worktree_root):
            continue
        if not path.exists() or path.name == ".gitkeep":
            continue
        bytes_before = int(row["size_bytes"])
        shutil.rmtree(path)
        if path.exists():
            raise RuntimeError(f"deletion verification failed: {path}")
        deleted.append({"path": str(path), "classification": "SAFE_TO_DELETE_NOW",
                        "reason": row["reason"], "size_bytes": bytes_before,
                        "authoritative_equivalent": None,
                        "deleted_at": datetime.now(timezone.utc).isoformat()})
    (out / "cross_batch_deleted_paths.json").write_text(json.dumps({"schema": "pact.mergebench-v2-deleted-paths/1", "deleted": deleted}, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return deleted


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--project-root", type=Path, required=True)
    ap.add_argument("--output-dir", type=Path, required=True)
    ap.add_argument("--execute", action="store_true")
    args = ap.parse_args()
    rows = cache_audit(args.project_root.resolve(), args.output_dir.resolve())
    hygiene_audit(args.project_root.resolve(), args.output_dir.resolve())
    deleted = execute(rows, args.output_dir.resolve()) if args.execute else []
    print(json.dumps({"cache_rows": len(rows), "cache_keep_bytes": sum(r["size_bytes"] for r in rows if r["decision"] == "KEEP"),
                      "cache_delete_bytes": sum(r["size_bytes"] for r in rows if r["decision"] == "DELETE"),
                      "deleted": deleted}, sort_keys=True))


if __name__ == "__main__":
    main()
