# Controlled Concurrency Pilot Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task with review checkpoints.

**Goal:** Build a reusable, reproducible controlled-concurrency pilot that produces trustworthy per-request queue/service observations and evaluates the Proposal's affine delay candidate without prematurely estimating final parameters.

**Architecture:** Add an isolated `artifact/src/delay_calibration/` package. Deterministic design and workload-manifest validation feed a capacity-bounded subprocess harness; telemetry is persisted at individual-attempt grain, validated without silent repair, and analyzed with workload/capacity-specific baselines plus affine, quadratic, null, and held-out diagnostics. The CLI supports dry-run, Phase 0, and micro-pilot, while main-pilot execution remains explicit and gated.

**Tech Stack:** Python 3.14-compatible standard library, `pyarrow==25.0.1`, `psutil==7.2.2`, and the repository's existing `unittest` suite.

**Spec:** `docs/superpowers/specs/2026-09-11-controlled-concurrency-pilot-design.md`

## Global Constraints

- Do not modify Proposal text, frozen SWE-Smith selection, validated TravisTorrent sample, or Merge-Bench artifacts.
- Do not infer `k` or `C_max` from TravisTorrent fields.
- `16` and `192` refer to cells/batches; each cell emits exactly `k_requested` individual request-attempt rows.
- Main design is 8 workloads × 4 `k` levels `{1,2,4,8}` × 3 repetitions × 2 literal capacities.
- Use fixed seed `20260911` unless an existing project convention is found; persist it in manifests.
- Do not execute the main 192-cell pilot in this task.
- Never overwrite failed attempts; retries use a new attempt row and provenance.
- Preserve dirty Merge-Bench worktree state and avoid `git clean`, reset, cache deletion, or global expensive processes.

## Planned files

- Create `artifact/src/delay_calibration/__init__.py`: public package exports and version constants.
- Create `artifact/src/delay_calibration/models.py`: typed workload, cell, attempt, and validation data structures.
- Create `artifact/src/delay_calibration/workload_select.py`: workload-manifest validation and Phase 0 baseline screening.
- Create `artifact/src/delay_calibration/design.py`: micro/main cell generation, fold separation, and seeded randomized order.
- Create `artifact/src/delay_calibration/telemetry.py`: timestamp arithmetic, event snapshots, and host telemetry.
- Create `artifact/src/delay_calibration/harness.py`: isolated subprocess execution under literal capacity slots and retry retention.
- Create `artifact/src/delay_calibration/validate.py`: structural and timing invariant checks plus gate computation.
- Create `artifact/src/delay_calibration/analyze_pilot.py`: summary metrics, affine/quadratic fits, null/linear/nonlinear diagnostics, and held-out evaluation.
- Create `artifact/src/delay_calibration/run_pilot.py`: dry-run, screen, micro, and main-design CLI commands.
- Create `artifact/data/delay_pilot/workload_manifest.json`: schema-valid candidate manifest; no fabricated workloads are inserted.
- Create `artifact/data/delay_pilot/README.md`: units, commands, output grain, and safety rules.
- Create `artifact/reports/delay_pilot_report.md`: source facts, experimental results, inference, limitations, and explicit gate fields.
- Create focused tests under `artifact/tests/test_delay_calibration_*.py`.

### Task 1: Package contracts and workload manifest

**Files:**
- Create: `artifact/src/delay_calibration/__init__.py`
- Create: `artifact/src/delay_calibration/models.py`
- Create: `artifact/src/delay_calibration/workload_select.py`
- Create: `artifact/data/delay_pilot/workload_manifest.json`
- Test: `artifact/tests/test_delay_calibration_workloads.py`

**Interfaces:**
- `WorkloadSpec.from_dict(mapping) -> WorkloadSpec`
- `load_workload_manifest(path) -> list[WorkloadSpec]`
- `validate_workloads(workloads, expected_count=None) -> list[str]`
- `screen_k1_baselines(workloads, runner, measured_repetitions=3, warmup=False) -> dict`

- [ ] Write tests that reject missing repository revision, empty command, non-positive timeout, network-required workloads, duplicate IDs, and invalid folds.
- [ ] Run `python -B -m unittest tests.test_delay_calibration_workloads`; confirm failure because the package does not exist.
- [ ] Implement immutable dataclasses and strict manifest parsing. Require `workload_id`, `repository_id`, `repository_path`, `repository_commit`, `command`, `timeout_seconds`, `size_stratum`, `runtime_class`, `fold`, and `network_required=false`.
- [ ] Implement Phase 0 screening through an injected runner so tests can mark a warm-up separately and verify it is excluded from measured statistics.
- [ ] Add a manifest containing only documented candidate entries discovered from local reproducible repositories; if fewer than eight valid candidates exist, record an empty/partial candidate manifest with a machine-readable reason instead of inventing workloads.
- [ ] Run the focused tests and confirm pass.

