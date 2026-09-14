# Merge-Bench offline pilot standardization v2

This report is generated from immutable PACT replay artifacts.  It describes
derived semantics only; frozen production artifacts and the official source
were not modified.

## Inputs and identity

- Freeze: `F:\Paper\pact-multiagent\artifact\mergebench_v2\audits\production_target_800_windows_native_20260911\freeze\target_800_freeze.json`
- Freeze SHA-256: `900943b4ce2bd1fed977aa086afd9f6d5613ea85c0b8f15cb6d81024c53c0eeb`
- Official source: `F:\Paper\pact-multiagent\artifact\mergebench_v2\00_source\official_cases.parquet`
- Official source SHA-256: `b870d5bf172b3a744a40b56a33b6fc02a1f02791f610902ea78d5597d97300d7`
- Standardization/pipeline/schema: `mergebench-v2-standardization/2` / `standardization-v2/0.1.0` / `pact.mergebench-v2/2`

## Normalized counts

- Repository summaries: **800**
- Raw conflict blocks/cases: **22753**
- Exact raw dispositions: **263**
- Ambiguous raw dispositions: **17**
- Unresolved raw dispositions: **22473**
- Exact unique official IDs: **258**
- Ambiguous-only official IDs: **19**
- Official IDs seen in exact-or-ambiguous candidates: **277**
- Eligible official source IDs: **12331**
- Exact official coverage: **2.092288%**
- Canonical merge rows eligible for modeling: **38498** (CLEAN=34836, CONFLICT=3662)
- Raw-case integrity: valid=22750, uncertain=3, invalid=0

`official_ids_seen_in_any_candidate` is the union that explains why the
historical value 277 could exceed the 263 exact raw dispositions.  It is not
called a verified-match count in v2.

## Cohort and feature semantics

The cohort v2 mapping is explicit: c/cpp→c_cpp, csharp→csharp (and C# is
excluded from the four-ecosystem pilot).  C# correction rows removed from the
v1 cohort: **3**; deterministic replacements:
**3**.

The raw-case distribution artifact is named
`raw_case_distribution_target100_800_v2.json`; it measures replayed
raw-conflict-case distribution and **does not contain test coverage evidence**.

Graph features are merge-level and carry a value/status/evidence/cutoff mask.
Coverage evidence is `NOT_RUN`; resolved-content-derived resources are
`LEAKAGE_REJECTED`; missing/unsupported evidence is never numeric zero.

## Readiness and intentionally unrun work

- Readiness status: **READY_FOR_DISCOVERY_FIT**
- Enrichment preparation: **120** selected cases processed; coverage execution is not run.
- Delay-model fitting: **NOT_RUN**.  The documented quantity is incremental contention delay `d_incremental_r(k)=alpha_r*q+beta_r*q^2`, with total delay including a baseline.
- Still unrun: real test-coverage experiment, controlled delay workloads, graph-formula fitting, and held-out evaluation.

The canonical modeling table excludes failed merge outcomes and has one row
per `repository_uid + merge_commit + parent_1 + parent_2`; conflict blocks are
linked through a separate relation table.
