# Target400 Coverage Extension Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task, with tests at each checkpoint.

**Goal:** Freeze target200 immutably, extend the approved deterministic selection to target400, collect only the 200 new repositories, and compare repository/case coverage.

**Architecture:** Preserve existing PACT custom replay and Windows-native runtime. Add a selection extension manifest, a cumulative accounting/freeze report, and a small coverage analysis module; reuse existing checkpoint, identity, timeout, and materialization logic.

**Tech Stack:** Python 3.14, existing PACT modules, JSON/Parquet artifacts, unittest.

**Spec:** User-approved target400 extension and coverage/saturation requirements in the conversation.

## Global Constraints

- Do not modify target200 artifacts during freeze.
- Preserve target20/100/200 selection semantics and nesting.
- Target400 selection is metadata-only and deterministic; outcomes cannot affect selection.
- Replay only target400 selection indices 200..399; merges inside a repository remain serial.
- Keep Windows-native PACT custom replay and existing runtime safety/checkpoint mechanisms.
- Do not launch target800 automatically.

### Task 1: Generalize deterministic selection

**Files:** Modify `artifact/src/data/mergebench_v2/selection.py`; test `artifact/tests/test_selection.py`.

- [ ] Add frozen target400 quotas using the same cumulative allocation rule (double the approved target200 partition quotas), expose `target_400`, and add an extension generator that writes only new target400 specification/manifest files without rewriting old manifests.
- [ ] Add tests for exact 400 count, 200-in-400 nesting, unchanged existing targets, and deterministic reruns.
- [ ] Run the selection tests.

### Task 2: Freeze and account target200

**Files:** Create `artifact/src/data/mergebench_v2/target400.py`; test `artifact/tests/test_target400.py`.

- [ ] Implement immutable target200 snapshot copying with checksums and per-repository accounting, including materialization failures and batch errors.
- [ ] Implement target400 inherited-accounting validation keyed by repository UID, snapshot identity, semantic hash, and pipeline/schema versions.
- [ ] Add tests for immutable freeze inputs and rejection of incompatible inherited artifacts.

### Task 3: Collect target400 new repositories

**Files:** Modify `artifact/src/data/mergebench_v2/collection_autopilot.py` only where generalized target/manifest parameters are required; test relevant orchestration paths.

- [ ] Materialize only selection indices 200..399 into the existing native Git/worktree roots with per-repository namespaces and bounded clone protection.
- [ ] Launch the existing batch replay with inherited accounting and resume-safe checkpointing; never rerun target200 repositories.
- [ ] Verify new-repository progress before leaving the process detached.

### Task 4: Freeze target400 and analyze coverage

**Files:** Modify `artifact/src/data/mergebench_v2/target400.py`; test `artifact/tests/test_target400.py`.

- [ ] Produce target400 freeze/accounting and aggregate raw-case statistics for cumulative 100/200/400, with complete/partial sensitivity and deterministic repository bootstrap where inexpensive.
- [ ] Validate partition-level support, concentration, marginal yield, and official mapping denominators without treating raw blocks as official cases.
- [ ] Run relevant tests and the full suite before reporting.

### Task 5: Review gate

- [ ] Freeze target400 only after terminal accounting is reached.
- [ ] Do not start target800; report coverage status and recommendation.
