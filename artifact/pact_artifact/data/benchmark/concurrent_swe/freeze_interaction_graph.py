"""Audit existing COCHANGE evidence and certify G by reference without rewriting it."""

from __future__ import annotations

import argparse
import hashlib
import itertools
import json
import math
import subprocess
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .workload_revision.core import read_rows, sha256


WEIGHT_STATUS = "FROZEN_COCHANGE_JACCARD_V1"
REQUIRED_GATES = (
    "source_checksums", "resource_scope", "git_history_rederivation",
    "complete_edge_coverage", "row_level_temporal", "confirmatory_g_binding",
    "protected_bytes_unchanged",
)


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


def _timestamp(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(timezone.utc)


def _utc(value: str) -> str:
    return _timestamp(value).isoformat().replace("+00:00", "Z")


def audit_graph_rows(edges, resources, scope, histories) -> dict[str, Any]:
    """Reconstruct every edge and marginal from independently supplied Git history."""

    expected_resources = {(repo, name) for repo, names in scope.items() for name in names}
    actual_resources = {(row["repository_id"], row["resource"]) for row in resources}
    _require(actual_resources == expected_resources and len(resources) == len(actual_resources),
             "resource inventory differs from workload scope or contains duplicates")
    for row in resources:
        name = row["resource"]
        _require(isinstance(name, str) and name and "\\" not in name,
                 "non-canonical resource path")
        _require(row["resource_id"] == f"{row['repository_id']}::{name}",
                 "resource identity mismatch")
    _require(set(histories) == set(scope), "Git history repository coverage differs")

    expected = {}
    repository_rows = []
    for repo, history in sorted(histories.items()):
        commits = history["commits"]
        commit_ids = [item["commit"] for item in commits]
        _require(len(commit_ids) == len(set(commit_ids)), f"duplicate Git commit in {repo}")
        _require(set(commit_ids) == history["ancestors"],
                 f"Git events differ from independent ancestor enumeration: {repo}")
        _require(history["base_commit_full"] in history["ancestors"], "base commit absent")
        file_commits = defaultdict(set)
        pair_commits = defaultdict(list)
        cutoff = _timestamp(history["cutoff_timestamp_utc"])
        for commit in commits:
            files = sorted(set(commit["files"]) & scope[repo])
            for name in files:
                file_commits[name].add(commit["commit"])
            for pair in itertools.combinations(files, 2):
                pair_commits[pair].append(commit)
        anomaly_count = 0
        for (left, right), evidence in sorted(pair_commits.items()):
            joint = {item["commit"] for item in evidence}
            union = file_commits[left] | file_commits[right]
            earliest = min(evidence, key=lambda item: _timestamp(item["timestamp"]))
            # The source policy uses the last encountered commit when timestamps tie.
            latest = max(enumerate(evidence),
                         key=lambda pair: (_timestamp(pair[1]["timestamp"]), pair[0]))[1]
            ordinary = sum(len(item["parents"]) <= 1 for item in evidence)
            anomalies = sum(_timestamp(item["timestamp"]) > cutoff for item in evidence)
            anomaly_count += anomalies
            weight = len(joint) / len(union)
            expected[(repo, left, right)] = {
                "repository_id": repo, "resource_a": left, "resource_b": right,
                "base_commit_full": history["base_commit_full"],
                "population_hash": history["population_hash"],
                "ordinary_joint_commit_count": ordinary,
                "merge_joint_commit_count": len(evidence) - ordinary,
                "joint_commit_count": len(joint),
                "file_a_commit_count": len(file_commits[left]),
                "file_b_commit_count": len(file_commits[right]),
                "union_commit_count": len(union), "cochange_jaccard": weight,
                "weight_candidate": weight, "weight_status": WEIGHT_STATUS,
                "evidence_type": "COCHANGE", "evidence_commit_count": len(joint),
                "earliest_evidence_timestamp_utc": _utc(earliest["timestamp"]),
                "latest_evidence_timestamp_utc": _utc(latest["timestamp"]),
                "latest_evidence_commit": latest["commit"],
                "cutoff_commit": history["base_commit_full"],
                "cutoff_timestamp_utc": _utc(history["cutoff_timestamp_utc"]),
                "future_evidence_count": 0, "timestamp_after_cutoff_count": anomalies,
                "evidence_commits": sorted(joint),
            }
        repository_rows.append({
            "repository_id": repo, "base_commit_full": history["base_commit_full"],
            "ancestor_commits": len(commits), "resources": len(scope[repo]),
            "edges": len(pair_commits), "timestamp_anomaly_events": anomaly_count,
            "ancestor_set_sha256": hashlib.sha256(
                ("\n".join(sorted(history["ancestors"])) + "\n").encode()).hexdigest(),
        })

    keys = [(row["repository_id"], row["resource_a"], row["resource_b"]) for row in edges]
    _require(len(keys) == len(set(keys)), "duplicate COCHANGE edges")
    _require(set(keys) == set(expected),
             f"edge coverage differs: missing={len(set(expected) - set(keys))}, "
             f"extra={len(set(keys) - set(expected))}")
    for row, key in zip(edges, keys, strict=True):
        for field, value in expected[key].items():
            actual = row.get(field)
            if isinstance(value, float):
                valid = (not isinstance(actual, bool) and isinstance(actual, (int, float))
                         and math.isfinite(actual) and math.isclose(actual, value,
                                                                   rel_tol=1e-12, abs_tol=1e-12))
            elif isinstance(value, int):
                valid = type(actual) is int and actual == value
            else:
                valid = actual == value
            _require(valid, f"{key}: {field} differs from independently reconstructed evidence")
    return {
        "edges": len(edges), "resources": len(resources), "repositories": len(scope),
        "future_ancestry_events": 0,
        "timestamp_anomaly_events": sum(row["timestamp_anomaly_events"] for row in repository_rows),
        "repository_audit": repository_rows,
    }


def _git(cache: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "--no-replace-objects", "-c", "core.quotepath=false",
         "--git-dir", str(cache), *args], check=True, capture_output=True,
        text=True, encoding="utf-8", timeout=180,
    ).stdout.rstrip("\r\n")


