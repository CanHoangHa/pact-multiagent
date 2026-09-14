# GitNexus Engineering Plan
> Task: Repair TravisTorrent into a Proposal-compliant, reproducible data package: exact recovery, lossless normalization, semantic validation, and a deterministic 50,000-build sample.
> Evidence verified at commit 8357dc43c23ae059ed18849fd54418a9ec5918d2; GitNexus index not used because list_repos returned no indexed repository. Refresh skipped because no local runner/index exists and Merge-Bench collection is active. Findings are source-derived fallback findings.
> Evidence provenance schema 2; global dirty digest ebfaeb10f02b009a373709a269206c7d78a5bbeec43bbc2fd434eaaf2c3d7c4d; cited-path manifest 17 sorted entries; exact generated plan path excluded.
>
> Execution requirement: use superpowers:test-driven-development per task and superpowers:verification-before-completion before declaring readiness.
## 1. Objective
Create a generation that cannot pass with the wrong source, dropped fields, ambiguous build/job grain, invalid durations, duplicate jobs, inconsistent aggregation, or non-reproducible sampling.
Readiness has two levels:
1. service_profile_ready: exact bytes verified, all 66 fields preserved, semantic views audited, and exactly 50,000 distinct eligible builds sampled by project size and era.
2. full_delay_ready: measured load/capacity telemetry supports d_r(k), alpha_r, beta_r and C_max, and paired scheduler outcomes support SD_d.
TravisTorrent alone must not be labeled full_delay_ready when those observables are absent.
Acceptance criteria:
- [verified] Lock DOI 10.6084/m9.figshare.19314170.v1, article 19314170 v1, file ID 34303124, final-2017-01-25.csv.gz, 264607174 bytes, SHA-256 d04ad99ddfb2220ca8d7e7fdae63820a853d2b4a022705d46550691471fee0dc.
- [verified] Preserve the ordered 66-column header and every source row in a lossless source-row table.
- [inferred] Sample distinct tr_build_id; never count source job rows as builds.
- [verified] Select exactly 50,000 eligible distinct builds with deterministic strata, inclusion probabilities, seed, reserve order, and project-disjoint folds.
- [inferred] Fail closed per calibration target when required fields are absent.
- [verified] Checksum outputs and reproduce semantic identities/sample membership from the same source hash.
## 2. Current Behaviour
[verified] Proposal/PLAN.md:76-82 requires the standard 2.64M-build release and 50,000 builds stratified by project size/era, excluding missing duration. Lines 142-150 require affine delay and C_max calibration; lines 57 and 220 require SD_d and held-out validation.
[verified] The raw CSV, raw manifest/LATEST, and Travis Parquet files are absent. Historical metadata reports 3,881,992 job rows, 948 projects, 3,209 missing tr_duration rows, and 925,897 distinct non-empty build IDs. The old normalized manifest reports 925,400 builds: 497 IDs are unexplained.
[verified] fetch.py:9-22 selects a preferred filename or the largest CSV gzip from the current article, which cannot prove file ID 34303124.
[verified] normalize.py:17-52 emits only 29/16/12 job/build/project fields from 66 fields. Lines 186-220 require only project and parseable tr_duration. Lines 220-228 count and sum each source row; lines 255-263 retain first metadata and mark every emitted build eligible.
[verified] audit_raw.py:123-153 checks basic CSV shape/missing duration/projects, not semantic IDs, ranges, timestamps, duplicates, or within-build consistency. validate_normalized.py:20-49 checks hashes/counts/source-row and build uniqueness, not scientific semantics.
[verified] Existing tests cover preferred filename, scalar parsing, and era only. Baseline: 8/8 pass with python -B -m unittest tests.test_data_common tests.test_normalizers.
## 3. Relevant Architecture
Source-derived flow:
1. pipeline/fetch_all.py calls Travis fetch and writes dataset_index.json.
2. legacy/audit_raw.py writes raw_data_audit.json.
3. pipeline/normalize_all.py invokes normalize; build_registries consumes travis_projects.
4. maintenance/validate_normalized.py writes normalization_audit.json.
5. Compatibility wrappers preserve documented module commands.
[verified] PyArrow and DuckDB are pinned. Use bounded Parquet batches and disk-backed DuckDB grouping, not an in-memory dictionary for about 925k builds.
Target outputs:
- travis_source_rows.parquet: all 66 raw values, lineage, parse diagnostics.
- travis_jobs.parquet: semantic jobs and duplicate/ambiguity state.
- travis_builds.parquet: one row per auditable build ID.
- travis_projects.parquet: distinct-build project summaries.
- travis_calibration_population.parquet: endpoint-specific eligible builds.
- travis_calibration_sample_50000.parquet: deterministic Proposal sample.
- travis_rejections.parquet: excluded identities/reasons.
- JSON locks for source audit, reconciliation, sample, compliance, and outputs.
## 4. GitNexus Findings
GitNexus fallback is active; no graph/PDG claim is made.
- [verified, source-derived] fetch is called by pipeline/fetch_all.py:19-23 and exposed by a wrapper.
- [verified, source-derived] normalize is called by pipeline/normalize_all.py:104-129; build_registries consumes project output.
- [verified, source-derived] output names are hard-coded at normalize_all.py:118-120 and validate_normalized.py:37-42, so migration updates both.
- [verified, source-derived] only test_data_common.py and test_normalizers.py directly cover current behavior.
- [inferred] Preserve entry points and existing three table names; add source/population/sample/rejection tables and version changed schemas.
Optionally index later with npx gitnexus analyze --index-only --pdg while Merge-Bench I/O is idle, then impact-check fetch, normalize, audit_travistorrent, and validate.
## 5. Statement-Level PDG Findings
PDG unavailable; no edge is inferred.
- [verified] _select_csv controls asset choice; remove largest-file fallback in pinned mode.
- [verified] common.download_file verifies size/optional MD5 before atomic promotion and records SHA-256; add expected SHA-256 before reuse/promotion.
- [verified] year_of accepts any four-digit prefix; strict timestamp parsing must precede era assignment.
- [verified] job eligibility and build accumulation use different guards; replace with endpoint flags and shared reasons.
- [verified] build_acc counts source rows and retains first metadata; deduplicate/check consistency first.
- [verified] validate trusts manifest paths; enforce output-root containment.
## 6. Proposed Changes
### 6.1 Immutable recovery
Modify artifact/src/data/common/__init__.py, existing download_file: accept expected_sha256 and verify cached/temporary files before return or os.replace. Leave mismatched files untouched.
Modify artifact/src/data/sources/travistorrent/fetch.py, existing constants/_select_csv/fetch/main:
- Encode the exact identity in section 1.
- Resolve version-1 metadata; require exact article/version/file ID/name/size agreement.
- Select exact ID plus name; reject zero/multiple matches. No largest-file fallback.
- Reuse only after size/SHA pass. Publish manifest/LATEST only after verification.
- metadata-only reports agreement but cannot point LATEST at unverified data.
Test first: exact accepted; same name/wrong ID rejected; wrong size/hash rejected; valid cache reused; failed fetch leaves LATEST unchanged.
### 6.2 Versioned schema
Add artifact/src/data/sources/travistorrent/schema.py:
- ordered 66-field header;
- per-field level, unit, null tokens, typed projection, endpoint requirement;
- Arrow schemas for all target tables;
- unchanged raw values plus additive typed columns;
- stable reasons for missing IDs, invalid/negative duration, invalid timestamp, duplicate job, conflicting build metadata, incomplete matrix, and missing load telemetry;
- normalization schema v2.
### 6.3 Deep raw audit
Expand artifact/src/data/legacy/audit_raw.py, existing audit_travistorrent:
- verify hash/size/header before scan and decode strictly;
- count nulls for every field, malformed rows, invalid/negative durations, timestamp failures, missing IDs, duplicate/conflicting job keys, and distinct IDs;
- use bounded on-disk DuckDB for exact groups;
- check build_id dependencies: project, number, API duration, status, commits, start time, reported matrix;
- reconcile historical counts and all downstream exclusions;
- separate integrity_pass from semantic_status.
### 6.4 Lossless source rows
Refactor artifact/src/data/sources/travistorrent/normalize.py, existing schemas/parsers/year_of/iter_csv/_project_pass/normalize:
- strict documented timestamps and timezone state;
- finite non-negative duration eligibility;
- all 66 original values plus row ID/source hash/typed projections/parser states/reasons;
- source-row conservation and deterministic content digest;
- no errors="replace";
- bounded batches and run-specific staging promoted only after validation.
### 6.5 Correct semantic views
In the same normalizer:
- semantic job requires build_id and job_id;
- retain duplicates in source rows; canonicalize only semantically identical duplicates; quarantine conflicts;
- preserve tr_jobs, build/previous build, original commit, pushed/start timestamps, analyzer/framework/test flags/counts, and duration components;
- rename tr_duration projection api_build_duration_seconds; accept build value only when repeats agree under a documented rule;
- treat tr_log_buildduration as per-job script duration; sum unique jobs only as script_worker_seconds_sum, never elapsed;
- separate observed distinct jobs and reported matrix count; add matrix status;
- retain status sets/conflict flags; never select first-row metadata silently;
- emit build_elapsed_seconds only from defensible start/finish fields; otherwise elapsed/congestion eligibility false;
- compute project means over distinct builds; name row-weighted statistics explicitly;
- derive contemporaneous size without future maximum leakage;
- group with DuckDB.
Endpoint flags: eligible_api_build_profile, eligible_script_service_profile, eligible_elapsed_profile, eligible_congestion_fit, eligible_proposal_sample, each with reasons/counters.
### 6.6 Deterministic 50,000-build sample
Add artifact/src/data/sources/travistorrent/sample.py and artifact/src/data/sample_travistorrent.py:
- distinct build_id unit from validated population;
- require project, strict era, size, and preregistered duration;
- nine size x era cells;
- exactly 50,000 via deterministic largest-remainder proportional allocation, minimum 100 per non-empty cell where feasible;
- rank by SHA-256(source_sha | seed | build_id), not row order;
- record population/target/realized/probability/weight/reserve;
- assign train/validation/test by deterministic balanced project partition; no project crosses folds;
- integrate after population validation in the existing normalize command.
### 6.7 Validation and Proposal gates
Add artifact/src/data/sources/travistorrent/validate.py for schemas, conservation, keys, FKs, ranges, timestamps, dependencies, folds, sample reconstruction, and build/rejection reconciliation.
Expand artifact/src/data/maintenance/validate_normalized.py, existing distinct_count/validate:
- enforce path containment;
- assert exactly 50k sample rows and IDs;
- independently recompute strata/membership;
- explain the 497-ID difference exactly;
- statuses pass/pass_with_quarantine/blocked;
- proposal_compliance.json rows for exact release, population unit/count, 50k, strata, duration exclusion, held-out projects, alpha/beta, C_max, SD_d;
- block alpha/beta/C_max without enqueue/start/finish, observed k, queue, worker/pool, and capacity;
- block SD_d without paired scheduler throughput differences;
- never infer C_max from tr_jobs or SD_d from duration variance.
### 6.8 Orchestration, docs, metadata
Modify pipeline/normalize_all.py, existing normalize/build_registries: wire source -> views -> validation -> sample -> final validation -> atomic publication. Preserve project/language/job_rows compatibility. Record source hash, schema/runtime, seed, lineage, rules, and reconciliation.
Update DATA.md and NORMALIZATION.md with exact restore commands, table grain, duration meanings, reasons, and readiness.
Refresh only after success: raw_data_audit.json, normalization_manifest.json, normalization_audit.json, validation_findings.json, travistorrent_reconciliation.json, travistorrent_sample_manifest.json, proposal_compliance.json.
### 6.9 Supplemental full-readiness data
Add artifact/data/metadata/travistorrent_telemetry_contract.json requiring request/workload/repository, enqueue/start/finish, attempt, configured/available capacity, running/queued counts, worker/pool, cache, profile, status, timeout/censoring, and host-pressure fields.
If no authoritative companion source exists, collect the controlled pilot from docs/research/delay-function-evaluation-plan.md. Keep modern telemetry separate and join only through an explicit profile mapping. Full readiness requires adjacent-k repetitions, multiple capacities, held-out workloads, and paired scheduler outcomes.
## 7. Implementation Sequence
1. Fetch TDD: identity/hash/atomicity tests; extend download_file; pin source; metadata-only check. Gate: all identity dimensions match.
2. Schema/audit TDD: temporary gzip fixtures for valid, missing ID, negative/non-finite duration, bad timestamp, duplicate/conflict, malformed width, invalid UTF-8; implement and run full audit.
3. Source-layer TDD: prove 66-cell round-trip, row IDs/conservation digest, strict decode, transactional cleanup; materialize full source rows.
4. Semantic-view TDD: cover known synthetic bugs; implement flags/canonical jobs/disk-backed aggregation; close 925897-to-output reconciliation.
5. Sample TDD: exact size/IDs/allocation/order/weights/reserves/insufficient population/project folds; run twice and compare.
6. Validation TDD: break each invariant; implement compliance/readiness; verify absent telemetry blocks full readiness.
7. Production recovery: check host headroom; download temporary exact bytes; audit; process a new generation; validate; atomically publish. Never replace good state on failure.
8. Proposal reconciliation: resolve “2.64M builds” authoritatively. Pin a matching snapshot separately if it exists; never concatenate releases. Otherwise revise manuscript in a separate task.
9. Reproducibility: full tests; rebuild to a disposable second root; compare identities/schemas/counts/sample IDs/parameters; refresh metadata once.
## 8. Test Strategy
Update test_data_common.py and test_normalizers.py. Add:
- test_travistorrent_fetch.py: source drift, corruption, atomic LATEST.
- test_travistorrent_audit.py: header, encoding, IDs, duplicates, conflicts.
- test_travistorrent_normalize.py: 66 fields, conservation, quarantine, duration scope, aggregation.
- test_travistorrent_sample.py: exact deterministic 50k, strata, weights, reserves, folds.
- test_travistorrent_validate.py: broken invariants and readiness transitions.
Use TemporaryDirectory fixtures; mock network; keep one opt-in metadata-only integration test.
Verified commands from artifact:
~~~powershell
python -B -m unittest tests.test_data_common tests.test_normalizers
python -B -m unittest discover -s tests -p "test_*.py"
python -m src.data.fetch_travistorrent --output-root data/raw --metadata-only
python -m src.data.fetch_travistorrent --output-root data/raw
python -m src.data.audit --raw-root data/raw --metadata-root data/metadata
python -m src.data.normalize --raw-root data/raw --output-root data/normalized --metadata-root data/metadata
python -m src.data.validate_normalized --metadata-root data/metadata
~~~
Full assertions: locked hash/header; CSV rows equal source rows; gap-free source IDs; build/rejection conservation; finite non-negative eligible durations; unique-or-quarantined jobs; exact 50k distinct sample; project-disjoint folds; reproducible membership.
## 9. Risk and Impact Analysis
- Unit drift: 3.88M job rows and 925897 build IDs do not match 2.64M. Block until reconciled.
- Duration conflation: API build and log script duration differ. Use source-specific names.
- False completeness: structural all_checks_pass is not Proposal readiness.
- Source drift: latest article may yield wrong bytes.
- Resource contention: 3.88M x 66 can compete with Merge-Bench. Bound memory/spill/workers, enforce disk floor, avoid performance pilots under background load.
- Dirty worktree: preserve unrelated changes; never clean/reset Merge-Bench paths.
- Compatibility: migrate build_registries and wrappers with schemas.
- Metadata safety: publish tracked reports only after validation.
Record input hashes, counters, reasons, runtime, peak RSS/spill, and stage status. Transformation runtime is operational, not CI-delay evidence.
## 10. Files Expected to Change
| File | Symbols/area | Reason |
| --- | --- | --- |
| artifact/src/data/common/__init__.py | download_file | SHA guard |
| artifact/src/data/sources/travistorrent/fetch.py | constants, _select_csv, fetch, main | exact recovery |
| artifact/src/data/sources/travistorrent/schema.py | new | 66-field/v2 schemas |
| artifact/src/data/legacy/audit_raw.py | audit_travistorrent | semantic audit |
| artifact/src/data/sources/travistorrent/normalize.py | schemas/parsers/_project_pass/normalize | lossless views |
| artifact/src/data/sources/travistorrent/sample.py | new | 50k sample |
| artifact/src/data/sample_travistorrent.py | new | CLI wrapper |
| artifact/src/data/sources/travistorrent/validate.py | new | semantic checks |
| artifact/src/data/pipeline/normalize_all.py | normalize/build_registries | orchestration |
| artifact/src/data/maintenance/validate_normalized.py | distinct_count/validate | Proposal gates |
| artifact/tests/test_data_common.py; test_normalizers.py | existing | regressions |
| artifact/tests/test_travistorrent_*.py | new | full contract |
| artifact/DATA.md; artifact/NORMALIZATION.md | docs | recovery/schema/readiness |
| artifact/data/metadata/*.json | generated | evidence locks |
Proposal files are evidence inputs; manuscript edits are separate.
## 11. Reusable Implementation Context
~~~yaml
implementation_context:
  task_summary: "Recover exact TravisTorrent, preserve all fields, correct semantic views, sample deterministic 50k builds, and gate Proposal readiness."
  acceptance_criteria:
    - "Exact v1/file 34303124/name/size/SHA verified."
    - "All 66 fields and every source row preserved."
    - "Explicit job/build/project grain, duplicate/conflict/duration semantics."
    - "Exactly 50k eligible distinct builds by size/era with project folds."
    - "All counts/exclusions reconcile."
    - "C_max and SD_d blocked without supplemental evidence."
  evidence_provenance:
    schema_version: 2
    head_commit: "8357dc43c23ae059ed18849fd54418a9ec5918d2"
    generated_plan_path: "docs/plans/2026-09-11-gitnexus-plan-repair-travistorrent-dataset.md"
    global_dirty_digest:
      algorithm: "sha256"
      canonicalization: "gitnexus-evidence-provenance-v2 NUL-framed UTF-8 records"
      value: "ebfaeb10f02b009a373709a269206c7d78a5bbeec43bbc2fd434eaaf2c3d7c4d"
    cited_path_manifest:
      - {path: "Proposal/PLAN.md", object_kind: {head: regular, index: regular, worktree: regular, untracked: absent}, state: clean, rename_from: null, rename_to: null, head_digest: "sha256:46d88e6e810980328c33a5031f5dce74413df79e30d5174810cfee374a0ded6e", index_digest: "sha256:46d88e6e810980328c33a5031f5dce74413df79e30d5174810cfee374a0ded6e", worktree_digest: "sha256:8defef1ce4eaaaeba23289a97a7cc740ab2a3c7918d7a70b350435968404f5d8", untracked_digest: absent}
      - {path: "artifact/DATA.md", object_kind: {head: regular, index: regular, worktree: regular, untracked: absent}, state: clean, rename_from: null, rename_to: null, head_digest: "sha256:639f20beb81aa54143d61d24646e7d3bbf06c1ed57908473089cab02bca05a42", index_digest: "sha256:639f20beb81aa54143d61d24646e7d3bbf06c1ed57908473089cab02bca05a42", worktree_digest: "sha256:3c61b58f8158dd474b49a6034833308c299940ed04baedacb0b2209de7a923cc", untracked_digest: absent}
      - {path: "artifact/NORMALIZATION.md", object_kind: {head: regular, index: regular, worktree: regular, untracked: absent}, state: clean, rename_from: null, rename_to: null, head_digest: "sha256:f4165d5dcf1ab7b6ca3a91191d2a8ff0957aed51b24ddda8c839512088a6ac94", index_digest: "sha256:f4165d5dcf1ab7b6ca3a91191d2a8ff0957aed51b24ddda8c839512088a6ac94", worktree_digest: "sha256:f3047873d2d4f732f49a4970d07d2b4bb39594940cc7ec18524673168ec8c864", untracked_digest: absent}
      - {path: "artifact/data/metadata/normalization_audit.json", object_kind: {head: regular, index: regular, worktree: regular, untracked: absent}, state: clean, rename_from: null, rename_to: null, head_digest: "sha256:4142aa1a1e7ade037204c6d2c3b501ab8587a84793620737a7f523a022a29698", index_digest: "sha256:4142aa1a1e7ade037204c6d2c3b501ab8587a84793620737a7f523a022a29698", worktree_digest: "sha256:18a0e21d3160185a26156596f5d624e7d7315b9d9ee772959d70768d6006fa34", untracked_digest: absent}
      - {path: "artifact/data/metadata/normalization_manifest.json", object_kind: {head: regular, index: regular, worktree: regular, untracked: absent}, state: clean, rename_from: null, rename_to: null, head_digest: "sha256:82ccbbc2aee4aa62319434a0f13d3af1da57237d4eac2a9bb6ea1432922bcf55", index_digest: "sha256:82ccbbc2aee4aa62319434a0f13d3af1da57237d4eac2a9bb6ea1432922bcf55", worktree_digest: "sha256:2316d5afe70479da02285454c390254551141cb586c794d9718a3ab4415dedd5", untracked_digest: absent}
      - {path: "artifact/data/metadata/raw_data_audit.json", object_kind: {head: regular, index: regular, worktree: regular, untracked: absent}, state: clean, rename_from: null, rename_to: null, head_digest: "sha256:e44d0ecd130036ff701ff9f44ef1635ef2933bc4f38ef12b61ef4ded4778281f", index_digest: "sha256:e44d0ecd130036ff701ff9f44ef1635ef2933bc4f38ef12b61ef4ded4778281f", worktree_digest: "sha256:896509586a24f5fdc9db6b7080dc6ec7bb13001cf34ab8308c43d2d80ddbe92f", untracked_digest: absent}
      - {path: "artifact/data/metadata/validation_findings.json", object_kind: {head: regular, index: regular, worktree: regular, untracked: absent}, state: clean, rename_from: null, rename_to: null, head_digest: "sha256:07f0b3dc072220a4545b82b1159bc536351008fc39dd88f476f9a27c8346673c", index_digest: "sha256:07f0b3dc072220a4545b82b1159bc536351008fc39dd88f476f9a27c8346673c", worktree_digest: "sha256:56220e55e388bc0ee116dbe64634471686702e9e464dca140689c5a360b2d0af", untracked_digest: absent}
      - {path: "artifact/requirements-data.txt", object_kind: {head: regular, index: regular, worktree: regular, untracked: absent}, state: clean, rename_from: null, rename_to: null, head_digest: "sha256:e27ec8fa8d15a73a217c8f74bfac56df5b9b5313c581d711efca0bbb9fc91cce", index_digest: "sha256:e27ec8fa8d15a73a217c8f74bfac56df5b9b5313c581d711efca0bbb9fc91cce", worktree_digest: "sha256:3693dca0bc47c06f440dab6ddafc3342b8427daa6fefba855138fd111051c06f", untracked_digest: absent}
      - {path: "artifact/src/data/common/__init__.py", object_kind: {head: regular, index: regular, worktree: regular, untracked: absent}, state: clean, rename_from: null, rename_to: null, head_digest: "sha256:6d99f8714501a3794ccdb66bf60a5936bf817446cad4148b0e55cfa90cb60509d", index_digest: "sha256:6d99f8714501a3794ccdb66bf60a5936bf817446cad4148b0e55cfa90cb60509d", worktree_digest: "sha256:04f015bc545a7d063f003e0b74b9f268a2074705e1f871fea52e7e963592164f", untracked_digest: absent}
      - {path: "artifact/src/data/legacy/audit_raw.py", object_kind: {head: regular, index: regular, worktree: regular, untracked: absent}, state: clean, rename_from: null, rename_to: null, head_digest: "sha256:a45958b31237c667a390da55e6bd9d0e1cec4a9897e9682ce333f339e38407d2", index_digest: "sha256:a45958b31237c667a390da55e6bd9d0e1cec4a9897e9682ce333f339e38407d2", worktree_digest: "sha256:ea01474d1f3463a7249c4b25cd3c9d2f56429c4096147742a6067be354623736", untracked_digest: absent}
      - {path: "artifact/src/data/maintenance/validate_normalized.py", object_kind: {head: regular, index: regular, worktree: regular, untracked: absent}, state: clean, rename_from: null, rename_to: null, head_digest: "sha256:3bb927e07d8983bfdc3ac851acd176bb06b5ce8c61d3a359f9681b19c0331655", index_digest: "sha256:3bb927e07d8983bfdc3ac851acd176bb06b5ce8c61d3a359f9681b19c0331655", worktree_digest: "sha256:2ba8d628225de6cac4ba98146ebb474b85cadfc6135ad5977da0bb1468831ca9", untracked_digest: absent}
      - {path: "artifact/src/data/pipeline/normalize_all.py", object_kind: {head: regular, index: regular, worktree: regular, untracked: absent}, state: clean, rename_from: null, rename_to: null, head_digest: "sha256:d6f2d3d41f623f48d56488eb640979a49b58c7fb6f448ac304a9bc0f9e67ad85", index_digest: "sha256:d6f2d3d41f623f48d56488eb640979a49b58c7fb6f448ac304a9bc0f9e67ad85", worktree_digest: "sha256:73462e0f516a4cefe1c18567984b3215bdf5d67b3d2f2037684e9573a431a93e", untracked_digest: absent}
      - {path: "artifact/src/data/sources/travistorrent/fetch.py", object_kind: {head: regular, index: regular, worktree: regular, untracked: absent}, state: clean, rename_from: null, rename_to: null, head_digest: "sha256:fcb97ef7065562c3eb7d4b524dffa12a544aeb34ce356db3d573fee37b37b043", index_digest: "sha256:fcb97ef7065562c3eb7d4b524dffa12a544aeb34ce356db3d573fee37b37b043", worktree_digest: "sha256:6e9421923571dce009205dc50391c4a8c2fc838456f99266a370e9028eba339d6", untracked_digest: absent}
      - {path: "artifact/src/data/sources/travistorrent/normalize.py", object_kind: {head: regular, index: regular, worktree: regular, untracked: absent}, state: clean, rename_from: null, rename_to: null, head_digest: "sha256:cbc0df684db45aff5f65c2a558a26e4ce3653daaca5c48fc7caa81723caf74a7a", index_digest: "sha256:cbc0df684db45aff5f65c2a558a26e4ce3653daaca5c48fc7caa81723caf74a7a", worktree_digest: "sha256:b861da4ffb9330ca41a3ba46880cd8d11f61066e49ef38bd36fcdc893c609cf3", untracked_digest: absent}
      - {path: "artifact/tests/test_data_common.py", object_kind: {head: regular, index: regular, worktree: regular, untracked: absent}, state: clean, rename_from: null, rename_to: null, head_digest: "sha256:75074c84bbe2ce96cf7a87e5b076f871caff6a144c3220c2cf93673cb3b44f84", index_digest: "sha256:75074c84bbe2ce96cf7a87e5b076f871caff6a144c3220c2cf93673cb3b44f84", worktree_digest: "sha256:93891da710005c0d864910734ec182926395b26121728a2e3011a210ec090e09", untracked_digest: absent}
      - {path: "artifact/tests/test_normalizers.py", object_kind: {head: regular, index: regular, worktree: regular, untracked: absent}, state: clean, rename_from: null, rename_to: null, head_digest: "sha256:6c6fe6ff801c2a4eaf6c27b703c07dcd67156c46e18084719b00eb018d591d5f", index_digest: "sha256:6c6fe6ff801c2a4eaf6c27b703c07dcd67156c46e18084719b00eb018d591d5f", worktree_digest: "sha256:b7b926cc2a2c21f83494459c32d45129562931dcd9fc17c4a8bfd10fc9f357a7", untracked_digest: absent}
      - {path: "docs/research/delay-function-evaluation-plan.md", object_kind: {head: absent, index: absent, worktree: absent, untracked: regular}, state: untracked, rename_from: null, rename_to: null, head_digest: absent, index_digest: absent, worktree_digest: absent, untracked_digest: "sha256:a1f742b51a6beedefada858e4cc079730d4fe159434a80a268954530c989a2e4"}
  primary_symbols:
    - {symbol: "fetch", file: "artifact/src/data/sources/travistorrent/fetch.py", lines: "25-91", role: "source recovery"}
    - {symbol: "audit_travistorrent", file: "artifact/src/data/legacy/audit_raw.py", lines: "123-153", role: "raw audit"}
    - {symbol: "normalize", file: "artifact/src/data/sources/travistorrent/normalize.py", lines: "166-279", role: "semantic tables"}
    - {symbol: "validate", file: "artifact/src/data/maintenance/validate_normalized.py", lines: "20-102", role: "gates"}
  related_symbols:
    - {symbol: "download_file", relationship: "called by fetch", relevance: "checksum boundary"}
    - {symbol: "_select_csv", relationship: "called by fetch", relevance: "asset identity"}
    - {symbol: "_project_pass", relationship: "called by normalize", relevance: "weighting"}
    - {symbol: "build_registries", relationship: "consumes project output", relevance: "compatibility"}
  execution_path: ["fetch/index", "raw audit", "source rows", "semantic views", "sample", "validation", "atomic publication"]
  pdg_constraints:
    - {description: "PDG unavailable; no edges inferred", affected_statements: [], implementation_consequence: "Re-index and impact-check later."}
  architectural_patterns:
    - {pattern: "compatibility wrappers", example_location: "artifact/src/data/fetch_travistorrent.py", usage_guidance: "Keep commands stable."}
    - {pattern: "atomic promotion", example_location: "artifact/src/data/common/__init__.py:38-77", usage_guidance: "Do not weaken."}
    - {pattern: "manifest locks", example_location: "artifact/src/data/pipeline/normalize_all.py:131-163", usage_guidance: "Publish after validation."}
  files_to_modify:
    - {file: "artifact/src/data/common/__init__.py", symbols: ["download_file"], intended_change: "SHA guard"}
    - {file: "artifact/src/data/sources/travistorrent/fetch.py", symbols: ["_select_csv", "fetch"], intended_change: "exact pin"}
    - {file: "artifact/src/data/legacy/audit_raw.py", symbols: ["audit_travistorrent"], intended_change: "semantic audit"}
    - {file: "artifact/src/data/sources/travistorrent/normalize.py", symbols: ["year_of", "_project_pass", "normalize"], intended_change: "lossless v2/views"}
    - {file: "artifact/src/data/pipeline/normalize_all.py", symbols: ["normalize", "build_registries"], intended_change: "wire outputs"}
    - {file: "artifact/src/data/maintenance/validate_normalized.py", symbols: ["distinct_count", "validate"], intended_change: "Proposal gates"}
    - {file: "artifact/src/data/sources/travistorrent/schema.py", symbols: [], intended_change: "new schemas"}
    - {file: "artifact/src/data/sources/travistorrent/sample.py", symbols: [], intended_change: "new sample"}
    - {file: "artifact/src/data/sources/travistorrent/validate.py", symbols: [], intended_change: "new checks"}
  tests:
    - {file: "artifact/tests/test_travistorrent_fetch.py", scenarios: ["exact accepted", "drift rejected", "LATEST atomic"]}
    - {file: "artifact/tests/test_travistorrent_audit.py", scenarios: ["66 fields", "anomalies counted"]}
    - {file: "artifact/tests/test_travistorrent_normalize.py", scenarios: ["all fields", "quarantine", "duration scope"]}
    - {file: "artifact/tests/test_travistorrent_sample.py", scenarios: ["deterministic 50k", "project folds"]}
    - {file: "artifact/tests/test_travistorrent_validate.py", scenarios: ["invariant blocks", "telemetry readiness"]}
  verification_commands:
    - "cd artifact && python -B -m unittest discover -s tests -p \"test_*.py\""
    - "cd artifact && python -m src.data.fetch_travistorrent --output-root data/raw"
    - "cd artifact && python -m src.data.audit --raw-root data/raw --metadata-root data/metadata"
    - "cd artifact && python -m src.data.normalize --raw-root data/raw --output-root data/normalized --metadata-root data/metadata"
    - "cd artifact && python -m src.data.validate_normalized --metadata-root data/metadata"
  risks: ["population-unit mismatch", "missing congestion telemetry", "host contention", "v1 compatibility"]
  assumptions:
    - "Verify exact remote file remains downloadable."
    - "Verify at least 50k builds survive chosen endpoint."
    - "Inspect tr_jobs encoding."
    - "Verify disk/RAM headroom."
  open_questions:
    - "Which artifact matches the 2.64M-build wording?"
    - "Which duration endpoint is primary?"
    - "Companion telemetry or controlled pilot?"
  avoid:
    - "Do not count jobs as builds."
    - "Do not sum repeated tr_duration as elapsed."
    - "Do not infer C_max or SD_d."
    - "Do not clean unrelated Merge-Bench work."
    - "Do not publish before validation."
~~~
## 12. Assumptions and Open Questions
Confirmed: [verified] payload absent; historical v1/66-field lock exists; current normalization is selected-field; current validation is structurally insufficient; focused tests pass but miss aggregation.
Re-verify: [assumed] exact file remains downloadable; [assumed] 50k builds survive the selected endpoint; [assumed] tr_jobs encoding is stable; [assumed] DuckDB fits a declared host budget.
Open:
1. Resolve 2.64M builds versus 3.88M job rows and 925897 IDs.
2. Preregister API-build or per-job script duration.
3. Choose companion telemetry or controlled pilot.
4. Use exact parsed equality for repeated API duration unless source precision proves a tolerance.
Deferred: coefficient fitting, scheduler experiments, manuscript edits, GitNexus indexing.
## 13. Definition of Done
- Exact source bytes pass identity/hash.
- Raw audit verifies all 66 ordered fields and semantic counters.
- Source-row table preserves every row/value.
- All semantic tables have explicit grain/version.
- Invalid, duplicate, conflicting, and incomplete records are classified and reconciled.
- Duration names distinguish API build, script service, worker-seconds, elapsed, and queue delay.
- Exactly 50k distinct eligible builds are reproducibly sampled by size/era with weights, reserves, and project folds.
- Two runs reproduce identities and sample membership.
- Focused and full tests pass.
- Proposal requirements have individual statuses.
- The 2.64M discrepancy is resolved or blocks publication.
- service_profile_ready is evidence-backed.
- full_delay_ready requires real k/capacity telemetry and paired scheduler outcomes; otherwise false with acquisition actions.
- Unrelated Merge-Bench work remains untouched.