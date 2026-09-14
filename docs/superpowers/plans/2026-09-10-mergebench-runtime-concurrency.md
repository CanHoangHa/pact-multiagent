# Merge-Bench Runtime Layout and Repository Concurrency Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make Merge-Bench replay fail-closed and reproducible on independent native Git/worktree roots, then add bounded repository-level concurrency with crash-safe deterministic resume and telemetry.

**Architecture:** Add a focused runtime/identity module for canonical repository identity, snapshot validation, atomic native checkout publication, run identity hashes, and namespace-safe orphan cleanup. Refactor the existing `PartitionScheduler` and `ResourceSlots` so batch replay uses scheduler-owned active repository leases, narrow instrumented stage slots, and coordinator-only checkpoint writes while keeping each repository's merge loop serial.

**Tech Stack:** Python standard library, Git CLI, existing `PartitionScheduler`, `SupervisorConfig`, `ResourceSlots`, `LeaseBook`, `ThreadPoolExecutor`, `unittest`, optional `psutil` for measurements.

**Spec:** `docs/superpowers/specs/2026-09-10-mergebench-runtime-concurrency-design.md`

## Global Constraints

- Repository-level parallelism only; `discover_merges()` and merge candidates inside one repository remain serial.
- Native WSL Git/cache and worktrees are used for the benchmark; persistent artifacts remain on `/mnt/f` and no production/full-corpus batch is run.
- A supplied `git_root` resolves only to `<git_root>/<repository_uid>` after fail-closed identity/snapshot validation; there is no silent fallback to `manifest.repo_path`.
- Atomic native hydration publishes only a fully verified temporary clone/copy; partial/stale directories are never valid caches.
- Scheduler owns `ResourceSlots.active_repositories`; handlers never acquire it twice.
- Slot order is `active_repositories -> git_network -> heavy_filesystem -> cpu_analysis/build_test`, with no simultaneous Git/network and heavy-filesystem hold.
- Coordinator alone writes `batch_result.json` and `batch_checkpoint.json`; workers write only atomic per-repository artifacts.
- Resume reuses only artifacts compatible with manifest/config/source/snapshot/pipeline/schema identity.
- Correctness oracle must pass before 1/2/4 performance benchmarking; semantic mismatch stops the benchmark.

---

### Task 1: Add RED tests for canonical identity, runtime layout, and run identities

**Files:**
- Create: `artifact/tests/test_replay_runtime.py`
- Modify: `artifact/tests/test_replay_batch.py`
- Modify: `artifact/tests/test_git_replay.py`

**Interfaces:**
- Tests consume `canonical_remote_identity`, `repository_uid`, `resolve_runtime_repository`, `worktree_path`, `manifest_hash`, and `effective_config_hash` from the runtime module.
- Tests assert `ReplayConfig` accepts optional `git_root` without changing semantic output fields.

- [ ] **Step 1: Write failing tests** for protocol/SSH/scp remote normalization, host inclusion for non-GitHub remotes, UID independence from physical path, duplicate canonical identity/path/remote rejection, `<git_root>/<uid>` resolution, `<worktree_root>/<uid>/<index>_<sha>` resolution, and unchanged no-`git_root` source behavior.
- [ ] **Step 2: Run the focused tests** with `python -m unittest tests.test_replay_runtime tests.test_replay_batch tests.test_git_replay -v` from `artifact/`; confirm failures are missing runtime APIs/behavior rather than import or fixture errors.
- [ ] **Step 3: Keep the test fixture repository local and remote-less where appropriate**, while adding a remote fixture for identity mismatch tests so compatibility with existing explicit local replay remains covered.

### Task 2: Implement fail-closed runtime identity and atomic native hydration

**Files:**
- Create: `artifact/src/data/mergebench_v2/runtime.py`
- Modify: `artifact/src/data/mergebench_v2/replay_runner.py`
- Modify: `artifact/src/data/mergebench_v2/replay_batch.py`
- Modify: `artifact/src/data/mergebench_v2/cli.py`

**Interfaces:**
- `canonical_remote_identity(value: str, default_host: str = "github.com") -> str`
- `repository_uid(repository: str, remote: str | None = None) -> str`
- `repository_snapshot_identity(repo: Path, timeout_seconds: int) -> str`
- `resolve_runtime_repository(source_repo: Path, repository: str, git_root: Path | None, required_snapshot: str | None, timeout_seconds: int) -> RuntimeRepository`
- `worktree_path(worktree_root: Path, repository_uid: str, merge_index: int, merge_sha: str) -> Path`
- `manifest_hash(manifest: Mapping) -> str` and `effective_config_hash(config: Mapping) -> str`