def read_git_history(cache: Path, base: str, population_hash: str, scope: set[str]):
    """Enumerate ancestry separately from the commit/file evidence stream."""

    _require(_git(cache, "rev-parse", "--is-shallow-repository") == "false",
             f"shallow Git history is not certifiable: {cache}")
    _require(_git(cache, "rev-parse", base + "^{commit}") == base, "base is not a full commit")
    ancestors = set(_git(cache, "rev-list", base).splitlines())
    text = _git(cache, "log", "--root", "--no-renames", "--name-only",
                "--format=%x1e%H%x09%cI%x09%P", base)
    commits = []
    for record in text.split("\x1e"):
        if not record.strip():
            continue
        lines = record.strip("\r\n").splitlines()
        commit, timestamp, parents = lines[0].split("\t", 2)
        commits.append({"commit": commit, "timestamp": _utc(timestamp),
                        "parents": parents.split(),
                        "files": sorted({line for line in lines[1:] if line} & scope)})
    return {"base_commit_full": base, "population_hash": population_hash,
            "cutoff_timestamp_utc": _utc(_git(cache, "show", "-s", "--format=%cI", base)),
            "ancestors": ancestors, "commits": commits}


def snapshot(paths: list[Path], root: Path) -> dict[str, Any]:
    """Record raw-byte identities, including complete protected release trees."""

    output = {}
    for path in sorted(set(paths)):
        _require(path.exists(), f"protected input missing: {path}")
        label = path.relative_to(root).as_posix()
        if path.is_file():
            output[label] = {"sha256": sha256(path), "bytes": path.stat().st_size}
        else:
            files = sorted(item for item in path.rglob("*") if item.is_file())
            entries = [(item.relative_to(path).as_posix(), sha256(item)) for item in files]
            digest = hashlib.sha256(json.dumps(entries, separators=(",", ":")).encode()).hexdigest()
            output[label] = {"tree_sha256": digest, "files": len(files),
                             "bytes": sum(item.stat().st_size for item in files)}
    return output


