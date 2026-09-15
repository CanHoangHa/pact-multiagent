# Merge-Bench Replay Provenance and Hunk Capture Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Capture proposal-required replay provenance and hunk-level evidence during the same Git replay, while preserving unmatched candidates for later exact official-case promotion.

**Architecture:** Extend the existing repository-scoped replay path with reference metadata, replay verification fields, and a deterministic conflict parser. Every block/hunk gets a stable `candidate_key` independent of `case_id`; official matching remains a separate promotion step. Existing JSON artifacts remain untouched because new fields are emitted only by new runs.

**Tech Stack:** Python standard library, Git CLI, unittest, existing dataclasses and JSON artifacts.

**Spec:** User-approved replay/provenance/hunk requirements from the current task and `artifact/mergebench_v2/PIPELINE_DESIGN.md`.

## Global Constraints

- Do not rerun the existing dataset during implementation.
- Do not assign `case_id` by fuzzy match, repository assumption, or merge assumption.
- Preserve unmatched candidates with `mapping_status` and stable candidate identity.
- Preserve raw conflict text, both side contents, line ranges, hashes, branch/ref, cutoff, resolution and replay evidence.
- Do not overwrite existing source logs or replay artifacts.

### Task 1: Add failing tests for hunk parsing and enriched replay evidence

**Files:**
- Modify: `artifact/tests/test_git_replay.py`
- Modify: `artifact/tests/test_replay_batch.py`

- [ ] Add tests proving a conflict with two marker blocks yields hunk rows with ours/theirs contents, one-based line ranges, stable keys, and checksums.
- [ ] Add tests proving replay output retains `candidate_key`, `branch_ref`, `resolution_commit`, `merge_exit_code`, and `replay_verified` without requiring an official match.
- [ ] Run the focused tests and observe failure because the fields/parser do not exist.

### Task 2: Implement deterministic hunk parsing and candidate identity

**Files:**
- Modify: `artifact/src/data/mergebench_v2/hunks.py`
- Modify: `artifact/src/data/mergebench_v2/replay_runner.py`

- [ ] Add a parser that preserves raw marker text and extracts ours/theirs text plus source line ranges for each marker block.
- [ ] Generate `candidate_key` and `hunk_key` from repository, merge commit, file, block index, and conflict hash; do not depend on `case_id`.
- [ ] Emit proposal-compatible hunk rows alongside the existing block rows.

### Task 3: Implement reference-aware replay metadata

**Files:**
- Modify: `artifact/src/data/mergebench_v2/replay_runner.py`
- Modify: `artifact/src/data/mergebench_v2/streaming.py`
- Modify: `artifact/src/data/mergebench_v2/replay_batch.py`
- Modify: `artifact/src/data/mergebench_v2/cli.py`

- [ ] Discover and record containing branch/ref for each merge from local refs.
- [ ] Add optional explicit PR/ref fetch support without making the bounded replay implicitly fetch or mutate repositories.
- [ ] Capture merge exit code, resolution commit/tree identity, cutoff commit/timestamp, replay verification, and provenance status.
- [ ] Thread these fields through Builder records and batch artifacts.

### Task 4: Preserve candidate artifacts and add promotion-ready output

**Files:**
- Modify: `artifact/src/data/mergebench_v2/replay_runner.py`
- Modify: `artifact/src/data/mergebench_v2/finalizer.py` or the smallest existing matching module if needed
- Modify: `artifact/mergebench_v2/PIPELINE_DESIGN.md`

- [ ] Keep unmatched rows with `case_id: null`, `mapping_status: NO_OFFICIAL_MATCH`, and complete candidate/hunk evidence.
- [ ] Ensure exact matching can attach `case_id` later without replaying Git.
- [ ] Document the new artifact contract and distinguish candidate hunk artifacts from promoted official `HUNKS` rows.

### Task 5: Verify and audit

- [ ] Run focused tests, then the full Merge-Bench test suite.
- [ ] Run a synthetic local replay only; do not run the existing production/batch dataset.
- [ ] Inspect the generated JSON fields and confirm no existing artifacts changed.
- [ ] Report remaining gaps, especially absence of official case-level provenance if the source still does not contain it.
