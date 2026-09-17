# HiGHS Primary Backend and Benchmark Release Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make the candidate benchmark release dispatch-ready with an explicit HiGHS backend, bounded-memory/resumable execution, portable package checksums, and hermetic preflight evidence.

**Architecture:** The checked-in runtime protocol remains explicit and the frozen workload, graph, parameters, manifest bytes and confirmatory release remain unchanged. The runner exposes a generator-based cell plan, validates and resumes complete traces one cell at a time, and appends derived rows/journal records incrementally. Solver execution is selected by the protocol backend, uses the existing common model/evaluator, emits platform-specific identity and verified status fields, and fails closed when a solution is not verified. Team execution consumes the four logical runlists, each backed by two physical JSONL shards.

**Tech Stack:** Python 3.14, PuLP 3.0.2 module, pinned `highspy==1.15.1`, PyYAML, pytest, canonical JSONL traces, SHA-256 release manifests.

**Spec:** `docs/03_IMPLEMENTATION_BLUEPRINT.md`, `docs/HANDOFF.md`, `origin/audit-v2:docs/HANDOFF.md`, and the existing runtime protocol contract.

## Global Constraints

- Do not modify or regenerate the task pool, episodes, H, G, D_i/A_i, or `artifact/configs/parameters.yaml`.
- Do not modify confirmatory-v3 bytes/checksums and do not execute allocation on confirmatory-v3.
- Keep `manifest.seed` and `manifest.activation_order` as construction provenance only.
- Keep G COCHANGE-only for this release.
- Use the same manifest, environment, budget and common evaluator for every method.
- Keep Agent, Coordinator, Environment and Evaluator responsibilities separate.
- JSONL remains the canonical raw trace artifact; headline metrics come from the common evaluator.
- Use four logical benchmark shards; each logical shard combines its two physical JSONL source shards and runs every method.
- Run focused tests, `make test`, and `git diff --check` before preparing the commit.
- Do not use candidate pilot performance to alter the frozen protocol, timeout, population, or statistical design.
- Candidate pilot terminal output and summary artifacts must not reveal method identity or method-specific cost/exposure to an operator making design decisions.
- A process timeout is valid only when the child process has exited or been killed and orphan absence has been checked; an unverified incumbent is never optimal.

---

### Task 1: Freeze the explicit HiGHS runtime protocol

**Files:**
- Modify: `artifact/configs/runtime_protocol.yaml`
- Modify: `artifact/pact_artifact/coordination/protocol.py`
- Modify: `artifact/pact_artifact/coordination/methods/ilp.py`
- Modify: `artifact/configs/parameters.yaml` (must remain unchanged; verify checksum only)
- Test: `artifact/tests/coordination/test_ilp_runtime_config.py`
- Test: protocol tests under `artifact/tests/coordination/`

**Interfaces:**
- `RuntimeProtocol.ilp.backend == "highs"` is the only production backend selection.
- The protocol checksum and file checksum are recorded in every pilot and package report.
- HiGHS identity records distribution version, PuLP module version, and native backend identity available from `highspy`.

- [ ] Write failing tests requiring the new protocol revision to load with `backend: highs`, reject an unsupported backend, and preserve explicit solver controls.
- [ ] Run the focused protocol tests and observe the expected failure against the CBC-only protocol.
- [ ] Change the protocol revision, namespace/checksum-bound controls, and backend identity contract without changing workload or parameter inputs.
- [ ] Pin `highspy==1.15.1` in the solver dependency set and keep the existing PuLP pin explicit.
- [ ] Run focused protocol and identity tests; record the new protocol checksum.

### Task 2: Implement backend-dispatched HiGHS execution

**Files:**
- Modify: `artifact/pact_artifact/coordination/methods/ilp.py`
- Modify: `artifact/pact_artifact/coordination/runtime.py` only if solver control validation needs backend-neutral naming
- Test: `artifact/tests/coordination/test_ilp_runtime_config.py`
- Test: new focused HiGHS runtime tests under `artifact/tests/coordination/`

**Interfaces:**
- `IlpMethod.run()` dispatches from the explicit runtime backend.
- HiGHS returns canonical `OPTIMAL`, `FEASIBLE_TIMEOUT`, `TIMEOUT_NO_SOLUTION`, `INFEASIBLE`, `UNBOUNDED`, `UNAVAILABLE`, or `ERROR` through the common report path.
- A timeout incumbent is reportable only after independent variable/integer/objective verification; optimality is reported only when HiGHS proves it.

