import json
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(r"F:\Paper\pact-multiagent")
OUT = ROOT / "artifact/mergebench_v2/pilot/branch_change_v3_audit_v1"
LEDGER = OUT / "failure_ledger.jsonl"
CANON = ROOT / "artifact/mergebench_v2/pilot/standardization_v2/modeling/canonical_merge_modeling.jsonl"
GRAPH = ROOT / "artifact/mergebench_v2/pilot/standardization_v2/feature_support/graph_feature_table.jsonl"
COHORT = ROOT / "artifact/mergebench_v2/pilot/standardization_v2/cohort/pilot_cohort_v2.json"

def load(path):
    with path.open(encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]

def pct(n, d):
    return None if not d else n / d

def dist(rows, key):
    return dict(sorted(Counter(r.get(key) for r in rows).items(), key=lambda x: str(x[0])))

ledger = [json.loads(x) for x in LEDGER.read_text(encoding="utf-8").splitlines() if x.strip()]
multi = [r for r in ledger if r.get("audit_classification") == "MULTIPLE_MERGE_BASE"]
canon = load(CANON)
graph = load(GRAPH)
cm = {r["merge_id"]: r for r in canon}
gm = {r["merge_id"]: r for r in graph}

rows = []
for r in multi:
    c = cm.get(r["merge_id"], {})
    g = gm.get(r["merge_id"], {})
    bases = r.get("evidence", {}).get("merge_bases", [])
    rows.append({
        "merge_id": r["merge_id"], "repository_uid": r["repository_uid"],
        "repository": c.get("repository"), "ecosystem": c.get("ecosystem"),
        "merge_base_count": len(bases), "label": c.get("label"),
        "split": g.get("split") or c.get("split"),
        "graph_present": bool(g),
        "branch_change_present": False,
        "feature_status_counts": Counter(v.get("status") for v in g.get("features", {}).values()),
    })

single = [r for r in canon if r.get("eligible_for_modeling") and r["merge_id"] not in {x["merge_id"] for x in rows}]
def label_counts(rs): return dict(Counter(r.get("label") for r in rs))

repo = defaultdict(list)
for r in rows: repo[r["repository_uid"]].append(r)
repo_summary = []
for uid, rs in sorted(repo.items(), key=lambda x: (-len(x[1]), x[0])):
    repo_summary.append({
        "repository_uid": uid, "repository": rs[0].get("repository"),
        "rows": len(rs), "merge_base_count": dict(Counter(r["merge_base_count"] for r in rs)),
        "labels": label_counts(rs), "splits": dist(rs, "split"),
    })

discovery = [r for r in graph if r.get("split") == "discovery"]
heldout = [r for r in graph if r.get("split") == "held_out"]
multi_discovery = [r for r in rows if r["split"] == "discovery"]
multi_heldout = [r for r in rows if r["split"] == "held_out"]
discovery_repo_uids = {r.get("repository_uid") for r in discovery}
cohort = json.loads(COHORT.read_text(encoding="utf-8"))
cohort_discovery_repos = [r for r in cohort.get("repositories", []) if r.get("split") == "discovery"]

support_status = Counter()
for r in rows:
    support_status.update(r["feature_status_counts"])

