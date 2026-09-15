# Multiple merge-base small audit

Scope: 309 eligible rows classified `MULTIPLE_MERGE_BASE`; read-only; seed `20260913`; discovery fit was not run.

- Multiple-base rows/repositories: **309 / 108**.
- Merge-base count distribution: `{2: 306, 3: 1, 6: 2}`.
- Labels: `{'CONFLICT': 41, 'CLEAN': 268}`; conflict rate **13.2686%**.
- Single-base eligible rows: **38189**; conflict rate **9.4818%**.
- Multiple-base split: `{'NOT_IN_PILOT': 300, 'discovery': 9}`; discovery rows: **9**.
- Discovery set exists: **YES**, graph table has 1359 rows / 20 repositories; cohort manifest lists 24 discovery repositories.
- Graph support is complete for eligible rows (38498/38498), but branch-change support is absent for all 309 multiple-base rows; discovery branch-change support is therefore 1350/1359.

## Discovery-fit consequence

The discovery split exists, but it is only **partially ready** for fitting this branch-change signal. Do not convert missing multiple-base values to zero. Options are: exclude and ledger them; retain them as missing/NA for other features; or first pin and implement a multi-base policy, then perform a scoped extraction and audit.

See `multiple_merge_base_audit.json` for per-repository distribution, base-count histogram, support counts, and exact input paths.