- [ ] Write a failing test that a HiGHS runtime cell reaches the common evaluator and reports an optimal verified solution on a small synthetic instance.
- [ ] Write a failing test for timeout/no-solution and a failing test that an unverified incumbent is not promoted to optimal.
- [ ] Implement the smallest backend dispatch and HiGHS supervision/solution verification path compatible with the existing model.
- [ ] Record backend/version, PuLP/highspy identity, internal/process limits, termination source, seed/threads/gap, raw/canonical status, objective/bound/gap and timings in `SolverReport` and JSONL metadata.
- [ ] Run the focused HiGHS tests and the existing CBC regression tests.

### Task 3: Move the candidate pilot and preflight to HiGHS

**Files:**
- Modify: `artifact/scripts/run_ilp_runtime_pilot.py`
- Modify: `artifact/scripts/check_setup.py`
- Modify: `artifact/scripts/validate_runtime_protocol.py`
- Modify: `artifact/interaction_graph_v3/workload_revision_v3/benchmark_preflight_candidate_v1_20260917.json` by regeneration only after code is green
- Test: `artifact/tests/test_runtime_pilot_version.py`
- Test: `artifact/tests/test_check_setup.py`
- Test: `artifact/tests/test_validate_runtime_protocol.py`

- [ ] Write failing tests requiring preflight to check HiGHS availability and the new protocol checksum, while refusing confirmatory execution.
- [ ] Run those tests to verify the old CBC-only behavior fails.
- [ ] Update pilot scope to remain exactly one candidate N=4 manifest and use the explicit HiGHS protocol.
- [ ] Rerun the candidate pilot and verify `OPTIMAL`, `solution_verified=true`, and objective equality with the common evaluator/enumeration reference.
- [ ] Regenerate the audit-only pilot and preflight reports; leave confirmatory status `NOT_RUN`.

### Task 4: Build the team execution package

**Files:**
- Modify or create: `artifact/interaction_graph_v3/workload_revision_v3/benchmark_package_highs_v1_20260917/`
- Modify: `docs/HANDOFF.md` only where the current v3 paths and HiGHS setup command are required
- Create: package manifest, file inventory, SHA-256 checksums, four logical runlists, and a team README
- Test: package inventory/checksum validation tests or existing release validation commands

- [ ] Package the current v3 candidate release/index, G source report/binding, parameters checksum reference, HiGHS protocol, four logical runlists, and setup/run instructions.
- [ ] Exclude confirmatory-v3 execution outputs and label all package outputs as candidate/audit-only until the team runs them.
- [ ] Record physical-to-logical shard mapping: `(00,04)`, `(01,05)`, `(02,06)`, `(03,07)`.
- [ ] Verify the package contains 9,261 unique manifest paths, no duplicate checksum, all paths resolve to v3, and all four runlists are exhaustive/disjoint.
- [ ] Verify every team command uses `--manifest-list` on one logical shard and runs all methods on that shard.

### Task 5: Full verification and commit preparation

**Files:**
- Review all scoped diffs and generated reports; do not stage unrelated pre-existing worktree files.

- [ ] Run focused HiGHS/protocol/pilot/package tests.
- [ ] Run `make test` using the repository GNU Make executable when `make` is not on PATH.
- [ ] Run `git diff --check` and verify the confirmatory-v3 index SHA-256 remains `9a2f12f28c7c831674e8ebe51b997ebbeaa0a8ae6c40b11815008aa346b4d18d`.
- [ ] Run a final read-only integrity check for parameters checksum, graph scope, manifest/runlist union, package checksums, and confirmatory `NOT_RUN`.
- [ ] Prepare a scoped commit file list and commit message; do not push or stage unrelated dirty-worktree changes.

### Task 6: Add bounded-memory execution and validated resume

**Files:**
- Modify: `artifact/scripts/run_slice.py`
- Modify: `artifact/pact_artifact/coordination/evaluator.py` or the smallest existing CSV-writing seam needed for incremental output
- Test: `artifact/tests/test_run_slice_protocol.py`
- Test: `artifact/tests/coordination/test_vertical_slice.py`
- Create: a focused runner test module only if the existing test modules cannot isolate journal/resume behavior
- Modify: `artifact/interaction_graph_v3/workload_revision_v3/benchmark_package_highs_v1_20260917/RELEASE_NOTES.md`

