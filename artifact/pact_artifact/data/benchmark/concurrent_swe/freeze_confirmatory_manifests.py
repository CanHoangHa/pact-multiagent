"""Promote validated primary candidate manifests into immutable confirmatory shards."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from typing import Any, Sequence

from .workload_revision.core import read_rows, sha256, write_json, write_rows


def _sha(payload: str) -> str:
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def freeze(*, candidate_root: Path, parameters: Path, graph_report: Path, output_root: Path, shard_count: int = 8, root: Path | None = None, supersedes: str | None = None) -> dict[str, Any]:
    root = (root or Path.cwd()).resolve()
    candidate_root, parameters, graph_report, output_root = tuple(path.resolve() for path in (candidate_root, parameters, graph_report, output_root))
    primary = candidate_root / "primary"
    for path in (primary, parameters, graph_report):
        if not path.exists():
            raise FileNotFoundError(path)
    if output_root.exists() and any(output_root.iterdir()):
        raise FileExistsError(f"refusing to overwrite {output_root}")
    output_root.mkdir(parents=True, exist_ok=True)
    paths = sorted(primary.glob("*.json"))
    if not paths:
        raise ValueError("no primary manifests found")
    if shard_count < 1:
        raise ValueError("shard_count must be positive")
    parameter_sha = sha256(parameters)
    graph_payload = json.loads(graph_report.read_text(encoding="utf-8"))
    if graph_payload.get("temporal_status") != "PASS_ANCESTRY_ZERO_FUTURE_EVIDENCE":
        raise ValueError("graph temporal gate is not PASS")
    if graph_payload.get("weight_status") != "FROZEN_COCHANGE_JACCARD_V1":
        raise ValueError("graph weight is not frozen")
    index = []
    for path in paths:
        payload = json.loads(path.read_text(encoding="utf-8"))
        notes = dict(payload.get("notes", {}))
        if notes.get("evidence_class") != "candidate":
            raise ValueError(f"unexpected evidence class in {path}")
        if payload.get("parameters_file_checksum") != parameter_sha:
            raise ValueError(f"parameter checksum mismatch in {path}")
        notes.update({"evidence_class": "confirmatory", "freeze_status": "FROZEN", "temporal_policy": "ancestry-authoritative; timestamp anomalies retained as audit metadata", "timestamp_anomaly_events": graph_payload.get("timestamp_anomaly_events", 0), "frozen_weight_policy": "h_abs=cochange_jaccard; default_collision=1.0; no threshold/normalization/truncation"})
        payload["notes"] = notes
        serialized = json.dumps(payload, sort_keys=True, indent=2) + "\n"
        shard = len(index) % shard_count
        destination = output_root / f"shard-{shard:02d}" / path.name
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_text(serialized, encoding="utf-8")
        checksum = _sha(serialized)
        index.append({"manifest_id": payload["episode_id"], "episode_id": payload["episode_id"].split("__", 1)[0], "capacity_level": "primary", "shard": f"shard-{shard:02d}", "path": _relative(destination, root), "sha256": checksum, "task_count": len(payload["tasks"]), "evidence_class": notes["evidence_class"]})
    index_path = output_root / "confirmatory_manifest_index.parquet"
    report_path = output_root / "confirmatory_freeze_report.json"
    write_rows(index_path, index)
    for shard in range(shard_count):
        rows = [row for row in index if row["shard"] == f"shard-{shard:02d}"]
        (output_root / f"shard-{shard:02d}.jsonl").write_text("".join(json.dumps(row, sort_keys=True) + "\n" for row in rows), encoding="utf-8")
    report = {"schema": "pact.swesmith-confirmatory-manifest-freeze/v1", "status": "PASS", "evidence_class": "confirmatory", "manifests": len(index), "shards": shard_count, "task_pool_budget": 2999, "parameters_sha256": parameter_sha, "graph_report_sha256": sha256(graph_report), "timestamp_anomaly_events": graph_payload.get("timestamp_anomaly_events", 0), "inputs": {"candidate_root": _relative(candidate_root, root), "parameters": {"path": _relative(parameters, root), "sha256": parameter_sha}, "graph_report": {"path": _relative(graph_report, root), "sha256": sha256(graph_report)}}, "outputs": {"index": {"path": _relative(index_path, root), "sha256": sha256(index_path)}, "root": _relative(output_root, root)}}
    if supersedes:
        report["supersedes"] = supersedes
    report["report_payload_sha256"] = _sha(json.dumps(report, sort_keys=True, ensure_ascii=False, separators=(",", ":")) + "\n")
    write_json(report_path, report)
    return report


def _relative(path: Path, root: Path) -> str:
    return path.resolve().relative_to(root.resolve()).as_posix()


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--candidate-root", type=Path, required=True)
    parser.add_argument("--parameters", type=Path, required=True)
    parser.add_argument("--graph-report", type=Path, required=True)
    parser.add_argument("--output-root", type=Path, required=True)
    parser.add_argument("--shard-count", type=int, default=8)
    parser.add_argument("--supersedes")
    print(json.dumps(freeze(**vars(parser.parse_args(argv))), indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
