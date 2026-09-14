"""Memory-bounded cross-batch storage and provenance audit.

This module deliberately reads repository replay artifacts one at a time and
never treats positional selection order as repository identity.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import random
import statistics
from collections import Counter, defaultdict
from pathlib import Path
from typing import Iterable


ROOT = Path(__file__).resolve().parents[3]
PARTITIONS = (
    "c/test", "cpp/test", "csharp/test", "go/test", "javascript/test",
    "typescript/test", "java/train", "java/test", "php/test", "python/test",
    "ruby/test", "rust/test",
)
VALID = {"REPLAY_COMPLETE", "REPLAY_PARTIAL", "NO_MERGES_FOUND"}
SCALARS = ("conflict_blocks", "merges_inspected", "merges_replayed",
           "conflicting_merges", "hunk_count")


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def load(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def scalar_artifact(root: Path, row: dict) -> dict:
    """Extract only small top-level numeric fields from a replay artifact."""
    value = {key: 0 for key in SCALARS}
    raw = row.get("artifact_path")
    if not raw:
        return value
    payload_root = root.parent if root.name == "mergebench_v2" else root
    path = payload_root / raw
    if not path.exists():
        return value
    # Replay envelopes are JSON. Scan in bounded chunks so a large raw
    # conflict/resolved payload never occupies memory as a second copy.
    import re
    patterns = {key: re.compile(rb'"' + key.encode() + rb'"\s*:\s*(-?\d+)') for key in SCALARS}
    carry = b""
    found = set()
    scanned = 0
    with path.open("rb") as stream:
        while True:
            chunk = stream.read(1024 * 1024)
            if not chunk:
                break
            scanned += len(chunk)
            data = carry + chunk
            for key, pattern in patterns.items():
                if key not in found:
                    match = pattern.search(data)
                    if match:
                        value[key] = int(match.group(1))
                        found.add(key)
            carry = data[-512:]
            if len(found) == len(SCALARS) or scanned >= 4 * 1024 * 1024:
                break
    return value


def _selection(path: Path) -> list[dict]:
    return list(load(path).get("repositories", []))


def _accounting_from_result(path: Path) -> list[dict]:
    if not path.exists():
        return []
    return list(load(path).get("repositories", []))


def _accounting_from_freeze(path: Path, name: str) -> list[dict]:
    return list(load(path / name).get("accounting", [])) if (path / name).exists() else []


def _batch_layout(artifact_root: Path) -> dict[int, dict]:
    audits = artifact_root / "audits"
    return {
        20: {"selection": artifact_root / "manifests/selection_v1/target_020.json",
             "accounting": _accounting_from_result(audits / "production_target_020_windows_native_20260910/batch_result.json")},
        100: {"selection": artifact_root / "manifests/selection_v1/target_100.json",
              "accounting": _accounting_from_result(audits / "production_target_100_windows_native_20260910/batch_result.json")},
        200: {"selection": artifact_root / "manifests/selection_v1/target_200.json",
              "accounting": _accounting_from_freeze(audits / "production_target_200_windows_native_20260910/freeze", "target_200_freeze.json")},
        400: {"selection": artifact_root / "manifests/selection_v1/target_400.json",
              "accounting": _accounting_from_freeze(audits / "production_target_400_windows_native_20260911/freeze", "target_400_freeze.json")},
        800: {"selection": artifact_root / "manifests/selection_v1/target_800.json",
              "accounting": _accounting_from_freeze(audits / "production_target_800_windows_native_20260911/freeze", "target_800_freeze.json")},
    }


def compact_rows(artifact_root: Path, layout: dict[int, dict]) -> dict[int, list[dict]]:
    rows_by_target: dict[int, list[dict]] = {}
    for target, info in layout.items():
        compact = []
        for row in info["accounting"]:
            scalars = scalar_artifact(artifact_root, row)
            status = row.get("status") or row.get("terminal_status")
            compact.append({
                "repository_uid": row.get("repository_uid"),
                "repository": row.get("repository"),
                "partition": row.get("partition_id") or row.get("partition"),
                "terminal_status": status,
                "raw_case_count": scalars["conflict_blocks"],
                "candidate_count": scalars["merges_inspected"],
                "merge_replayed_count": scalars["merges_replayed"],
                "conflicting_merge_count": scalars["conflicting_merges"],
                "artifact_path": row.get("artifact_path"),
                "artifact_valid": bool(row.get("artifact_path") and
                                        ((artifact_root.parent if artifact_root.name == "mergebench_v2" else artifact_root) / row["artifact_path"]).exists()),
            })
        rows_by_target[target] = compact
    return rows_by_target


def _overlay_authoritative_summary(project_root: Path, rows_by_target: dict[int, list[dict]],
                                   selections: dict[int, list[dict]]) -> dict[int, list[dict]]:
    """Reuse the previously validated compact target400 table when present.

    It is the authoritative streaming extraction for the 400-row freeze and
    avoids reinterpreting large historical payloads during this audit.
    """
    summary_path = project_root / "artifact/mergebench_v2/audits/production_target_400_windows_native_20260911/target400_repository_summary.jsonl"
    if not summary_path.exists():
        return rows_by_target
    base = {}
    with summary_path.open(encoding="utf-8") as stream:
        for line in stream:
            row = json.loads(line)
            base[row["repository_uid"]] = {
                "repository_uid": row["repository_uid"], "repository": row["repository"],
                "partition": row.get("partition"), "terminal_status": row.get("terminal_status"),
                "raw_case_count": int(row.get("raw_case_count") or 0),
                "candidate_count": int(row.get("candidate_count") or 0),
                "merge_replayed_count": int(row.get("merge_replayed_count") or 0),
                "conflicting_merge_count": row.get("conflicting_merge_count"),
                "artifact_path": row.get("artifact_path"), "artifact_valid": bool(row.get("artifact_valid")),
            }
    for target in (20, 100, 200, 400, 800):
        replaced = []
        for row in rows_by_target[target]:
            if row["repository_uid"] in base:
                replaced.append(dict(base[row["repository_uid"]]))
            else:
                replaced.append(row)
        rows_by_target[target] = replaced
    return rows_by_target


def _stats(rows: Iterable[dict]) -> dict:
    rows = list(rows)
    values = sorted((r["raw_case_count"] for r in rows), reverse=True)
    nonzero = [x for x in values if x > 0]
    total = sum(values)
    def share(n): return (sum(values[:n]) / total) if total else 0.0
    return {
        "repositories": len(rows),
        "raw_cases": total,
        "repos_with_cases": len(nonzero),
        "repo_nonzero_rate": len(nonzero) / len(rows) if rows else 0.0,
        "median_cases_nonzero": statistics.median(nonzero) if nonzero else 0,
        "mean_cases_nonzero": statistics.mean(nonzero) if nonzero else 0.0,
        "max_cases": max(nonzero) if nonzero else 0,
        "top1_share": share(1), "top5_share": share(5),
        "top10_share": share(10), "top20_share": share(20),
        "status_counts": dict(Counter(r["terminal_status"] for r in rows)),
    }


def _bootstrap(rows: list[dict], seed: int = 800, reps: int = 500) -> dict:
    rng = random.Random(seed)
    if not rows:
        return {}
    samples = defaultdict(list)
    n = len(rows)
    for _ in range(reps):
        values = [rows[rng.randrange(n)]["raw_case_count"] for _ in range(n)]
        nz = [v for v in values if v > 0]
        total = sum(values)
        samples["repo_nonzero_rate"].append(len(nz) / n)
        samples["median_cases_nonzero"].append(statistics.median(nz) if nz else 0)
        samples["mean_cases_nonzero"].append(statistics.mean(nz) if nz else 0)
        samples["top10_share"].append(sum(sorted(values, reverse=True)[:10]) / total if total else 0)
    result = {}
    for key, vals in samples.items():
        vals.sort()
        result[key] = {"p2_5": vals[max(0, int(len(vals) * .025) - 1)],
                       "p97_5": vals[min(len(vals) - 1, int(len(vals) * .975))]}
    return result


def coverage(artifact_root: Path, rows_by_target: dict[int, list[dict]], selections: dict[int, list[dict]]) -> dict:
    by_target = {n: {r["repository_uid"]: r for r in rows_by_target.get(n, [])} for n in rows_by_target}
    metrics = {}
    for n in (100, 200, 400, 800):
        rows = [by_target[800][r["repository_uid"]] for r in selections[n]
                if r["repository_uid"] in by_target[800]]
        metrics[str(n)] = _stats(rows)
    s400 = {r["repository_uid"] for r in selections[400]}
    new800 = [r for r in rows_by_target[800] if r["repository_uid"] not in s400]
    partitions = {}
    for partition in PARTITIONS:
        partitions[partition] = {}
        for n in (400, 800):
            selected = {r["repository_uid"] for r in selections[n]}
            partitions[partition][str(n)] = _stats([r for r in rows_by_target[800]
                if r["repository_uid"] in selected and r["partition"] == partition])
    complete_only = [r for r in rows_by_target[800] if r["terminal_status"] == "REPLAY_COMPLETE"]
    usable = [r for r in rows_by_target[800] if r["terminal_status"] in VALID]
    return {
        "schema": "pact.mergebench-v2-cross-batch-coverage/1",
        "metrics": metrics,
        "new_201_400": _stats([r for r in rows_by_target[400]
                                if r["repository_uid"] not in {x["repository_uid"] for x in selections[200]}]),
        "new_401_800": _stats(new800),
        "partitions": partitions,
        "bootstrap_800": _bootstrap(rows_by_target[800]),
        "failure_sensitivity_800": {"complete_plus_partial": _stats(usable),
                                     "complete_only": _stats(complete_only)},
        "top20_800": sorted(((r["repository"], r["raw_case_count"]) for r in rows_by_target[800]),
                             key=lambda x: (-x[1], x[0]))[:20],
    }


def _walk_size(path: Path) -> int:
    if path.is_file():
        return path.stat().st_size
    total = 0
    try:
        for entry in os.scandir(path):
            try:
                total += entry.stat(follow_symlinks=False).st_size if entry.is_file(follow_symlinks=False) else _walk_size(Path(entry.path))
            except OSError:
                pass
    except OSError:
        pass
    return total


def inventory(artifact_root: Path, runtime_root: Path, references: dict[str, set[str]]) -> list[dict]:
    rows = []
    roots = [("artifact", artifact_root), ("runtime", runtime_root)]
    for kind, root in roots:
        if not root.exists():
            continue
        entries = []
        if kind == "runtime":
            entries = list(root.iterdir())
        else:
            # Audit metadata and report files down to a bounded depth. Replay
            # repository payloads are represented by the compact table above;
            # enumerating every nested raw file here adds little audit value.
            seen = set()
            for current, dirs, files in os.walk(root):
                current_path = Path(current)
                depth = len(current_path.relative_to(root).parts)
                if depth > 4:
                    dirs[:] = []
                    continue
                for name in files:
                    p = current_path / name
                    if str(p) not in seen:
                        entries.append(p); seen.add(str(p))
                if depth < 4:
                    for name in dirs:
                        p = current_path / name
                        if str(p) not in seen:
                            entries.append(p); seen.add(str(p))
        for entry in entries:
            # Runtime Git/worktree trees can contain millions of files. Their
            # top-level directory identity is sufficient for this audit; do
            # not recursively enumerate or hash them.
            is_file = entry.is_file()
            size = entry.stat().st_size if is_file else None
            digest = sha256_file(entry) if is_file and size is not None and size <= 128 * 1024 * 1024 else None
            text = str(entry).replace("\\", "/")
            referenced = {name: text in paths for name, paths in references.items()}
            if kind == "runtime":
                artifact_type = "runtime_directory" if entry.is_dir() else "runtime_file"
                classification = "REBUILDABLE_CACHE" if entry.name.lower() in {"git", "worktrees"} else "QUARANTINE_UNCERTAIN"
            else:
                artifact_type = "artifact_directory" if entry.is_dir() else "artifact_file"
                classification = "PUBLISH_AZURE" if any(x in text for x in ("freeze", "selection", "batch_result", "coverage", "repository_summary", "replay/repositories")) else "QUARANTINE_UNCERTAIN"
            rows.append({"batch": None, "path": text, "artifact_type": artifact_type,
                         "size_bytes": size, "sha256": digest, **referenced,
                         "current_runtime_required": kind == "runtime",
                         "authoritative": classification == "PUBLISH_AZURE",
                         "rebuildable": classification == "REBUILDABLE_CACHE",
                         "quarantined": classification == "QUARANTINE_UNCERTAIN",
                         "cleanup_class": classification,
                         "cleanup_reason": "top-level inventory; inspect descendants before action"})
    return rows


def build_reports(project_root: Path, output_dir: Path) -> dict:
    artifact_root = project_root / "artifact/mergebench_v2"
    runtime_root = Path(r"F:\PACT_RUNTIME\mergebench")
    layout = _batch_layout(artifact_root)
    selections = {n: _selection(info["selection"]) for n, info in layout.items()}
    rows_by_target = compact_rows(artifact_root, layout)
    rows_by_target = _overlay_authoritative_summary(project_root, rows_by_target, selections)
    membership = {n: {r["repository_uid"] for r in rows} for n, rows in selections.items()}
    nesting = {f"{a}_in_{b}": membership[a] <= membership[b] for a, b in ((20,100),(100,200),(200,400),(400,800))}
    set_diffs = {f"new_{b}": sorted(membership[b] - membership[a]) for a, b in ((20,100),(100,200),(200,400),(400,800))}
    coverage_report = coverage(artifact_root, rows_by_target, selections)
    compact_path = output_dir / "cross_batch_repository_summary.jsonl"
    with compact_path.open("w", encoding="utf-8") as stream:
        for target in sorted(rows_by_target):
            for row in rows_by_target[target]:
                stream.write(json.dumps({"batch": target, **row}, sort_keys=True) + "\n")
    refs = {f"referenced_by_target{n}": {str(info["selection"])} for n, info in layout.items()}
    inv = inventory(artifact_root, runtime_root, refs)
    inv_path = output_dir / "cross_batch_storage_inventory.jsonl"
    with inv_path.open("w", encoding="utf-8") as stream:
        for row in inv:
            stream.write(json.dumps(row, sort_keys=True) + "\n")
    hash_groups = defaultdict(list)
    for row in inv:
        if row.get("sha256"):
            hash_groups[row["sha256"]].append(row)
    duplicates = [{"sha256": digest, "paths": [r["path"] for r in rows],
                   "duplicate_bytes": sum(r["size_bytes"] for r in rows[1:])}
                  for digest, rows in hash_groups.items() if len(rows) > 1]
    duplicate_path = output_dir / "cross_batch_duplicates.json"
    duplicate_path.write_text(json.dumps({"schema": "pact.mergebench-v2-duplicates/1", "groups": duplicates,
                                           "duplicate_physical_bytes": sum(x["duplicate_bytes"] for x in duplicates)},
                                          indent=2, sort_keys=True) + "\n", encoding="utf-8")
    publish = []
    for row in inv:
        if row["cleanup_class"] != "PUBLISH_AZURE":
            continue
        path = Path(row["path"])
        if path.is_file():
            publish.append({"local_path": row["path"], "logical_remote_path": "pact-data/mergebench/" + path.name,
                            "size_bytes": row["size_bytes"], "sha256": row["sha256"], "dependencies": []})
    (output_dir / "azure_publish_manifest.json").write_text(json.dumps({"schema": "pact.mergebench-v2-azure-publish-plan/1",
        "upload_performed": False, "objects": publish}, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    cleanup = {"schema": "pact.mergebench-v2-cleanup-plan/1", "executed": False,
               "delete_invariant": "remote_object_exists AND remote_sha256 == local_sha256 AND authoritative_manifest_references_object AND publish_status == VERIFIED",
               "ordered_actions": ["publish authoritative immutable artifacts", "verify remote checksums", "mark VERIFIED", "delete only verified remote copies", "remove proven runtime garbage"],
               "uncertain_paths_remain": True}
    (output_dir / "cross_batch_cleanup_plan.json").write_text(json.dumps(cleanup, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    summary = {"schema": "pact.mergebench-v2-cross-batch-audit/1", "targets": {},
               "nesting": nesting, "set_difference_counts": {k: len(v) for k, v in set_diffs.items()},
               "set_differences": set_diffs, "coverage": coverage_report,
               "inventory_rows": len(inv), "duplicate_artifact_count": len(duplicates),
               "duplicate_physical_bytes": sum(x["duplicate_bytes"] for x in duplicates),
               "target800_freeze": str(artifact_root / "audits/production_target_800_windows_native_20260911/freeze/target_800_freeze.json"),
               "upload_performed": False}
    for n, info in layout.items():
        freeze = artifact_root / f"audits/production_target_{n}_windows_native_20260910/freeze/target_{n}_freeze.json"
        if n == 400:
            freeze = artifact_root / "audits/production_target_400_windows_native_20260911/freeze/target_400_freeze.json"
        if n == 800:
            freeze = artifact_root / "audits/production_target_800_windows_native_20260911/freeze/target_800_freeze.json"
        rows = rows_by_target[n]
        selection = selections[n]
        summary["targets"][str(n)] = {"selection_rows": len(selection), "selection_unique_uids": len({r["repository_uid"] for r in selection}),
            "accounting_rows": len(rows), "accounting_unique_uids": len({r["repository_uid"] for r in rows}),
            "missing_uids": len({r["repository_uid"] for r in selection} - {r["repository_uid"] for r in rows}),
            "extra_uids": len({r["repository_uid"] for r in rows} - {r["repository_uid"] for r in selection}),
            "duplicate_primary_uids": len(rows) - len({r["repository_uid"] for r in rows}),
            "replay_artifacts": sum(r["artifact_valid"] for r in rows),
            "status_counts": dict(Counter(r["terminal_status"] for r in rows)),
            "raw_cases": _stats(rows)["raw_cases"],
            "freeze_status": "FROZEN" if freeze.exists() else "NOT_FROZEN_HISTORICALLY" if n in (20,100) else "MISSING",
            "freeze_hash": sha256_file(freeze) if freeze.exists() else None,
            "accounting_valid": len(selection) == len({r["repository_uid"] for r in selection}) == len(rows) == len({r["repository_uid"] for r in rows}) and not ({r["repository_uid"] for r in selection} - {r["repository_uid"] for r in rows})}
    (output_dir / "cross_batch_audit_summary.json").write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return summary


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--project-root", type=Path, default=ROOT.parents[1])
    ap.add_argument("--output-dir", type=Path, required=True)
    args = ap.parse_args()
    args.output_dir.mkdir(parents=True, exist_ok=True)
    result = build_reports(args.project_root.resolve(), args.output_dir.resolve())
    print(json.dumps({"targets": result["targets"], "nesting": result["nesting"],
                      "inventory_rows": result["inventory_rows"],
                      "duplicate_artifact_count": result["duplicate_artifact_count"]}, sort_keys=True))


if __name__ == "__main__":
    main()
