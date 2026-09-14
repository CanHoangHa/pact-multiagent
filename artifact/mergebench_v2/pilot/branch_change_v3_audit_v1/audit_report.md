# Branch-change v3 read-only audit

- Audit timestamp: 2026-09-13T10:15:34.913263+00:00
- Seed: 20260913
- Command: `python run_audit.py`
- Scope: existing v3 artifact only; no rebuild/replay/Builder/network.

## Inputs

- Branch-change: `F:\Paper\pact-multiagent\artifact\mergebench_v2\pilot\branch_change_v3\full_run_20260913`
- Canonical modeling: `F:\Paper\pact-multiagent\artifact\mergebench_v2\pilot\standardization_v2\modeling\canonical_merge_modeling.jsonl`
- Graph feature table: `F:\Paper\pact-multiagent\artifact\mergebench_v2\pilot\standardization_v2\feature_support\graph_feature_table.jsonl`
- Standardization: `F:\Paper\pact-multiagent\artifact\mergebench_v2\pilot\standardization_v2`
- Official source: `F:\Paper\pact-multiagent\artifact\mergebench_v2\00_source\official_cases.parquet`
- Target800 freeze: `F:\Paper\pact-multiagent\artifact\mergebench_v2\audits\production_target_800_windows_native_20260911\freeze\target_800_freeze.json`
- Replay provenance summary: `F:\Paper\pact-multiagent\artifact\mergebench_v2\pilot\standardization_v2\bridge\repository_summary.jsonl`

## Result

- Extraction artifact: PASS; 700 repository shards, 38,189 overlap rows.
- Canonical modeling: 39,276 rows / 703 repositories; eligible 38,498.
- Graph feature table: 38,498 rows / 700 repositories.
- Overlap statuses: 38,139 AVAILABLE; 50 NOT_APPLICABLE/EMPTY_UNION. Ledger has 1,087 EXCLUDED rows.
- Conservation errors: 0.
- Exact-key dry-run join rows: 38189; missing: 1087.
- Determinism: UNVERIFIED for worker-count/input-order equivalence because extraction was not rerun.

## Required final statuses

```text
EXTRACTION_ARTIFACT_FOUND = PASS
REPOSITORY_COMPLETENESS = WARN
MERGE_IDENTITY = PASS
BRANCH_CHANGE_SEMANTICS = PASS
CUTOFF_LEAKAGE = PASS
CONSERVATION_CHECK = PASS
DETERMINISM = UNVERIFIED
JOIN_READINESS = PARTIAL
DISCOVERY_FIT = NOT_RUN
HELDOUT_EVALUATION = NOT_RUN
```

The join preview is derived-only JSONL and is not a canonical modeling table v3. See the JSON reports and `failure_ledger.jsonl` for evidence and blockers.
