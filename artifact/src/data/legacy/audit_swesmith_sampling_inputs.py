"""Read-only audit report for SWE-smith sampling inputs.

This intentionally never imports or calls the sampler and never writes sample
lists. It consumes metadata manifests and records when row-level data is absent.
"""
from __future__ import annotations

import json
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

from ..common import sha256_file, utc_now, write_json

ROOT = Path(__file__).resolve().parents[3]
METADATA = ROOT / "data" / "metadata"
OUT = ROOT / "interaction_graph_v1" / "audits" / "swesmith_sampling_input_audit_001"
NORMALIZED = ROOT / "data" / "normalized" / "swe_smith_instances.parquet"


def _field(name, type_name, source, classification, meaning, *, available=False):
    return {"field_name": name, "type": type_name, "null_count": None, "non_null_percent": None, "distinct_count": None, "meaning": meaning, "source_artifact": source, "lineage_class": classification, "row_level_data_available": available}


def run() -> dict:
    normalization = json.loads((METADATA / "normalization_manifest.json").read_text(encoding="utf-8"))
    curation = json.loads((METADATA / "swe_smith_python_curation.json").read_text(encoding="utf-8"))
    raw_audit = json.loads((METADATA / "raw_data_audit.json").read_text(encoding="utf-8"))
    swe_raw = next(item for item in raw_audit["datasets"] if item["dataset_id"] == "SWE-bench/SWE-smith")
    declared_schema = next(item["schema"] for item in normalization["outputs"] if item["path"].endswith("swe_smith_instances.parquet"))
    source_path = "artifact/data/normalized/swe_smith_instances.parquet"
    fields = []
    for name, typ, meaning, cls in [
        ("repository_id", "string", "normalized owner/name identity", "DERIVED_EXISTING_FIELD"),
        ("repo_source", "string", "original SWE-smith repo/image slug", "AUTHORITATIVE_SOURCE_FIELD"),
        ("repository_owner", "string", "parsed owner", "DERIVED_EXISTING_FIELD"),
        ("repository_name", "string", "parsed repository name", "DERIVED_EXISTING_FIELD"),
        ("base_commit_short", "string", "short commit encoded in image/repo slug; not a source base_commit column", "DERIVED_EXISTING_FIELD"),
        ("instance_id", "string", "SWE-smith instance identity", "AUTHORITATIVE_SOURCE_FIELD"),
        ("source_record_id", "string", "source row identity", "DERIVED_EXISTING_FIELD"),
        ("target_files", "list<string>", "b-side paths parsed from patch diff headers", "DERIVED_EXISTING_FIELD"),
        ("target_file_count", "int32", "count of target_files", "DERIVED_EXISTING_FIELD"),
        ("test_files", "list<string>", "test names derived from FAIL_TO_PASS/PASS_TO_PASS", "DERIVED_EXISTING_FIELD"),
        ("fail_to_pass", "list<string>", "required failing tests from source", "AUTHORITATIVE_SOURCE_FIELD"),
        ("pass_to_pass", "list<string>", "regression tests from source", "AUTHORITATIVE_SOURCE_FIELD"),
        ("patch", "string", "gold patch/diff", "AUTHORITATIVE_SOURCE_FIELD"),
        ("problem_statement", "string", "task description", "AUTHORITATIVE_SOURCE_FIELD"),
        ("language", "string", "inferred from target-file extensions", "DERIVED_EXISTING_FIELD"),
        ("eligible", "bool", "normalizer eligibility flag", "DERIVED_EXISTING_FIELD"),
        ("exclusion_reason", "string", "normalizer exclusion explanation", "DERIVED_EXISTING_FIELD"),
        ("repository_size_stratum", "string", "currently pending Git measurement", "DERIVED_EXISTING_FIELD"),
        ("image_name", "string", "source environment/image metadata", "AUTHORITATIVE_SOURCE_FIELD"),
    ]:
        fields.append(_field(name, typ, source_path, cls, meaning, available=bool(NORMALIZED.exists())))
    for name in ("source LOC", "file count", "source file count", "repository bytes", "tracked bytes", "symbol count", "AST node count", "GitHub size metadata", "stars", "forks", "test command", "build metadata", "environment metadata"):
        fields.append(_field(name, "not in declared normalized schema", source_path, "UNAVAILABLE", "No local SWE-smith field/artifact found"))

    population = {"authoritative_local_row_level_artifact": str(NORMALIZED), "row_level_artifact_exists": NORMALIZED.exists(), "manifest_reported_rows": 59136, "manifest_reported_eligible_rows": 59136, "manifest_reported_repositories": 131, "raw_audit_reported_distinct_repositories_or_images": 222, "raw_audit_reported_schema": swe_raw["content"]["schema"], "languages": {"python": 59136}, "valid_repository_id_rows": "NOT_INDEPENDENTLY_VERIFIABLE_WITHOUT_PARQUET", "required_target_file_rows": "NOT_INDEPENDENTLY_VERIFIABLE_WITHOUT_PARQUET", "test_evidence_rows": "NOT_INDEPENDENTLY_VERIFIABLE_WITHOUT_PARQUET", "base_commit_rows": "NOT_INDEPENDENTLY_VERIFIABLE_WITHOUT_PARQUET", "note": "Metadata manifests are present; normalized/raw parquet payloads are absent from this workspace."}
    eligibility = {"explicit_eligible_field_exists_in_declared_schema": "YES", "explicit_eligible_field_row_level_verified": False, "manifest_reported_null_rate": None, "manifest_reported_true_rows": 59136, "semantics": normalization["rules"]["swe_smith_eligibility"], "unsafe_default": True, "current_sampler_behavior": "row.get('eligible', True) and repository_id exists", "recommended_rule": "eligible == true AND repository_id AND instance_id AND base_commit_short AND target_files non-empty AND fail_to_pass non-empty; require test_files when coverage/test validation is in scope", "reason": "Current sampler default treats absent eligible as true and does not enforce identity/snapshot/target/test evidence."}
    candidates = [
        {"metric": "source_loc_at_snapshot", "availability_without_git": "NO", "coverage": "0% locally", "requires_git": "YES", "stability": "snapshot-relevant if measured at base_commit", "language_bias": "moderate", "expected_cost": "high", "suitability": "BEST, but requires sizing phase"},
        {"metric": "source_file_count", "availability_without_git": "NO", "coverage": "0% locally", "requires_git": "YES", "stability": "good at pinned snapshot", "language_bias": "moderate", "expected_cost": "medium", "suitability": "GOOD fallback"},
        {"metric": "tracked_source_bytes", "availability_without_git": "NO", "coverage": "0% locally", "requires_git": "YES", "stability": "snapshot-relevant", "language_bias": "high", "expected_cost": "medium", "suitability": "USEFUL fallback"},
        {"metric": "repository_size_stratum", "availability_without_git": "FIELD PRESENT BUT ALL PENDING BY DESIGN", "coverage": "unknown", "requires_git": "YES", "stability": "not yet measured", "language_bias": "unknown", "expected_cost": "medium", "suitability": "NOT USABLE NOW"},
        {"metric": "instance_count_per_repository", "availability_without_git": "YES via manifest population only", "coverage": "metadata-reported 131 repos", "requires_git": "NO", "stability": "stable density, not code size", "language_bias": "task-generation bias", "expected_cost": "low", "suitability": "INSTANCE_DENSITY ONLY"},
    ]
    distribution = {"status": "NOT_COMPUTABLE_WITHOUT_ROW_LEVEL_PARQUET", "min": None, "p25": None, "median": None, "p75": None, "p90": None, "p95": None, "max": None, "reason": "No repository-grouped SWE-smith rows are present locally."}
    risks = {"repository_size_proxy_validity": "NO: current proxy is instance density", "default_eligible_true": "UNSAFE", "exact_3000_hard_gate": "NO: _allocate may produce a count but select_rows does not assert exact target after per-repo caps", "dominance_risk": "HIGH: proportional quota follows task density and can concentrate on high-density repositories", "deterministic_reproducibility": "YES in principle via seed/SHA-256 ordering", "strata": "small/medium/large by rank of instance counts, not codebase size", "dead_code": "selected_repos.sort contains if False expression; code smell and unnecessary ranked.index lookup"}
    recommendation = {"selected_option": "OPTION_C", "recommended_size_metric": "source LOC at pinned benchmark/base snapshot; source file count as fallback", "requires_git_or_network_before_final_sampling": True, "expected_cost": "bounded metadata-only sizing phase over candidate repositories", "why": "Only option faithful to proposal's repository-size stratification; OPTION_B is not supported by existing artifacts, OPTION_D would change the protocol."}
    write_json(OUT / "schema_audit.json", {"authoritative_source": "SWE-bench/SWE-smith", "source_revision": swe_raw["version"]["revision"], "artifact_exists": NORMALIZED.exists(), "declared_schema": declared_schema, "fields": fields})
    write_json(OUT / "field_lineage.json", {"raw_schema": swe_raw["content"]["schema"], "normalization_code": "artifact/src/data/swesmith.py", "curation_code": "artifact/src/data/curate_swesmith_python.py", "normalization_manifest": "artifact/data/metadata/normalization_manifest.json", "fields": fields, "warnings": normalization["warnings"]})
    write_json(OUT / "eligibility_audit.json", eligibility)
    pq.write_table(pa.Table.from_pylist(candidates), OUT / "repository_size_candidates.parquet", compression="zstd")
    write_json(OUT / "population_summary.json", population)
    write_json(OUT / "instance_distribution.json", distribution)
    write_json(OUT / "sampler_risk_audit.json", risks)
    write_json(OUT / "sampling_recommendation.json", recommendation)
    return {"output": str(OUT), "row_level_artifact_exists": NORMALIZED.exists(), "manifest_reported_rows": population["manifest_reported_rows"], "manifest_reported_repositories": population["manifest_reported_repositories"], "recommendation": recommendation["selected_option"]}


if __name__ == "__main__":
    print(json.dumps(run(), indent=2))
