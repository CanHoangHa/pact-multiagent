# Merge-Bench v2 pipeline design

Version: `mergebench-v2/0.1.0`; schema: `pact.mergebench-v2/1`.

## Scope and source accounting

The sole authoritative universe is the audited official `merges.tar.gz`
release: 12,331 cases. `source.py` validates the official member/row identity
and recomputes the published `content_hash` and `case_id` algorithm. The
source ledger has exactly one row per source case and every row must finish in
one terminal status. Legacy queues and recovered artifacts are regression
evidence only.

## Streaming architecture and stages

The original clone-all-first flow is intentionally removed. The v2 adapter
processes one bounded repository at a time: hydrate → discover compatible
merges → reproduce conflicts → extract blocks/resolutions → capture
provenance → apply Builder transformation → run all PACT enrichment → validate
and materialize → mark cache evictable. All stages are repository-scoped: source inventory, provenance, Git hydration,
replay, hunk extraction, N50/co-change, static analysis, test/coverage,
quality, and finalization. A repository transaction is created under
`staging/<repo_uid>/<run_id>/`; all seven data tables, audit, and manifest are
written there. Promotion is possible only after G0-G7 pass and is a rename to
`completed/<repo_uid>/`. Failed transactions are recorded under `failed/`.

Non-terminal states are `PENDING`, `RUNNING`, `RETRY_WAIT`, and `LEASED`.
Terminal statuses are `COMPLETE`, `UNRESOLVED_PROVENANCE`,
`PROVENANCE_AMBIGUOUS`, `MISSING_GIT_OBJECT`, `REPLAY_MISMATCH`,
`AST_UNSUPPORTED`, `STATIC_ANALYSIS_FAILED`, `BUILD_UNAVAILABLE`,
`TEST_FAILED`, `COVERAGE_FAILED`, `TERMINAL_REPOSITORY`, and
`OTHER_VERIFIED_TERMINAL`. Infrastructure retries are bounded and semantic
failures are terminal.

## Schemas and graph contract

`schemas.py` and `streaming.py` define `cases`, `hunks`, `history_n50`, `cochange_features`,
`resources`, `edges`, `test_coverage`, `case_status`, and
`repository_status`. Resources are FILE, SYMBOL, or TEST. Edges are IMPORT,
CALL, COCHANGE, or COVERAGE. Edge evidence and frequencies are retained;
PACT weights are deliberately absent because no approved formula exists.
Primary keys and foreign keys are checked by the quality gates.

## Quality gates

- **G0_SOURCE:** 12,331 rows, unique identity, reproducible hashes.
- **G1_PROVENANCE:** verified repository, merge, both parents, and file;
  ambiguous/candidate mappings cannot pass.
- **G2_GIT_VERIFY:** repository and required objects/trees exist.
- **G3_REPLAY:** historical conflict and developer resolution agree.
- **G4_HUNK_N50:** valid hunks, one-to-one hunk/co-change, N50 bounded before
  cutoff, no future leakage.
- **G5_STATIC_ANALYSIS:** snapshot, files, symbols, imports, and calls.
- **G6_TEST_COVERAGE:** discovered tests and verified coverage relationships.
- **G7_FINAL:** null, key, referential, checksum, version, and temporal checks.

## Concurrency and locking

`SupervisorConfig` exposes the initial limits: 8 logical workers, 4 active
repositories, 4 Git network slots, 4 CPU analysis slots, 2 heavy filesystem
slots, and 1 build/test slot. The supervisor parallelizes repositories, not
cases. `LeaseBook` protects short lease operations; handlers must acquire
stage-specific semaphores for expensive work. Global locks must never surround
Git, traversal, replay, parsing, build, test, coverage, or deletion.

## Storage and cache

The explicit ephemeral cache namespace is:

```text
artifact/mergebench_v2/cache/
├── git/
├── worktrees/
├── build/
└── parser/
```

It is reconstructible and never canonical research data. Git cache policy defaults to a 100 GiB ceiling and 20 GiB safety floor. Bare,
partial/blobless caches are preferred, with targeted hydration. Eviction is
allowed only when artifact completion, gate status, checksums, materialized
Git evidence, and `cache_safe_to_evict` are all true. Eviction must use lease
check and quarantine before deletion; no global cleanup is implemented.

## Failure taxonomy and optional legacy regression

`git_cache.FailureClass` includes transient network/rate-limit/cache failures,
missing objects, provenance/replay/AST/build/test/coverage failures, terminal
repository, and internal error. Only transient classes are retryable.
Legacy rows may be compared on provenance, hunk/resolution hashes, N50 counts,
and co-change evidence; outcomes are AGREE, DISAGREE, LEGACY_ONLY, or V2_ONLY.
This comparison is optional and is not a prerequisite for v2 smoke correctness;
legacy artifacts may be unavailable. V2 correctness is established by
deterministic internal invariants: authoritative source identity, deterministic
provenance verification, replay reproduction of stored conflict/resolution
evidence, and mandatory final structural, temporal, referential, and checksum
validation.

## Builder ordering and finalization

`ordering.py` reconstructs the Builder ordering by repository/merge commit,
conflicted-file path, file index, block index, and sorted conflict filenames.
`streaming.py` captures provenance before the lossy `question`/`answer`
conversion and reproduces the exact Builder `QUERY_PROMPT` transformation.
`finalizer.py` consumes completed artifacts only and never accesses Git or
performs enrichment. It joins exact question/answer fingerprints only after
duplicate multiplicity and deterministic ordering are proven; otherwise the
group is ambiguous. Official split/member/row identity is assigned from the
authoritative 12,331-case source.

## Smoke and legacy policy

The first smoke is bounded discovery over a small selection from the official
Builder candidate metadata. A no-match repository is not automatically a
failure. Legacy comparison is optional and never blocks v2 correctness. The
smoke has explicit repository, wall-time, network-slot, and cache limits and
does not imply that provenance has been verified before reproduction.

## Final accounting invariant

Finalization must prove:

`12,331 = COMPLETE + every explicit terminal/non-complete status`.

No final table reads staging directly. A source case with any missing
mandatory field stays outside `final/` and appears exactly once in the status
ledger with its failure class.

## Official release input scope (audit 2026-09-04)

The pinned release-input audit found 12 CSV artifacts represented by the
official archive: 11,200 selected rows and 11,180 normalized unique repository
candidates (20 cross-language duplicate rows). The earlier 10,200 figure was
under-counted because the local C# CSV was a `404: Not Found` placeholder; its
1,000-row pinned Builder input was verified read-only from GitHub.

This is a Builder input universe, not the final contributing-repository count.
The exact single-invocation recipe remains inconclusive: the pinned
`build_all_datasets.sh` has only C# and JavaScript enabled, while the archive
contains all 12 partition outputs. Production scope must therefore use the
scope audit artifacts and resolve this orchestration discrepancy before any
broad execution.
