# Implementation Plan: Resume, Blinded Pilot, and Statistical Gate

- Date: 2026-09-17
- Scope: close the three gaps reported for the runtime/audit-v2 workflow
- Order: execution-resume -> blind-analysis -> pilot-gate
- Status: implementation-ready; production changes intentionally not made by this plan

## 1. Objective and acceptance contract

Deliver a confirmatory-safe workflow in which [verified] execution is streaming and resumable by default, [verified] pilot analysis can be blinded before outcome unblinding, and [inferred] a statistical pilot gate is a hard prerequisite for confirmatory execution.

The final workflow must preserve the repository rules: identical manifests/tools/budgets/environment/evaluator across methods; JSONL is the canonical raw artifact; the common evaluator recomputes metrics; no placeholder or projected values are presented as results; and all changes pass `make test` and `git diff --check`.

## 2. Existing evidence and constraints

[verified] `artifact/scripts/run_slice.py` already has `--resume`, JSONL journaling, cell identity checks, and fail-closed trace validation. Its non-resume path still calls `build_execution_plan()` and retains all cells in a list.

[verified] `artifact/scripts/analyze.py` and `artifact/scripts/reproduce_results.py` emit method/status/result fields. The raw evaluator in `artifact/pact_artifact/coordination/evaluator.py` intentionally emits full method/status fields and must remain full-fidelity.

[verified] `artifact/pact_artifact/analysis.py` computes repository-level contrasts and bootstrap intervals, but its current output is not a blinded pilot report.

[verified] `artifact/configs/runtime_protocol.yaml` is bound into runtime manifests and must not be changed to encode pilot-only controls.

[verified] the current HiGHS artifact is an engineering smoke pilot: one N=4 candidate manifest, slot 0, repetition 0, `confirmatory_overlap=0`, `pilot_only=true`. It must not claim a statistical gate or benchmark readiness.

[verified] GitNexus has no indexed repository in this session; this plan therefore uses targeted source evidence rather than graph/PDG claims.

## 3. Architecture

Keep four responsibilities separate:

- Runner: `artifact/scripts/run_slice.py` schedules cells, persists raw JSONL and journal records, and never computes headline metrics.
- Evaluator: `artifact/pact_artifact/coordination/evaluator.py` validates and evaluates complete traces identically for every method.
- Analysis: `artifact/pact_artifact/analysis.py` consumes evaluator rows and produces either blinded pilot artifacts or unblinded reports.
- Gate: new pilot-gate module/script validates registration, cohort, variance/bootstrap artifacts, clean reproduction, and only then authorizes confirmatory execution.

The canonical raw path remains full-fidelity. Blinding applies only to derived pilot analysis and its summary artifacts.

## 4. Package A ? execution-resume

### A1. Make the default runner streaming

Modify `artifact/scripts/run_slice.py`:

- Replace the non-resume `planned = build_execution_plan(args)` path with the same lazy iterator used by `_run_resumable()`.
- Preserve preflight collision protection without retaining complete cells: validate static inputs first, derive a compact cell key, and detect duplicate keys in a bounded key set; do not store manifests, runtime specs, or trace payloads.
- Route every execution through the journal-backed cell loop. A successful cell must atomically produce the trace, append the JSONL journal record with identity and evaluated row, then update the CSV projection.
- Keep `build_execution_plan()` only as a compatibility helper for tests/diagnostics; production `main()` must not call it.
- Preserve fail-closed behavior for malformed, mismatched, incomplete, or unexpectedly modified traces and journals.
- Add explicit journal path reporting and a machine-readable run metadata record without printing method, cost, status, or result fields to terminal output.

### A2. Make shard operation resumable

Modify `docs/HANDOFF.md` and any command-generating helper:

- Add `--resume` to every physical shard invocation.
- Give each shard a deterministic journal path under its run directory.
- Document restart semantics: rerunning the same command resumes only after identity validation; it never silently trusts a partial trace.
- Ensure aggregation reads only completed journal/CSV projections and fails if a shard is missing, duplicated, or identity-incompatible.

### A3. Tests for Package A

Extend `artifact/tests/test_run_slice_protocol.py`:

- Assert the default path never calls `build_execution_plan()`.
- Assert a lazy iterator does not materialize all manifests/cells.
- Simulate interruption after a completed cell and verify `--resume` executes only remaining cells.
- Verify journal-to-trace identity mismatch, malformed JSONL, partial trace, duplicate cell key, and modified input all fail closed.
- Verify shard command construction includes `--resume` and deterministic journal location.
- Add a bounded-memory regression test using a large synthetic iterator and compact-key accounting.

## 5. Package B ? blinded pilot analysis

