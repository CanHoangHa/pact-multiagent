# Merge-Bench Runtime Layout and Repository Concurrency Design

**Date:** 2026-09-10  
**Scope:** `artifact/src/data/mergebench_v2` replay/provenance pipeline

## Goal

Separate latency-sensitive Git/worktree state from persistent provenance artifacts and run repository-level replay concurrently while preserving deterministic semantic output, fail-closed Git identity checks, and crash-safe resume.

The only parallel unit is a repository. `discover_merges()` and all merge candidates inside one repository remain serial. Existing provenance, case-mapping, and hunk semantics are unchanged.

## Runtime layout and identity

`ReplayConfig` accepts independent `git_root` and `worktree_root` values. A caller may omit `git_root`; in that compatibility mode replay uses the manifest's resolved `repo_path`. When `git_root` is supplied, replay uses only:

```text
<git_root>/<repository_uid>
```

and never silently falls back to the manifest checkout. When `worktree_root` is supplied, each repository gets an isolated namespace:

```text
<worktree_root>/<repository_uid>/<merge_index>_<merge_sha_prefix>
```

Persistent artifacts remain under `<output_root>/repositories/` and `<output_root>/batch_result.json`; runtime paths appear only in explicitly named runtime metadata fields.

The canonical identity normalizer accepts GitHub shorthand and common Git remote forms (HTTPS, SSH, and scp syntax), removes protocol-specific decoration and trailing `.git`, lowercases the host, and applies host-specific case normalization. Non-GitHub identities include the forge/host in the identity. `repository_uid` is a deterministic hash of this canonical identity and never includes a physical checkout path.

Manifest validation rejects duplicate canonical repository identity, duplicate resolved/real `repo_path`, and duplicate canonical remote identity when a remote is available. A physical checkout can therefore have at most one active worker in a batch.

## Fail-closed native Git hydration

For a native `git_root`, an existing target is reusable only after validation of:

- expected canonical repository identity and remote identity, when available;
- valid Git repository structure;
- deterministic repository snapshot identity (object format, HEAD, and sorted refs);
- required merge commits, both parents, trees, and no-lazy object state.

If the target is missing, hydration copies/clones from the manifest source into a UID-scoped temporary partial directory. The temporary checkout is verified before `os.replace()` atomically publishes it at `<git_root>/<uid>`. Partial directories are never valid caches and are ignored or removed only inside the exact UID namespace while that UID's hydration lease is held. A stale, wrong, or incomplete published target fails clearly; it does not use the source checkout for replay.

Only one worker/process may hydrate a UID at a time. The scheduler lease prevents duplicate in-process workers; the hydration publisher uses an exclusive UID-scoped lock/partial namespace so a crash cannot publish a partial repository.

## Scheduler, slots, and ordering

`PartitionScheduler` remains the shared bounded scheduling primitive. `batch-replay` supplies one job per manifest repository and uses the scheduler's existing `active_repositories` ownership. Repository handlers do not acquire that slot again.

The fixed slot acquisition order is:

1. scheduler-owned `active_repositories` for the lifetime of the repository handler;
2. `git_network` only around fetch/ref mutation or lazy-object demand;
3. `heavy_filesystem` only around worktree add and worktree cleanup/remove;
4. `cpu_analysis`/`build_test` only around those future stages.

No operation holds `git_network` and `heavy_filesystem` simultaneously. All slot implementations use thread-safe telemetry recording wait seconds, hold seconds, and acquisition count. A stage helper is responsible for one slot only and cannot acquire the same slot recursively.

ResourceGuard checks happen before new scheduling and after completions. Soft RAM/disk conditions stop new scheduling; a hard RAM condition records pause state and lets active repository futures finish safely. Active work is never killed or corrupted by the guard.

## Checkpoint and resume contract

The coordinator alone writes `batch_result.json` and `batch_checkpoint.json`. Workers write only their own repository artifact atomically. The checkpoint contains:

- manifest hash;
- effective configuration hash, including merge limits, timeout, fetch/fallback settings, source-ledger identity, and runtime mode;
- pipeline and schema versions;
- per-repository UID and snapshot identities;
- per-index completed artifact identity/validity;
- `next_repository_index`, which advances only across a contiguous completed prefix;
- pause state and resource snapshot.

Completion order does not affect result ordering. Repo 1 and repo 2 may be recorded complete while repo 0 is still running, with `next_repository_index == 0`. On resume, only artifacts whose UID, index, snapshot, manifest hash, effective config hash, pipeline/schema versions, and semantic status are compatible are skipped. A changed semantic config or source ledger is a hard identity mismatch, never a silent reuse. Failed, missing, stale, or incompatible artifacts are replayed again. Final entries are sorted by manifest index.

## Crash-safe worktree cleanup

Every replay run registers its UID and run namespace before creating worktrees. On startup/resume the coordinator scans only `<worktree_root>/<uid>/` and removes orphan worktrees that belong to the current run namespace after verifying Git registration and path containment. It never deletes a worktree outside the UID/run namespace or a valid namespace belonging to another run. Cleanup is idempotent and recorded in runtime metadata. A crash after `worktree add` therefore cannot poison a later replay or delete unrelated work.

## Failure isolation and semantic correctness

Each repository artifact is independently atomic and carries its own error/status. One failure cannot overwrite another artifact or invalidate completed identities. The coordinator records failures and follows the current batch policy for continuing/pausing. Global checkpoint writes are atomic and serialized by the coordinator.

Before any performance benchmark, a fixed representative manifest is run sequentially and with concurrent repository scheduling on the native WSL Git/worktree layout. Runtime-only metadata (wall time, durations, timestamps, physical paths, and execution metadata) is normalized away. The oracle compares repository identity, candidate/replay sets, merge outcomes, conflict files/blocks, hunks, provenance fields, replay verification, official matching, and `case_id`. Any semantic diff stops benchmarking and is reported with root cause.

The benchmark then measures 1, 2, and 4 active repositories only, with at least two repetitions when the total estimate is at most two hours. It reports measured wall time, throughput, repository runtimes, CPU/RSS/disk observations, failures/retries, correctness, and wait/hold/acquisition telemetry for every slot. Values are labeled `MEASURED`, `DERIVED`, `PROJECTED`, or `UNKNOWN`; no full-corpus ETA is extrapolated until the replayable repository/candidate workload is known.

## Backward compatibility and non-goals

- The no-`git_root` path remains supported and uses the manifest checkout after the same Git validation.
- Existing semantic fields and official matching remain unchanged.
- No merge/scenario-level parallelism is introduced.
- No batch of 20, 100, 200, or the full corpus is run in this task.
- No provenance definition, case mapping rule, or research/data meaning is changed.