def _create_json(path: Path, value: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8", newline="\n") as stream:
        json.dump(value, stream, sort_keys=True, indent=2, allow_nan=False)
        stream.write("\n")


def publish_freeze(report: dict[str, Any], destination: Path) -> dict[str, Any]:
    _require(report.get("status") == "PASS", "a failed audit cannot certify G")
    _require(all(report.get("gates", {}).get(gate) == "PASS" for gate in REQUIRED_GATES),
             "official G freeze requires every closure gate")
    _require(report.get("execution_status") == "NOT_RUN", "G freeze cannot enable execution")
    lock = {
        "schema": "pact.interaction-graph-official-freeze/v1",
        "release_id": destination.parent.name, "status": "PASS",
        "evidence_class": "confirmatory", "artifact_role": "interaction_graph_input",
        "freeze_status": "FROZEN", "execution_status": "NOT_RUN",
        "promotion_mode": "by_reference_existing_bytes",
        "authority": "User request, 2026-09-16: promote the existing COCHANGE-only G",
        "scope": "G=COCHANGE-only; existing workload; no performance evidence",
        "policy": {"distinct_resource_weight": "cochange_jaccard",
                   "default_collision": 1.0, "absent_pair_weight": 0.0,
                   "threshold": None, "normalization": None, "truncation": None,
                   "temporal": "reachable from pinned base, including base; timestamps are audit metadata"},
        "graph": report["graph"], "validation": report["validation_artifact"],
        "confirmatory_binding": report["confirmatory_binding"],
        "counts": report["counts"], "gates": report["gates"],
        "protected_artifacts": report["protected_artifacts"],
        "construction_provenance": report["construction_provenance"],
        "historical_report_metadata": "candidate, preserved unchanged; official status is declared by this lock",
        "limits": ["This certifies G as an input, not experiment execution or results.",
                   "Upstream task-pool/episode labels and runtime/analysis controls are not promoted.",
                   "Different H/G sources do not establish statistical independence."],
    }
    lock["lock_payload_sha256"] = hashlib.sha256(
        json.dumps(lock, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode()).hexdigest()
    _create_json(destination, lock)
    return lock


def _audit_confirmatory(root: Path, release: Path, graph_rows, source_report: Path):
    index = release / "confirmatory_manifest_index.parquet"
    rows = read_rows(index)
    _require(rows and len(rows) == len({row["manifest_id"] for row in rows}), "invalid manifest index")
    freeze = json.loads((release / "confirmatory_freeze_report.json").read_text(encoding="utf-8"))
    _require(freeze["status"] == "PASS" and freeze["evidence_class"] == "confirmatory",
             "release freeze metadata is invalid")
    _require(freeze["inputs"]["graph_report"]["sha256"] == sha256(source_report),
             "confirmatory release no longer binds original G report")
    _require(freeze["outputs"]["index"]["sha256"] == sha256(index), "index binding differs")
    _require(len(rows) == freeze["manifests"], "manifest count differs from frozen report")
    by_repo = defaultdict(dict)
    for row in graph_rows:
        by_repo[row["repository_id"]][(row["resource_a"], row["resource_b"])] = row["cochange_jaccard"]
    raw_matches = 0
    for row in rows:
        path = (root / row["path"]).resolve()
        _require(path.is_relative_to(release), "manifest path outside frozen release")
        raw = path.read_bytes()
        raw_matches += hashlib.sha256(raw).hexdigest() == row["sha256"]
        _require(hashlib.sha256(raw.replace(b"\r\n", b"\n")).hexdigest() == row["sha256"],
                 f"canonical/LF manifest checksum differs: {path}")
        payload = json.loads(raw.decode("utf-8"))
        _require(payload["episode_id"] == row["manifest_id"] and
                 payload["notes"]["evidence_class"] == "confirmatory" and
                 payload["notes"]["freeze_status"] == "FROZEN", "manifest identity or freeze differs")
        _require(payload["parameters_file_checksum"] == freeze["parameters_sha256"],
                 "manifest parameter-file binding differs")
        interaction = payload["interaction"]
        embedded = {(item["left"], item["right"]): item["weight"] for item in interaction["edges"]}
        _require(len(embedded) == len(interaction["edges"]) and
                 embedded == by_repo[payload["repository"]], "embedded G view differs from audited G")
        _require(interaction["default_collision"] == 1.0 and not interaction["collision"],
                 "manifest collision policy differs")
    return {"release_root": release.relative_to(root).as_posix(),
            "index_sha256": sha256(index), "manifests": len(rows),
            "embedded_g_views_verified": len(rows), "raw_checksum_matches_index": raw_matches,
            "canonical_lf_checksum_matches_index": len(rows),
            "original_graph_report_sha256": sha256(source_report)}


def audit_and_freeze(*, graph_report: Path, extraction_manifest: Path,
                     confirmatory_root: Path, protected: list[Path], output_root: Path,
                     root: Path) -> dict[str, Any]:
    root = root.resolve()
    graph_report, extraction_manifest, confirmatory_root, output_root = [
        path.resolve() for path in (graph_report, extraction_manifest, confirmatory_root, output_root)]
    _require(output_root.is_relative_to(root) and output_root != root, "output must be inside workspace")
    _require(not output_root.exists(), "refusing to overwrite an existing audit/freeze directory")
    graph = json.loads(graph_report.read_text(encoding="utf-8"))
    inputs = {name: (root / entry["path"]).resolve() for name, entry in graph["inputs"].items()}
    outputs = {name: (root / entry["path"]).resolve() for name, entry in graph["outputs"].items()}
    paths = [graph_report, extraction_manifest, confirmatory_root, *inputs.values(),
             *outputs.values(), *(path.resolve() for path in protected)]
    _require(not any(output_root == path or output_root.is_relative_to(path) or
                     path.is_relative_to(output_root) for path in paths),
             "audit output overlaps protected artifacts")
    before = snapshot(paths, root)
    report = {"schema": "pact.interaction-graph-closure-audit/v1", "status": "FAIL",
              "execution_status": "NOT_RUN", "gates": {}, "failures": []}
    try:
        for section in ("inputs", "outputs"):
            for name, entry in graph[section].items():
                _require(sha256(root / entry["path"]) == entry["sha256"], f"source checksum: {name}")
        _require(graph["status"] == "PASS" and graph["weight_status"] == WEIGHT_STATUS,
                 "historical G report does not pass weight/build gates")
        report["gates"]["source_checksums"] = "PASS"
        episodes = read_rows(inputs["episodes"])
        node_rows = read_rows(inputs["h_nodes"], ["instance_id", "repository_id", "base_commit_full", "target_files"])
        nodes = {row["instance_id"]: row for row in node_rows}
        _require(len(nodes) == len(node_rows), "duplicate H task identities")
        scope, bases = defaultdict(set), {}
        used = set()
        for episode in episodes:
            repo, base = episode["repository_id"], episode["base_commit_full"]
            _require(bases.setdefault(repo, base) == base, "multiple bases within repository scope")
            _require(len(episode["task_ids"]) == len(set(episode["task_ids"])), "duplicate episode tasks")
            for task in episode["task_ids"]:
                node = nodes[task]
                _require((node["repository_id"], node["base_commit_full"]) == (repo, base),
                         "workload/H node identity differs")
                scope[repo].update(name.replace("\\", "/") for name in node["target_files"])
                used.add(task)
        report["gates"]["resource_scope"] = "PASS"
        extraction_rows = read_rows(extraction_manifest)
        extraction = {row["repository"]: row for row in extraction_rows}
        _require(len(extraction_rows) == len(extraction), "duplicate Git extraction repository")
        histories = {}
        for number, repo in enumerate(sorted(scope), 1):
            source = extraction[repo]
            _require(source["extraction_status"] == "COMPLETE" and source["base_commit_full"] == bases[repo],
                     "Git extraction identity differs from workload")
            cache = Path(source["cache_path"])
            if not cache.is_absolute():
                cache = root / cache
            print(f"G audit {number}/{len(scope)}: {repo}", flush=True)
            histories[repo] = read_git_history(cache, bases[repo], source["population_hash"], scope[repo])
        graph_rows = read_rows(outputs["edges"])
        counts = audit_graph_rows(graph_rows, read_rows(outputs["resources"]), scope, histories)
        counts.update({"episodes": len(episodes), "used_tasks": len(used)})
        for name in ("episodes", "used_tasks", "resources", "repositories", "edges", "timestamp_anomaly_events"):
            _require(counts[name] == graph[name], f"G build report count differs: {name}")
        temporal = json.loads(inputs["temporal_report"].read_text(encoding="utf-8"))
        _require(temporal["future_ancestry_events"] == 0 and
                 temporal["timestamp_after_cutoff_events"] == counts["timestamp_anomaly_events"],
                 "temporal report differs from rederived evidence")
        support = read_rows(outputs["support"])
        edge_counts = Counter(row["repository_id"] for row in graph_rows)
        _require(len(support) == len(scope) and {row["repository_id"] for row in support} == set(scope),
                 "repository support coverage differs")
        _require(all(row["status"] == "PASS" and row["edge_count"] == edge_counts[row["repository_id"]]
                     for row in support), "repository support row differs")
        for gate in ("git_history_rederivation", "complete_edge_coverage", "row_level_temporal"):
            report["gates"][gate] = "PASS"
        report["confirmatory_binding"] = _audit_confirmatory(root, confirmatory_root, graph_rows, graph_report)
        report["gates"]["confirmatory_g_binding"] = "PASS"
        report["counts"] = {key: value for key, value in counts.items() if key != "repository_audit"}
        report["repository_audit"] = counts["repository_audit"]
        report["graph"] = {**graph["outputs"], "historical_build_report": {
            "path": graph_report.relative_to(root).as_posix(), "sha256": sha256(graph_report)}}
        report["status"] = "PASS"
    except (ValueError, KeyError, OSError, subprocess.SubprocessError) as error:
        report["failures"].append({"type": type(error).__name__, "message": str(error)})
    after = snapshot(paths, root)
    report["protected_artifacts"] = before
    if before == after:
        report["gates"]["protected_bytes_unchanged"] = "PASS"
    else:
        report["status"] = "FAIL"
        report["failures"].append({"type": "ProtectedArtifactChanged", "message": "raw bytes changed during audit"})
    report["construction_provenance"] = {
        "head": subprocess.run(["git", "rev-parse", "HEAD"], cwd=root, check=True,
                               capture_output=True, text=True).stdout.strip(),
        "validation_code_sha256": sha256(Path(__file__)),
        "audit_v2_reference": "38c603068b515deeda7c08c679a61b937454408e",
        "historical_construction_metadata_preserved": True,
    }
    validation_path = output_root / "graph_closure_audit.json"
    _create_json(validation_path, report)
    if report["status"] == "PASS":
        report["validation_artifact"] = {"path": validation_path.relative_to(root).as_posix(),
                                         "sha256": sha256(validation_path)}
        publish_freeze(report, output_root / "official_freeze_lock.json")
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("graph-report", "extraction-manifest", "confirmatory-root", "output-root", "root"):
        parser.add_argument(f"--{name}", type=Path, required=True)
    parser.add_argument("--protected", type=Path, action="append", default=[])
    report = audit_and_freeze(**vars(parser.parse_args()))
    print(json.dumps({"status": report["status"], "gates": report["gates"],
                      "counts": report.get("counts"), "failures": report["failures"]}, indent=2))
    return 0 if report["status"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