**Interfaces:**
- `iter_execution_plan(args)` yields one `(manifest, episode, method, trace_path, runtime_spec)` cell at a time and never stores the complete shard plan.
- `build_execution_plan(args)` remains a compatibility wrapper returning a list for existing small-unit tests only.
- `--resume` reuses only a complete trace whose manifest/protocol/parameters/method/gamma/seed-slot/repetition identity matches the requested cell; missing, malformed, or mismatched traces fail closed.
- A journal JSONL and CSV checkpoint are flushed after each cell; rerunning with `--resume` reconstructs/validates derived output without rerunning valid traces.

- [ ] Add failing tests proving the iterator emits cells lazily, resume skips a valid trace, resume rejects a mismatched trace, and a journal/CSV row is durable after one cell.
- [ ] Run those focused tests and confirm they fail for the all-at-once planner and `TraceAlreadyExists` behavior.
- [ ] Implement the generator while preserving the small-plan API and existing path-safety/evidence checks.
- [ ] Implement trace identity validation from canonical metadata, complete JSONL termination, and incremental journal/CSV append with atomic checkpoint replacement.
- [ ] Update release commands to use `--resume` and document that the journal is the recovery source of truth.
- [ ] Run focused runner/evaluator tests and a synthetic multi-cell streaming test without allocation on confirmatory data.

### Task 7: Enforce supervised HiGHS process lifetime

**Files:**
- Modify: `artifact/pact_artifact/coordination/methods/ilp.py`
- Test: `artifact/tests/coordination/test_ilp_runtime_config.py`
- Test: a focused supervision test using a deliberately sleeping child process

**Interfaces:**
- `solve_highs_supervised` executes the native HiGHS call in a child process, applies the configured process deadline, terminates the process tree on expiry, and returns `process_gone=True` only after verification.
- The parent receives a serializable solver result/report and never treats a default boolean as proof of process cleanup.

- [ ] Add failing tests for child timeout, clean exit, taskkill/terminate exception handling, and orphan-free verification.
- [ ] Run the focused supervision tests and observe the current in-process implementation fail the hard-deadline assertion.
- [ ] Implement a platform-neutral child worker with Windows/Linux termination paths and explicit process-gone checks.
- [ ] Map raw/native status separately from canonical status and verify timeout incumbents before marking them reportable.
- [ ] Run all ILP/CBC/HiGHS focused tests, including the seed-argv regression, without using confirmatory manifests.

### Task 8: Make Docker identity and package checksums portable

**Files:**
- Modify: `artifact/pact_artifact/coordination/methods/ilp.py`
- Modify: `docker/docker-compose.benchmark.yml`
- Modify: `.dockerignore` and `.gitignore`
- Modify: `artifact/scripts/package_highs_benchmark.py`
- Modify: package `checksums.sha256`, manifest and release notes only by deterministic regeneration from canonical LF bytes
- Test: `artifact/tests/test_check_setup.py`
- Create: a Docker integration test that runs a one-manifest `check_setup.py` preflight and is skipped when Docker is unavailable

- [ ] Keep Windows `.pyd` and Linux amd64 `.so` identities separate; discover both suffixes and select the approved identity by platform.
- [ ] Run the one-manifest Docker integration preflight and assert the real container passes HiGHS identity and protocol checks.
- [ ] Add a clean-checkout checksum test that hashes canonical LF bytes and fails if package checksums were generated before Git normalization.
- [ ] Ignore the actual external 8.45 GB candidate root, not the obsolete path, while keeping package metadata tracked.
- [ ] Verify package/runlist paths are explicit external inputs and never silently substituted with v2/v3 mismatches.

### Task 9: Close clean-checkout, blinding, and Windows portability gates

**Files:**
- Modify: `artifact/tests/coordination/` resource-guard tests to inject fake disk/resource readers
- Modify: `artifact/scripts/run_slice.py` and pilot reporting only where needed for method-blinded operator output
- Modify: package/release docs with the external-payload acquisition and short-path guidance
- Review: tracked paths for Windows filename length; archive or rename only new pilot outputs, never frozen release bytes

- [ ] Install or verify pinned `highspy==1.15.1` in the test environment and classify dependency-only failures separately.
- [ ] Make scheduler tests hermetic by injecting resource readings; do not weaken the production 25 GiB guard.
- [ ] Ensure pilot console/reporting uses opaque method labels and routes unblinded mapping/results to the designated custodian.
- [ ] Run clean-checkout-equivalent tests, `make test` (or the repository-supported equivalent on Windows), and `git diff --check`.
- [ ] Re-run only candidate preflight/pilot gates, confirm confirmatory execution remains `NOT_RUN`, and declare dispatch readiness only if every gate is green.