### Task 2: Deterministic experimental design

**Files:**
- Create: `artifact/src/delay_calibration/design.py`
- Test: `artifact/tests/test_delay_calibration_design.py`

**Interfaces:**
- `build_micro_design(workloads, capacities=(1,), k_levels=(1,2,4,8), repetitions=2, seed=20260911) -> PilotDesign`
- `build_main_design(workloads, capacities=(1,2), k_levels=(1,2,4,8), repetitions=3, seed=20260911) -> PilotDesign`
- `randomized_execution_order(design) -> list[ExperimentCell]`

- [ ] Write tests for 16 micro cells, 192 main cells, exactly `k_requested` request slots per cell, deterministic order, and no calibration/held-out overlap.
- [ ] Run the focused tests and confirm the expected missing-symbol failures.
- [ ] Implement cell IDs, batch IDs, explicit literal capacities, and per-cell request indices. Randomize `(k, repetition)` within each `(workload, capacity)` block using the persisted seed; do not group by `k` globally.
- [ ] Enforce two calibration and two held-out workloads for micro tests only as needed; enforce exactly six calibration and two held-out workloads for main design.
- [ ] Serialize design manifests with design version, seed, code SHA, workload identities, capacities, and cell/request counts.
- [ ] Run focused tests and confirm pass.

### Task 3: Telemetry and capacity-bounded harness

**Files:**
- Create: `artifact/src/delay_calibration/telemetry.py`
- Create: `artifact/src/delay_calibration/harness.py`
- Test: `artifact/tests/test_delay_calibration_harness.py`
- Test: `artifact/tests/test_delay_calibration_telemetry.py`

**Interfaces:**
- `derive_timings(enqueue_ts, start_ts, finish_ts) -> dict[str, float]`
- `run_cell(cell, workload, output_root, max_attempts=1) -> list[dict]`
- `CapacityHarness(capacity_slots).run(requests, executor) -> list[dict]`

- [ ] Write tests proving exact `k` submissions, queuing when `k > capacity`, ordered timestamps, isolated request directories, and distinct retry attempts.
- [ ] Run focused tests and confirm failure before implementation.
- [ ] Implement a lock-protected capacity gate backed by a bounded worker executor. Record running/queued counts at enqueue and start; never substitute requested `k` for observed counts.
- [ ] Launch each command in an isolated `run_id/batch_id/request_index/attempt` directory. Capture worker identifier, subprocess PID, exit code, timeout, cancellation, status, stdout/stderr paths, and repository revision.
- [ ] Use UTC epoch seconds for event fields and compute queue/service/turnaround from those events. Record a host snapshot at enqueue/start/finish using `psutil` when available; record telemetry-unavailable reasons rather than failing correctness on optional thermal data.
- [ ] Retain every failed attempt. A retry gets a new `run_id`, incremented `attempt`, and shared `logical_request_id`.
- [ ] Run focused tests and confirm pass.

### Task 4: Validation and instrumentation gate

**Files:**
- Create: `artifact/src/delay_calibration/validate.py`
- Test: `artifact/tests/test_delay_calibration_validation.py`

**Interfaces:**
- `validate_attempt_rows(rows, design) -> ValidationResult`
- `validate_cells(rows, design) -> ValidationResult`
- `instrumentation_gate(rows, design, workload_results) -> dict`

- [ ] Write tests for duplicate IDs, missing identities, invalid `k`/capacity, impossible timing arithmetic, wrong per-cell request counts, incomplete repetitions, output collisions, orphan rows, and stale-process diagnostics.
- [ ] Run focused tests and observe the intended failures.
- [ ] Implement fail-closed validation that flags invalid rows without dropping them. Count cells/batches separately from individual request rows, and allow multiple attempts only when linked to one logical request.
- [ ] Compute explicit `INSTRUMENTATION_GATE` using timestamp completeness/order, request-count correctness, capacity enforcement evidence, plausibility, isolation, failure retention, stale-process checks, and baseline stability diagnostics.
- [ ] Persist `micro_pilot_validation.json` with `INSTRUMENTATION_GATE`, expected/completed cells, request rows, failures, retries, k/capacity/workload lists, queue/service signals, host warning, and `MAIN_PILOT_READY`.
- [ ] Run focused tests and confirm pass.

### Task 5: Analysis and synthetic scientific checks