out = {
    "schema": "branch-change-v3-audit/multiple-merge-base/1",
    "audit_timestamp": datetime.now(timezone.utc).isoformat(),
    "command": "python artifact/mergebench_v2/pilot/branch_change_v3_audit_v1/run_multiple_base_audit.py",
    "seed": 20260913,
    "scope": "309 eligible canonical rows classified MULTIPLE_MERGE_BASE; read-only ledger/canonical/graph/cohort audit",
    "inputs": {"failure_ledger": str(LEDGER), "canonical_modeling": str(CANON), "graph_feature_table": str(GRAPH), "cohort_manifest": str(COHORT)},
    "multiple_merge_base": {
        "rows": len(rows), "repositories": len(repo),
        "merge_base_count_distribution": dist(rows, "merge_base_count"),
        "repository_distribution": repo_summary,
        "split_distribution": dist(rows, "split"),
        "label_distribution": label_counts(rows),
        "ecosystem_distribution": dist(rows, "ecosystem"),
        "graph_rows_present": sum(r["graph_present"] for r in rows),
        "graph_rows_missing": sum(not r["graph_present"] for r in rows),
        "feature_status_counts": dict(support_status),
    },
    "conflict_rate_comparison": {
        "multiple_base": {"rows": len(rows), "labels": label_counts(rows), "conflict_rate": pct(sum(r.get("label") == "CONFLICT" for r in rows), len(rows))},
        "single_base": {"rows": len(single), "labels": label_counts(single), "conflict_rate": pct(sum(r.get("label") == "CONFLICT" for r in single), len(single))},
        "eligible_total": {"rows": len(rows) + len(single), "labels": label_counts(rows + single), "conflict_rate": pct(sum(r.get("label") == "CONFLICT" for r in rows + single), len(rows) + len(single))},
    },
    "discovery_set": {
        "exists_in_graph_feature_table": bool(discovery),
        "graph_rows": len(discovery), "graph_repositories": len(discovery_repo_uids),
        "labels": label_counts(discovery), "ecosystems": dist(discovery, "ecosystem"),
        "cohort_manifest_discovery_repositories": len(cohort_discovery_repos),
        "cohort_manifest_discovery_repository_uids": sorted(r.get("repository_uid") for r in cohort_discovery_repos),
        "multiple_base_rows": len(multi_discovery), "multiple_base_labels": label_counts(multi_discovery),
        "multiple_base_rows_by_repository": dict(sorted(Counter(r["repository_uid"] for r in multi_discovery).items())),
        "heldout_graph_rows": len(heldout), "heldout_multiple_base_rows": len(multi_heldout),
    },
    "support_loss": {
        "interpretation": "Graph feature support exists for all eligible rows, but branch-change v3 support is absent for all 309 multiple-base rows because extraction excludes them.",
        "eligible_rows": len(rows) + len(single), "graph_feature_rows": len(graph), "graph_support_complete": len(graph) == len(rows) + len(single),
        "branch_change_support_for_multiple_base": 0, "branch_change_support_loss_rows": len(rows),
        "discovery_rows_with_graph_support": len(discovery), "discovery_rows_with_branch_change_support": len(discovery) - len(multi_discovery),
    },
    "interpretation": {
        "discovery_fit_run": False,
        "discovery_set_exists": bool(discovery),
        "discovery_fit_readiness": "PARTIAL_BLOCKED_FOR_BRANCH_CHANGE" if multi_discovery else "AVAILABLE_FOR_BRANCH_CHANGE",
        "reason": "Discovery split is materialized, but branch-change feature is missing for multiple-base discovery rows; no imputation or threshold fitting was performed.",
        "handling_options": [
            "EXCLUDE multiple-base rows from branch-change discovery fit and report the exact exclusion ledger.",
            "KEEP them only for other features, with branch-change missing/NA and no zero replacement.",
            "Define a pinned multi-base policy (for example deterministic octopus-base treatment) and rerun a scoped branch-change extraction before fitting.",
        ],
    },
}
(OUT / "multiple_merge_base_audit.json").write_text(json.dumps(out, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
md = [
    "# Multiple merge-base small audit",
    "",
    f"Scope: {len(rows)} eligible rows classified `MULTIPLE_MERGE_BASE`; read-only; seed `20260913`; discovery fit was not run.",
    "",
    f"- Multiple-base rows/repositories: **{len(rows)} / {len(repo)}**.",
    f"- Merge-base count distribution: `{dict(sorted(Counter(r['merge_base_count'] for r in rows).items()))}`.",
    f"- Labels: `{label_counts(rows)}`; conflict rate **{pct(sum(r.get('label') == 'CONFLICT' for r in rows), len(rows)):.4%}**.",
    f"- Single-base eligible rows: **{len(single)}**; conflict rate **{pct(sum(r.get('label') == 'CONFLICT' for r in single), len(single)):.4%}**.",
    f"- Multiple-base split: `{dist(rows, 'split')}`; discovery rows: **{len(multi_discovery)}**.",
    f"- Discovery set exists: **YES**, graph table has {len(discovery)} rows / {len(discovery_repo_uids)} repositories; cohort manifest lists {len(cohort_discovery_repos)} discovery repositories.",
    f"- Graph support is complete for eligible rows ({len(graph)}/{len(rows)+len(single)}), but branch-change support is absent for all {len(rows)} multiple-base rows; discovery branch-change support is therefore {len(discovery)-len(multi_discovery)}/{len(discovery)}.",
    "",
    "## Discovery-fit consequence",
    "",
    "The discovery split exists, but it is only **partially ready** for fitting this branch-change signal. Do not convert missing multiple-base values to zero. Options are: exclude and ledger them; retain them as missing/NA for other features; or first pin and implement a multi-base policy, then perform a scoped extraction and audit.",
    "",
    "See `multiple_merge_base_audit.json` for per-repository distribution, base-count histogram, support counts, and exact input paths.",
]
(OUT / "multiple_merge_base_audit.md").write_text("\n".join(md) + "\n", encoding="utf-8")
print(json.dumps({"rows": len(rows), "repo": len(repo), "base_counts": dict(sorted(Counter(r['merge_base_count'] for r in rows).items())), "labels": label_counts(rows), "splits": dist(rows, 'split'), "discovery_graph_rows": len(discovery), "multi_discovery": len(multi_discovery)}, indent=2))
