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

`SupervisorConfig.provenance_pass(...)` is the approved profile for the 16 GiB
host: 4 logical workers, 2 active repositories, 2 Git network slots, 2 CPU
analysis slots, 1 heavy filesystem slot, and 0 build/test slots. The profile
uses a 12 GiB RAM soft limit, 14 GiB hard limit, 1 GiB Parquet/DuckDB budget,
60 GiB cache ceiling, and 25 GiB disk safety floor. At the soft limit no new
repository is scheduled; at the hard limit active work is checkpointed and
paused. The supervisor parallelizes repositories, not cases. `LeaseBook`
protects short lease operations; handlers must acquire stage-specific
semaphores for expensive work. Global locks must never surround Git,
traversal, replay, parsing, build, test, coverage, or deletion.

The non-executing command
`python -m src.data.mergebench_v2.cli plan --run-id <id>` reads the pinned
partition input CSVs and writes a JSON manifest. It does not invoke a replay,
Git hydration, enrichment handler, or production worker.
Each input must contain a `repository` column and at least one repository row;
an HTTP placeholder such as `404: Not Found` is a hard input error and cannot
be represented as zero candidates.

The bounded replay command accepts explicit hydrated local repositories:
`python -m src.data.mergebench_v2.cli replay --repo-path <path>
--repository <owner/name> --language <language> --worktree-root <path>
--output <path>`. It discovers two-parent merges, reproduces them in a
detached worktree, extracts conflict blocks, reads the resolution from the
recorded merge commit, and optionally annotates exact official fingerprints
from `--source-parquet`. Passing `--fetch-pr-refs` explicitly fetches
`refs/pull/*/head` into `refs/remotes/origin/pull/*` before discovery; the
fetch command and discovered containing refs are retained in the result
audit. Missing objects are terminal evidence unless the operator explicitly
opts into `--allow-unfiltered-fallback`.

An existing JSON replay result can be promoted without Git access with
`python -m src.data.mergebench_v2.cli promote --input <replay.json>
--output <promoted.json> --source-parquet <official_cases.parquet>`. This
operation only recomputes exact fingerprint assignment and, for old
block-only results, derives candidate hunk rows from the already stored raw
conflict text. The input artifact is never overwritten.

Each new replay result also contains a `hunks` collection. A hunk is a single
valid Git conflict-marker block and retains `ours_content`, `theirs_content`,
the raw marker block, one-based inclusive line ranges in the replayed
conflict file, and independent SHA-256 values. The stable `candidate_key` and
`hunk_key` use repository, merge commit, file, and hunk index; they do not
depend on `case_id`. Therefore a candidate with no exact official match is
not discarded: it remains available for a later promotion pass. Such a row
has `case_id: null`, `mapping_status: NO_OFFICIAL_MATCH`, and
`provenance_verified: false`.

Replay metadata records `branch_ref`/`branch_refs`, the parent-1 cutoff
commit and timestamp, `resolution_commit`, the actual `merge_exit_code`, and
the scope of the replay verification. These fields are candidate evidence;
they do not by themselves establish official Merge-Bench case provenance.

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

## Bounded Git replay batch

`replay_batch.py` runs explicit local Git checkouts through the bounded
`PartitionScheduler`: repositories may run concurrently, while merge
candidates inside each repository remain serial. It validates the manifest,
checks the approved RAM/disk guard before scheduling, removes temporary
worktrees, and writes one atomic result per repository. Re-running with the
same compatible run identity resumes completed repository results instead of
duplicating them. The overnight manifest prepared for the current machine is
`mergebench_v2/manifests/replay_overnight_004.json`.

Run from `artifact/` with the project virtualenv:

```bash
/tmp/pact-mergebench-venv/bin/python -m src.data.mergebench_v2.cli batch-replay \
  --manifest mergebench_v2/manifests/replay_overnight_004.json \
  --output-root mergebench_v2/audits/replay_overnight_004 \
  --source-parquet mergebench_v2/00_source/official_cases.parquet \
  --max-merges 100 \
  --timeout-seconds 300
```

The prepared manifest contains five repositories and at most 500 inspected
merges. `BATCH_PAUSED_RESOURCE_GUARD` means the scheduler stopped submitting
new repositories while active work was allowed to finish. Re-running validates
manifest/config/source/snapshot identity and resumes only compatible
per-repository JSON artifacts; incompatible artifacts are replayed again.
This batch remains a bounded Git replay audit and does not establish full
12,331-case official provenance.

## Native runtime separation and checkpoint invariants (2026-09-10)

For production callers, pass independent runtime roots:

```text
Git/cache:  <git_root>/<repository_uid>
Worktrees:  <worktree_root>/<repository_uid>/<merge_index>_<merge_sha_prefix>
Artifacts:  <output_root>/repositories/ and <output_root>/batch_result.json
```

`--git-root` is fail-closed. An existing UID directory is reusable only after
canonical remote/identity, valid Git structure, snapshot, and required-object
checks. A missing checkout is copied into a UID-scoped temporary partial
directory, verified, and atomically published; partial/stale directories are
never replay sources and there is no silent fallback to the manifest path.
`--worktree-root` is repository-scoped, and orphan cleanup is limited to the
current UID and expected merge namespace.

The global `batch_checkpoint.json` records `manifest_hash`,
`effective_config_hash`, pipeline/schema versions, repository snapshot
identities, completed artifact identities, contiguous `next_repository_index`,
and resource-guard pause state. The coordinator alone writes the checkpoint
and `batch_result.json`; workers write only atomic per-repository artifacts.
Out-of-order completion is retained without advancing the contiguous prefix.
`ResourceSlots` use fixed acquisition order and report thread-safe wait/hold
seconds and acquisition counts for active repositories, Git/network, and
heavy-filesystem stages.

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