- [ ] **Step 1: Run Task 1 tests and record RED output.**
- [ ] **Step 2: Implement deterministic identity normalization** using host-aware canonical strings; include host/forge in non-GitHub UIDs and never include physical paths.
- [ ] **Step 3: Implement snapshot identity and Git validation** using `git rev-parse`, `for-each-ref`, `cat-file -e`, and no-lazy object checks; reject wrong remotes/identity/snapshot with a specific exception.
- [ ] **Step 4: Implement atomic hydration** into a UID-scoped temporary partial directory, verify before `os.replace`, and use an exclusive UID lease/lock so only one hydrator can publish. Leave no published target on verification failure.
- [ ] **Step 5: Thread `git_root` through CLI/config/batch/replay** and use namespace-safe worktree paths while preserving old source-path behavior when `git_root` is omitted.
- [ ] **Step 6: Run the focused tests and then the existing Git replay tests**; refactor only after green.

### Task 3: Add RED/GREEN instrumented resource slots and narrow stage scopes

**Files:**
- Modify: `artifact/src/data/mergebench_v2/supervisor.py`
- Modify: `artifact/src/data/mergebench_v2/hydration.py`
- Modify: `artifact/src/data/mergebench_v2/replay_runner.py`
- Modify: `artifact/tests/test_replay_runtime.py`
- Modify: `artifact/tests/test_git_replay.py`

**Interfaces:**
- `ResourceSlots.held(name: str)` returns a context manager that updates thread-safe `wait_seconds`, `hold_seconds`, and `acquisition_count`.
- `ResourceSlots.telemetry() -> dict[str, dict[str, float | int]]` returns a stable snapshot.
- Hydration/fetch helpers accept optional slots and acquire `git_network` only around fetch/ref/object-demand calls.

- [ ] **Step 1: Add failing tests** for exact wait/hold/count fields, concurrent telemetry updates, `git_network` limit, `heavy_filesystem` limit, and no nested network+filesystem hold.
- [ ] **Step 2: Run the slot tests and confirm RED.**
- [ ] **Step 3: Replace raw semaphore use with a thread-safe measured semaphore** while preserving context-manager compatibility for existing callers.
- [ ] **Step 4: Wrap only fetch/ref mutation/lazy demand in `git_network`** and only worktree add/remove plus equivalent heavy operations in `heavy_filesystem`; keep merge parsing outside both.
- [ ] **Step 5: Run focused slot/replay tests and the full pre-existing suite.**

### Task 4: Refactor scheduler ownership and checkpoint callback semantics

**Files:**
- Modify: `artifact/src/data/mergebench_v2/partition_engine.py`
- Modify: `artifact/src/data/mergebench_v2/supervisor.py`
- Modify: `artifact/tests/test_mergebench_v2.py`
- Modify: `artifact/tests/test_replay_batch.py`

**Interfaces:**
- `PartitionScheduler.run_partition(..., on_result: Callable[[Mapping, PartitionCheckpoint], None] | None = None)` invokes the callback from the coordinator thread after each future result is incorporated.
- Checkpoint state distinguishes valid completed indices from failures/in-flight indices; `next_repository_index` advances only through the contiguous valid prefix.

- [ ] **Step 1: Add failing tests** with `max_active_repositories=1` proving no self-deadlock, with 2/4 active jobs proving bounded concurrency, with a slow repository proving merge candidates in one handler stay serial, and with out-of-order completion proving prefix advancement does not skip a failed index.
- [ ] **Step 2: Run these tests and confirm RED or expose the current incorrect prefix/ownership behavior.**
- [ ] **Step 3: Keep scheduler-only active slot ownership** and expose completion callback/state for the batch coordinator; do not make handlers acquire active slots.
- [ ] **Step 4: Make resource-guard STOP/PAUSE stop only new submissions** and preserve active futures/results; serialize checkpoint callback execution in the coordinator thread.
- [ ] **Step 5: Run scheduler tests and existing partition tests.**

### Task 5: Implement concurrent batch coordinator, identity-aware resume, and failure isolation

**Files:**
- Modify: `artifact/src/data/mergebench_v2/replay_batch.py`
- Modify: `artifact/src/data/mergebench_v2/replay_runner.py`
- Modify: `artifact/src/data/mergebench_v2/cli.py`
- Modify: `artifact/tests/test_replay_batch.py`

**Interfaces:**
- `BatchReplayConfig` gains `git_root: Path | None`, `worktree_root: Path | None`, `supervisor: SupervisorConfig | None`, and retains compatibility defaults.
- `run_replay_batch` writes `batch_checkpoint.json` and `batch_result.json` only from the coordinator; per-repository artifacts include `run_identity` and runtime telemetry.
- Resume validates manifest/config/source/pipeline/schema/snapshot identities before skipping an artifact.