**Files:**
- Create: `artifact/src/delay_calibration/analyze_pilot.py`
- Test: `artifact/tests/test_delay_calibration_analysis.py`

**Interfaces:**
- `summarize_rows(rows, primary_metric="turnaround_seconds") -> list[dict]`
- `fit_diagnostics(summary_rows, calibration_workloads, heldout_workloads) -> dict`
- `analyze_pilot(rows, design) -> dict`

- [ ] Write synthetic tests for null, known-linear, and known-quadratic contention. Assert the diagnostics distinguish signal/no-signal and quadratic improvement without using a single R² cutoff.
- [ ] Run focused tests and confirm failure before implementation.
- [ ] Implement median/p95 raw queue/service/turnaround summaries and `B_(w,C)=median(T_(w,k=1,C))`. Emit delta delay and slowdown without removing raw metrics.
- [ ] Implement least-squares affine and quadratic diagnostics over calibration workload summaries, residuals by `k`, slope variation by workload/capacity, signal-vs-noise summaries, direction checks, capacity-response contrasts, and held-out prediction errors.
- [ ] Emit interpretive flags `AFFINE_PLAUSIBLE`, `AFFINE_SYSTEMATIC_RESIDUAL`, `CONTENTion_SIGNAL`, `CAPACITY_RESPONSE`, `HELDOUT_SIGNAL`, and `HOST_SATURATION_WARNING`; these are pilot diagnostics, not final parameter claims.
- [ ] Run focused tests and confirm pass.

### Task 6: CLI, dry-run, reports, and safety checks

**Files:**
- Create: `artifact/src/delay_calibration/run_pilot.py`
- Create: `artifact/data/delay_pilot/README.md`
- Create: `artifact/reports/delay_pilot_report.md`
- Test: `artifact/tests/test_delay_calibration_cli.py`

**Interfaces:**
- `python -m src.delay_calibration.run_pilot dry-run --manifest ... --phase micro`
- `python -m src.delay_calibration.run_pilot screen --manifest ... --repetitions 3`
- `python -m src.delay_calibration.run_pilot micro --manifest ... --output-root ...`
- `python -m src.delay_calibration.run_pilot main-design --manifest ... --output-root ...`

- [ ] Write CLI tests proving dry-run emits a design without subprocesses, micro requires a valid two-workload manifest, and no command path launches the main 192-cell execution.
- [ ] Run focused tests and confirm failure before implementation.
- [ ] Implement CLI output to Parquet/JSON, with explicit environment/resource checks before measured execution. Refuse to run if the manifest is incomplete, output namespace is non-empty/colliding, or host conditions violate the configured safety guard.
- [ ] Implement `main-design` as a non-executing command that writes the exact reviewed 192-cell command/configuration.
- [ ] Write the report template with required source facts, experimental results, inferences, limitations, gate fields, and explicit non-claims for `alpha`, `beta`, `C_max`, and `SD_d`.
- [ ] Run focused tests and confirm pass.

### Task 7: Verification and optional bounded execution

**Files:**
- Modify: `artifact/README.md` or `artifact/data/README.md` only if command documentation is missing
- Modify: `artifact/reports/delay_pilot_report.md` with verified results

- [ ] Run focused tests for every new module.
- [ ] Run `python -B -m unittest discover -s tests -p 'test_*.py'` from `artifact` and record the exact result.
- [ ] Run dry-run and inspect generated cell/request counts, seed, code SHA, and output paths.
- [ ] Inspect CPU, memory, disk, active processes, and Merge-Bench activity before measured execution. Do not clean or stop unrelated work.
- [ ] Run Phase 0 only if at least two valid reproducible workloads and safe resources are available; otherwise write an explicit blocked diagnostic and do not fabricate results.
- [ ] If Phase 0 is valid, run exactly the 16-cell micro-pilot only after the gate preconditions pass. Validate artifacts and write `INSTRUMENTATION_GATE = PASS|FAIL` and `MAIN_PILOT_READY = YES|NO`.
- [ ] Never run the main 192-cell pilot in this task. Report its exact command/configuration only.
- [ ] Re-run focused/full tests after any report or documentation change and inspect `git status` to confirm TravisTorrent and Merge-Bench artifacts were not modified by the pilot.

## Execution status (2026-09-11)

- Tasks 1–6 implemented with RED/GREEN focused tests; the subsystem focused suite is green.
- Full existing suite is green at 155 tests.
- Dry-run and main-design were executed; micro dry-run correctly emitted a blocked result with no subprocesses.
- Phase 0 and measured micro-pilot were not launched because the manifest has zero local Git checkouts and the host resource probe lacks `psutil`; no experimental result is fabricated.
- The main 192-cell pilot was not launched.
