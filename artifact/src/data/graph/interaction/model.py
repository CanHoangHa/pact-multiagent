"""Auditable Interaction Graph v1 schemas and evidence-first builders."""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import datetime
from typing import Iterable, Mapping

import pyarrow as pa
import pyarrow.parquet as pq

GRAPH_VERSION = "pact.interaction-graph/v1"
RESOURCE_TYPES = frozenset({"FILE", "SYMBOL", "TEST", "CI_WORKER", "TOOL"})
EDGE_TYPES = frozenset({"IMPORT", "CALL", "COCHANGE", "COVERAGE"})

RESOURCE_SCHEMA = pa.schema([("resource_id", pa.string()), ("repository_id", pa.string()), ("resource_type", pa.string()), ("path", pa.string()), ("qualified_name", pa.string()), ("language", pa.string()), ("snapshot_commit", pa.string()), ("sha256", pa.string()), ("parser_status", pa.string()), ("schema_version", pa.string())])
EDGE_SCHEMA = pa.schema([("edge_id", pa.string()), ("repository_id", pa.string()), ("case_id", pa.string()), ("edge_type", pa.string()), ("source_resource_id", pa.string()), ("target_resource_id", pa.string()), ("raw_evidence_json", pa.string()), ("evidence_sha256", pa.string()), ("evidence_timestamp", pa.string()), ("cutoff_timestamp", pa.string()), ("future_leakage", pa.bool_()), ("resolution_confidence", pa.float64()), ("schema_version", pa.string())])
REPOSITORY_SCHEMA = pa.schema([("repository_id", pa.string()), ("status", pa.string()), ("parser_status", pa.string()), ("coverage_status", pa.string()), ("future_leakage", pa.bool_()), ("cutoff_violations", pa.int32()), ("artifact_sha256", pa.string()), ("cache_safe_to_evict", pa.bool_()), ("schema_version", pa.string())])


def stable_resource_id(repository_id: str, resource_type: str, path: str, qualified_name: str = "") -> str:
    if resource_type not in RESOURCE_TYPES: raise ValueError("unsupported resource type")
    return hashlib.sha256(f"{repository_id}\0{resource_type}\0{path}\0{qualified_name}".encode()).hexdigest()[:32]


def stable_edge_id(repository_id: str, edge_type: str, source: str, target: str, evidence: Mapping) -> str:
    if edge_type not in EDGE_TYPES: raise ValueError("unsupported edge type")
    raw = json.dumps(evidence, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(f"{repository_id}\0{edge_type}\0{source}\0{target}\0{raw}".encode()).hexdigest()[:32]


@dataclass
class GraphBuilder:
    repository_id: str
    cutoff_timestamp: str
    resources: list[dict]
    edges: list[dict]

    def __init__(self, repository_id: str, cutoff_timestamp: str):
        self.repository_id, self.cutoff_timestamp = repository_id, cutoff_timestamp
        self.resources, self.edges = [], []

    def add_resource(self, resource_type: str, path: str, *, qualified_name: str = "", language: str = "", snapshot_commit: str = "", sha256: str = "", parser_status: str = "SUPPORTED") -> str:
        resource_id = stable_resource_id(self.repository_id, resource_type, path, qualified_name)
        self.resources.append({"resource_id": resource_id, "repository_id": self.repository_id, "resource_type": resource_type, "path": path, "qualified_name": qualified_name, "language": language, "snapshot_commit": snapshot_commit, "sha256": sha256 or hashlib.sha256(path.encode()).hexdigest(), "parser_status": parser_status, "schema_version": GRAPH_VERSION})
        return resource_id

    def add_edge(self, edge_type: str, source: str, target: str, evidence: Mapping, *, evidence_timestamp: str, resolution_confidence: float = 1.0) -> str:
        if source not in {r["resource_id"] for r in self.resources} or target not in {r["resource_id"] for r in self.resources}: raise ValueError("dangling graph edge endpoint")
        timestamp = datetime.fromisoformat(evidence_timestamp.replace("Z", "+00:00")); cutoff = datetime.fromisoformat(self.cutoff_timestamp.replace("Z", "+00:00"))
        future = timestamp >= cutoff
        if future: raise ValueError("future leakage detected")
        raw = json.dumps(dict(evidence), sort_keys=True, separators=(",", ":"))
        edge_id = stable_edge_id(self.repository_id, edge_type, source, target, evidence)
        self.edges.append({"edge_id": edge_id, "repository_id": self.repository_id, "case_id": str(evidence.get("case_id", "")), "edge_type": edge_type, "source_resource_id": source, "target_resource_id": target, "raw_evidence_json": raw, "evidence_sha256": hashlib.sha256(raw.encode()).hexdigest(), "evidence_timestamp": evidence_timestamp, "cutoff_timestamp": self.cutoff_timestamp, "future_leakage": future, "resolution_confidence": resolution_confidence, "schema_version": GRAPH_VERSION})
        return edge_id

    def validate(self) -> dict:
        ids = [r["resource_id"] for r in self.resources]
        if len(ids) != len(set(ids)): raise ValueError("duplicate resource id")
        if any(edge["future_leakage"] for edge in self.edges): raise ValueError("future leakage detected")
        return {"repository_id": self.repository_id, "resources": len(self.resources), "edges": len(self.edges), "future_leakage": 0, "deterministic": True}


def write_graph(builder: GraphBuilder, output_root, repository_status: Mapping) -> None:
    builder.validate(); output_root.mkdir(parents=True, exist_ok=True)
    pq.write_table(pa.Table.from_pylist(builder.resources, schema=RESOURCE_SCHEMA), output_root / "resources.parquet", compression="zstd")
    pq.write_table(pa.Table.from_pylist(builder.edges, schema=EDGE_SCHEMA), output_root / "edges.parquet", compression="zstd")
    pq.write_table(pa.Table.from_pylist([dict(repository_status)], schema=REPOSITORY_SCHEMA), output_root / "repository_status.parquet", compression="zstd")
    evidence_schema = pa.schema([(name, pa.string()) for name in ("edge_id", "repository_id", "case_id", "source_resource_id", "target_resource_id", "raw_evidence_json", "evidence_sha256", "evidence_timestamp", "cutoff_timestamp")])
    for edge_type, filename in (("IMPORT", "import_evidence.parquet"), ("CALL", "call_evidence.parquet"), ("COCHANGE", "cochange_evidence.parquet"), ("COVERAGE", "coverage_evidence.parquet")):
        rows = [{key: str(edge.get(key, "")) for key in evidence_schema.names} for edge in builder.edges if edge["edge_type"] == edge_type]
        pq.write_table(pa.Table.from_pylist(rows, schema=evidence_schema), output_root / filename, compression="zstd")
    manifest = {"schema": GRAPH_VERSION, "repository_id": builder.repository_id, "resources": len(builder.resources), "edges": len(builder.edges), "edge_types": {kind: sum(edge["edge_type"] == kind for edge in builder.edges) for kind in sorted(EDGE_TYPES)}, "repository_status": dict(repository_status), "final_weight_formula": "UNSPECIFIED_RAW_EVIDENCE_ONLY"}
    (output_root / "graph_manifest.json").write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