- [ ] **Step 1: Add failing tests** for coordinator-only global writes, atomic per-repo writes, failure isolation, manifest/config identity mismatch, source/config change invalidation, deterministic index ordering, completion of repo1/repo2 while repo0 fails, and crash/resume skipping only valid completed artifacts.
- [ ] **Step 2: Run the batch tests and confirm RED.**
- [ ] **Step 3: Build manifest jobs and pass them through `PartitionScheduler`** with one repository handler; map manifest metadata by index and keep each `replay_repository()` merge loop serial.
- [ ] **Step 4: Implement checkpoint identity validation and completed-artifact validation**; persist out-of-order completion records while advancing only the contiguous prefix.
- [ ] **Step 5: Ensure worker exceptions become isolated `BATCH_ERROR` results and never write global state; coordinator records them and continues according to current policy.**
- [ ] **Step 6: Run focused batch tests, then the complete artifact test suite.**

### Task 6: Implement crash-safe orphan worktree cleanup

**Files:**
- Modify: `artifact/src/data/mergebench_v2/runtime.py`
- Modify: `artifact/src/data/mergebench_v2/replay_runner.py`
- Modify: `artifact/src/data/mergebench_v2/replay_batch.py`
- Modify: `artifact/tests/test_replay_batch.py`
- Modify: `artifact/tests/test_git_replay.py`

**Interfaces:**
- `cleanup_orphan_worktrees(repo: Path, worktree_root: Path, repository_uid: str, run_id: str, timeout_seconds: int) -> dict`
- Cleanup returns counts/paths under runtime metadata and rejects paths outside the exact UID/run namespace.

- [ ] **Step 1: Add a failing test** that creates a worktree, simulates a crash before cleanup, resumes, and verifies only that UID/run namespace is removed; add a sibling valid worktree outside the run namespace and assert it remains.
- [ ] **Step 2: Run the crash test and confirm RED.**
- [ ] **Step 3: Implement containment checks, Git registration checks, idempotent abort/remove, and safe cleanup before scheduling resumed jobs.**
- [ ] **Step 4: Run crash/resume and replay tests.**

### Task 7: Update operator documentation and benchmark harness

**Files:**
- Modify: `artifact/src/data/mergebench_v2/cli.py`
- Modify: `artifact/mergebench_v2/PIPELINE_DESIGN.md`
- Modify: `artifact/README.md`
- Create: `artifact/src/data/mergebench_v2/benchmark_batch.py` (only if no existing harness can collect the required metrics)
- Create: `artifact/tests/test_replay_benchmark.py` (measurement normalization/unit tests)

- [ ] **Step 1: Add failing normalization tests** for semantic artifact comparison that removes only runtime-only fields and preserves provenance/hunk/mapping fields.
- [ ] **Step 2: Run the tests and confirm RED.**
- [ ] **Step 3: Document CLI flags, native layout, identity mismatch behavior, fixed slot order, telemetry schema, checkpoint/resume, and the no-large-batch restriction.**
- [ ] **Step 4: Implement a bounded benchmark command/harness** for a fixed 6–12 repository manifest and 1/2/4 active configurations, collecting wall time, merges/hour, repositories/hour, per-repository runtime, CPU/RSS/disk observations, failures/retries, correctness, and slot telemetry with explicit evidence labels.
- [ ] **Step 5: Run the full suite and inspect the diff before any benchmark.**

### Task 8: Correctness gate, native 1/2/4 benchmark, and report

**Files:**
- Create: `artifact/mergebench_v2/audits/runtime_concurrency_20260910/` reports/artifacts as needed by the existing structure; do not overwrite prior valid artifacts.

- [ ] **Step 1: Prepare or select a fixed representative 6–12 repository manifest** without running 20/100/200/full corpus; record its manifest hash, snapshots, candidate limits, timeout, fetch settings, and source-ledger identity.
- [ ] **Step 2: Run sequential/1-active and concurrent correctness oracle** on native WSL Git/worktree roots; normalize runtime-only fields and stop/report immediately on semantic differences.
- [ ] **Step 3: Estimate all 1/2/4 repetitions; stop before execution if the total estimate exceeds two hours.**
- [ ] **Step 4: If within budget, run at least two repetitions where reasonable and collect all requested measurements.**
- [ ] **Step 5: Derive speedups, bottleneck classification, running-vs-semaphore-wait time, recommended `SupervisorConfig`, measured profile throughput, and clearly labeled ETAs for 20/100/200 repositories.**
- [ ] **Step 6: Report evidence status (`MEASURED`, `DERIVED`, `PROJECTED`, `UNKNOWN`) and whether evidence supports larger-batch scaling; never claim a full-corpus projection without a known full replayable workload.**

## Verification checklist

- [ ] Focused RED/GREEN tests cover all 21 required behaviors plus the five added invariants.
- [ ] Full artifact test suite passes with fresh output and zero failures.
- [ ] No existing valid research/replay artifact is overwritten.
- [ ] Native Git/worktree identity and atomic hydration checks are exercised.
- [ ] Correctness oracle passes before performance runs.
- [ ] Only 1/2/4 active repository benchmark configurations are executed.
- [ ] Final report separates measured, derived, projected, and unknown values.