### B1. Register a separate blinding configuration

Add `artifact/configs/pilot_gate.yaml` rather than changing `runtime_protocol.yaml`. Register:

- pilot schema/version and gate rule version;
- eligible cohort selection rule;
- minimum pilot repository count of 5;
- method list and method ordering inherited from the runtime protocol;
- opaque label derivation/commitment algorithm;
- variance estimator, bootstrap unit, sample count, seed, confidence level, and decision thresholds;
- repetitions/cohort decision rule;
- unblind authorization and output paths;
- clean-environment reproduction command and expected artifact checksums.

Validate and checksum this file in a new module, for example `artifact/pact_artifact/pilot_gate.py`.

### B2. Produce method-blinded pilot inputs and outcomes

Modify `artifact/scripts/analyze.py` and `artifact/pact_artifact/analysis.py`:

- Add `--pilot-blinded`, requiring the registered pilot configuration and rejecting confirmatory evidence.
- Replace method names with deterministic opaque labels derived from the registered commitment; keep the label-to-method mapping outside the blinded output.
- Record the commitment, protocol checksum, parameter checksum, input manifest checksums, cohort identity, bootstrap seed/sample count, and estimator before unblinding.
- Ensure blinded summaries contain no method names, method aliases, method rankings, method-specific status counts, or per-method result columns.
- Keep repository-level paired differences and variance sufficient for the registered decision rule, but label contrasts opaquely.
- Add a separate explicit unblind command/output that requires the commitment and mapping, verifies the blinded artifact digest, and writes a full report to a different path.
- Keep normal confirmatory analysis unchanged and reject `--pilot-blinded` plus confirmatory evidence.

Add a shared redaction/validation layer rather than duplicating field filtering in `analyze.py` and `reproduce_results.py`.

### B3. Reproduction behavior

Modify `artifact/scripts/reproduce_results.py`:

- Forward `--pilot-blinded` and pilot configuration to analysis.
- Do not render method/status/ranking tables or figures for a blinded pilot.
- Require an explicit unblind flag and verified mapping for full tables/figures.
- Preserve full raw JSONL and evaluator rows as non-reportable raw artifacts.

### B4. Tests for Package B

Add tests covering:

- deterministic opaque labels and stable commitment;
- no method/status/ranking leakage in JSON summaries, tables, figures metadata, or terminal output;
- rejection of missing/changed mapping, changed input, wrong protocol, wrong cohort, wrong bootstrap seed, and confirmatory evidence;
- unblind output contains full fields only after commitment verification;
- same manifest/tool/budget/evaluator bindings across all opaque methods.

## 6. Package C ? statistical pilot gate

### C1. Build the gate evaluator

Implement in `artifact/pact_artifact/pilot_gate.py` and expose through a script such as `artifact/scripts/run_pilot_gate.py`:

- Validate at least five distinct repositories, complete method matrix, paired seed/repetition cells, and zero confirmatory overlap.
- Consume only the blinded pilot outcome and pre-registered configuration.
- Compute repository-level variance and bootstrap interval before unblind; persist the estimate, estimator, seed, sample count, confidence level, and decision input digest.
- Apply the registered decision rule exactly: start at 20 repositories/6 seeds; expand once to 40 repositories if conservative power for a 10% effect is below 0.80; increase to 12 seeds only if stochastic Monte Carlo error exceeds 20% of between-repository variation; use the upper interval/max-seed rule for unstable variance; never rerun solely to obtain a smaller variance.
- Emit explicit decisions: `PASS`, `FAIL`, or `BLOCKED`; never emit projected results.
- Require a clean-environment reproduction record containing environment identity, command, input checksums, output checksums, and successful evaluator verification.
- Write a signed/committed gate report that contains no unblinded method outcome until the decision is frozen.

### C2. Prevent smoke-pilot false readiness

Modify `artifact/scripts/run_ilp_runtime_pilot.py` and `artifact/scripts/run_runtime_protocol_pilot.py`:

- Keep their engineering scope and `confirmatory_overlap=0`.
- Change readiness from `READY` to an explicit blocked/not-run gate state unless a valid statistical gate report is supplied.
- Add `pilot_kind=engineering_smoke` and `pilot_gate_status=NOT_RUN`.
- Ensure solver optimality is reported only as backend/runtime evidence, never as a benchmark gate.

### C3. Enforce the confirmatory gate

Modify `artifact/scripts/check_setup.py` and the production launch path:

- Require a valid pilot-gate report for confirmatory execution.
- Verify gate schema, registered config checksum, protocol checksum, cohort count, blinded variance record, clean reproduction, and zero overlap.
- Fail closed on missing, stale, modified, unblinded-before-decision, or incompatible gate reports.
- Keep `--allow-pilot` as evidence-class opt-in; it must not imply gate passage.

