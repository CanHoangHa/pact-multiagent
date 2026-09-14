import hashlib
import json
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(r"F:\Paper\pact-multiagent")
OUT = ROOT / "artifact/mergebench_v2/pilot/branch_change_v3_audit_v1"
LEDGER = OUT / "failure_ledger.jsonl"
CANON = ROOT / "artifact/mergebench_v2/pilot/standardization_v2/modeling/canonical_merge_modeling.jsonl"
GRAPH = ROOT / "artifact/mergebench_v2/pilot/standardization_v2/feature_support/graph_feature_table.jsonl"
HASHES = OUT / "source_hashes.json"

def read_jsonl(path):
    with path.open(encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]

def sha256(path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()

ledger = read_jsonl(LEDGER)
canonical = read_jsonl(CANON)
graph = read_jsonl(GRAPH)
multi = {r["merge_id"]: r for r in ledger if r.get("audit_classification") == "MULTIPLE_MERGE_BASE"}
cm = {r["merge_id"]: r for r in canonical}
gm = {r["merge_id"]: r for r in graph}

overlay = []
for merge_id, failure in sorted(multi.items()):
    c = cm[merge_id]
    g = gm.get(merge_id, {})
    split = g.get("split") or c.get("split") or "NOT_IN_PILOT"
    overlay.append({
        "merge_id": merge_id,
        "repository_uid": c["repository_uid"],
        "repository": c.get("repository"),
        "label": c.get("label"),
        "eligible_for_modeling": True,
        "split": split,
        "branch_change_file_jaccard": None,
        "branch_change_status": "AMBIGUOUS_MULTI_BASE",
        "branch_change_reason": "MULTIPLE_MERGE_BASE",
        "discovery_fit_excluded": split == "discovery",
        "discovery_fit_exclusion_ledger_ref": str(LEDGER),
        "merge_base_count": len(failure.get("evidence", {}).get("merge_bases", [])),
        "source_failure_ledger_row": failure,
    })

disc = [r for r in graph if r.get("split") == "discovery"]
disc_uids = sorted({r["repository_uid"] for r in disc})
disc_multi = [r for r in overlay if r["split"] == "discovery"]
source_hashes = json.loads(HASHES.read_text(encoding="utf-8"))
inputs = {
    "canonical_modeling": {"path": str(CANON), "sha256": sha256(CANON)},
    "graph_feature_table": {"path": str(GRAPH), "sha256": sha256(GRAPH)},
    "failure_ledger": {"path": str(LEDGER), "sha256": sha256(LEDGER)},
}

protocol = {
    "schema": "branch-change-v3-audit/protocol-resolution/1",
    "audit_timestamp": datetime.now(timezone.utc).isoformat(),
    "command": "python artifact/mergebench_v2/pilot/branch_change_v3_audit_v1/materialize_protocol.py",
    "seed": 20260913,
    "scope": "derived protocol overlay; canonical and production artifacts unchanged",
    "inputs": inputs,
    "canonical_dataset": {
        "multiple_base_rows_preserved": len(overlay),
        "jaccard_null_rows": sum(r["branch_change_file_jaccard"] is None for r in overlay),
        "status_counts": dict(Counter(r["branch_change_status"] for r in overlay)),
        "clean": sum(r["label"] == "CLEAN" for r in overlay),
        "conflict": sum(r["label"] == "CONFLICT" for r in overlay),
    },
    "discovery_fit": {
        "status": "NOT_RUN",
        "total_discovery_rows": len(disc),
        "discovery_repositories": len(disc_uids),
        "multiple_base_rows_excluded": len(disc_multi),
        "excluded_clean": sum(r["label"] == "CLEAN" for r in disc_multi),
        "excluded_conflict": sum(r["label"] == "CONFLICT" for r in disc_multi),
        "rows_used": len(disc) - len(disc_multi),
        "imputed_zero_rows": 0,
        "grouping": "repository_uid",
        "random_row_split": False,
        "per_repository_metrics_required": True,
        "aggregate_metrics_required": True,
        "heldout_used_for_selection": False,
    },
    "heldout": {"multiple_base_rows": sum(r.get("split") == "held_out" for r in overlay), "evaluation_status": "NOT_RUN"},
    "outside_pilot": {"multiple_base_rows_preserved": sum(r.get("split") == "NOT_IN_PILOT" for r in overlay), "processing": "UNCHANGED"},
    "signal_contract": {
        "name": "branch_change_file_jaccard",
        "interpretation": "resource-overlap signal",
        "not_called": ["conflict probability", "textual overlap", "causal effect", "model performance"],
        "formula_version": "branch-change-v3/1",
        "feature_list": ["branch_change_file_jaccard"],
        "seed": 20260913,
        "exclusion_ledger": str(LEDGER),
        "source_hashes_file": str(HASHES),
    },
    "decision": "PROTOCOL_ACCEPTED_DERIVED_VIEW_ONLY",
}
(OUT / "protocol_resolution.json").write_text(json.dumps(protocol, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
with (OUT / "canonical_protocol_overlay.jsonl").open("w", encoding="utf-8", newline="\n") as f:
    for row in overlay:
        f.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")
print(json.dumps({
    "preserved": len(overlay), "discovery_total": len(disc), "discovery_excluded": len(disc_multi),
    "discovery_used": len(disc) - len(disc_multi),
    "excluded_labels": dict(Counter(r["label"] for r in disc_multi)),
    "heldout_multiple": protocol["heldout"]["multiple_base_rows"],
    "outside_pilot": protocol["outside_pilot"]["multiple_base_rows_preserved"],
}, indent=2))