### C4. Tests for Package C

Add gate tests for:

- fewer than five repositories;
- missing method cells, duplicate repository/cell identity, and confirmatory overlap;
- variance/bootstrap recorded after unblind or with changed seed/config;
- each registered 20/40 repository and 6/12 seed decision branch;
- unstable variance rule and no-rerun rule;
- clean-environment mismatch;
- smoke pilot cannot pass the statistical gate;
- confirmatory setup rejects absent or invalid gate report.

## 7. Artifact schemas

Add versioned schemas for:

- `pilot_gate.yaml` registration;
- blinded pilot summary;
- unblind mapping/commitment;
- variance/bootstrap pre-unblind record;
- clean reproduction record;
- final pilot gate report.

Every schema must include protocol checksum, parameters checksum, cohort identity, evidence class, input artifact digests, creation timestamp, and explicit reportability status. Raw JSONL remains canonical and full-fidelity.

## 8. Documentation

Update:

- `docs/HANDOFF.md`: resume-enabled shard commands, journal locations, pilot-blinded flow, unblind checkpoint, gate command, and confirmatory stop condition.
- `docs/PLAN.md`: link the registered pilot rule and explain that five repositories support a gate decision only, not confirmatory inference.
- Add a short operator runbook describing clean-environment reproduction and artifact verification.

## 9. Verification sequence

Run after each package:

1. targeted tests for the package;
2. `python -m pytest artifact/tests`;
3. `make test`;
4. `git diff --check`;
5. schema/checksum and negative-path smoke tests.

Run the final gate only in a clean environment with the same manifest, tool, budget, runtime protocol, evaluator, and registered pilot configuration. Do not run confirmatory cells until the gate report is valid and frozen.

## 10. Rollout order

1. Merge Package A and verify interrupted/resumed shard behavior.
2. Freeze the pilot-gate registration file and its checksum.
3. Run the same five-or-more-repository cohort through all methods.
4. Produce and archive blinded summary plus pre-unblind variance/bootstrap record.
5. Reproduce the pilot in a clean environment.
6. Freeze `PASS`/ `FAIL`/ `BLOCKED`; only `PASS` may unlock confirmatory setup.
7. Unblind and render only after the decision artifact is immutable.

## 11. Risks and mitigations

- Large `/mnt/f` Git worktrees are slow: run heavy provenance and analysis commands in WSL, but keep paths and checksums stable.
- Existing dirty worktree changes may be unrelated: do not reset, checkout, or overwrite them; cite them in provenance and isolate new edits.
- Blinding can leak through filenames, table headers, figures, or logs: test serialized artifacts and terminal output, not only the primary JSON.
- Runtime protocol drift can invalidate manifests: keep pilot controls separate and bind both checksums.
- Auto-approval does not expand sandbox boundaries: use a local WSL Codex session or explicitly configured full access when required.

## 12. Definition of done

The work is complete only when:

- default execution is lazy, journal-backed, resumable, and fail-closed;
- all documented shards use `--resume`;
- `--pilot-blinded` produces no method/status/ranking leakage;
- variance/bootstrap and the decision rule are recorded before unblind;
- the gate has at least five repositories and clean-environment reproduction;
- smoke pilots cannot claim statistical readiness;
- confirmatory execution is blocked without a valid `PASS` gate;
- `make test` and `git diff --check` pass;
- no placeholder/projected value is presented as a result.

## 13. Evidence provenance

GitNexus graph/PDG was unavailable because no repository was indexed in this session. Source evidence was read directly.

Snapshot:
- schema_version: 2
- head_commit: c3d93ab42b9264a6e01b12fe0e4e430b2c2176a8
- global_dirty_digest: sha256:0a2e70420e0583a4d4700f5846d07bc2d5cd634752948d19861f1cd24c6fdaa1
- generated_plan_path: docs/plans/2026-09-17-gitnexus-plan-resume-blinded-pilot-gate.md

Cited paths were recorded by the safe provenance helper, including:
`artifact/scripts/run_slice.py`, `artifact/scripts/analyze.py`, `artifact/scripts/reproduce_results.py`, `artifact/pact_artifact/analysis.py`, `artifact/pact_artifact/coordination/evaluator.py`, `artifact/pact_artifact/coordination/protocol.py`, `artifact/configs/runtime_protocol.yaml`, both runtime pilot scripts, `materialize_audit_v2_runlists.py`, `docs/PLAN.md`, `docs/HANDOFF.md`, and `artifact/tests/test_run_slice_protocol.py`.
