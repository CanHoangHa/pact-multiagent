# Controlled Concurrency Pilot Report

## Status

`EXECUTION_STATUS = BLOCKED`

`BLOCK_REASON = MERGEBENCH_CONTAMINATION`

`INSTRUMENTATION_GATE = NOT_EVALUATED`

`MAIN_PILOT_READY = NOT_EVALUATED`

This report is a controlled-pilot artifact. It does not freeze or claim final `alpha`, `beta`, `C_max`, or `SD_d`.

## Source-derived facts

TravisTorrent remains a historical service-profile source only: 3,881,992 raw rows, 66 columns, 948 projects, and a validated deterministic 50,000-build sample. It does not provide trustworthy observed concurrency, queue state, worker capacity, or scheduler telemetry. No pilot parameter is inferred from TravisTorrent job counts or historical duration alone.

## Experimental results

No measured workload was executed in this round. Two executable Phase 0 candidates were selected from the existing frozen-64/SWE-smith cache inventory after repository-tree/configuration audit:

```text
PHASE0_CANDIDATES = 2
PHASE0_ACCEPTED = 0 (not yet measured)
PHASE0_REJECTED = 0 (not yet measured)
REPOSITORY_SOURCE = artifact/interaction_graph_v1/benchmark_sampling/selected_repositories.parquet
REPOSITORY_LOCATOR_MODE = bare_cache -> request-scoped clone_local
WORKLOAD_IDS = termcolor_termcolor_phase0, chardet_chardet_phase0
BASE_REVISIONS = 3a42086feb35647bc5aa5f1065b0327200da6b9b, 9630f2382faa50b81be2f96fd3dfab5f6739a0ef
```

Preflight passed for both locators: the bare caches exist locally and both exact base commits are materializable. The harness now clones each request into an isolated directory and verifies the detached `HEAD`; it never creates a shared-cache worktree and does not use `artifact/data/repos`.

The declared `psutil==7.2.2` dependency was installed from `artifact/requirements-data.txt`. Memory and disk checks pass, but the resource probe found an active Merge-Bench finalizer (PID 19564), so measured execution is correctly blocked to avoid contamination. The attempted Phase 0 and micro preflight commands wrote `phase0_screening_20260911/phase0_screening.json` and `micro_pilot_state_20260911/micro_pilot_validation.json`; both record `subprocesses_started=false`. No workload subprocess has started in this state.

## Required gate summary

```text
PHASE0_CANDIDATES = 2
PHASE0_ACCEPTED = 0
PHASE0_REJECTED = 0
MICRO_PILOT_CELLS_EXPECTED = 16
MICRO_PILOT_CELLS_COMPLETED = 0 (blocked before Phase 0 baseline screening)
MICRO_PILOT_REQUEST_ROWS = 0 (60 initial request rows when complete)
FAILED_REQUESTS = 0 (no requests submitted)
RETRIES = 0
K_LEVELS = [1, 2, 4, 8]
CAPACITY_SLOTS = [1] for micro; [1, 2] for main design (literal slots only)
WORKLOADS = termcolor_termcolor_phase0, chardet_chardet_phase0
QUEUE_SIGNAL_PRESENT = NOT_RUN
SERVICE_SLOWDOWN_PRESENT = NOT_RUN
HOST_SATURATION_WARNING = BLOCKED_BY_ACTIVE_MERGEBENCH_PROCESS
EXECUTION_STATUS = BLOCKED
BLOCK_REASON = MERGEBENCH_CONTAMINATION
INSTRUMENTATION_GATE = NOT_EVALUATED
MAIN_PILOT_READY = NOT_EVALUATED
```

## Inferences

Interpret only after validation: whether contention exceeds run-to-run noise, whether queue or service time changes, whether effects are stable across workloads, whether literal capacity changes the relationship, whether affine residuals show systematic structure, and whether calibration-workload fits predict the two held-out workloads. A single R² threshold is not a gate.

## Limitations

The pilot is intentionally small, uses local reproducible workloads, and may be confounded by CPU saturation, memory pressure, disk contention, OS scheduling, cache state, or thermal throttling. Historical TravisTorrent profiles are not modern controlled workloads and the eight-workload pilot is not statistically representative of all 50,000 sampled builds. Failed and retried attempts remain part of the evidence and must not be silently replaced.

## Commands

```powershell
python -B -m src.delay_calibration.run_pilot dry-run --phase micro --manifest data/delay_pilot/workload_manifest.json --output-root data/delay_pilot/dry_run_20260911_repo_resolution
python -B -c "from pathlib import Path; from src.delay_calibration.workload_select import load_workload_manifest, check_workload_environment; w=load_workload_manifest(Path('data/delay_pilot/workload_manifest.json')); print(check_workload_environment(w))"
python -B -c "from pathlib import Path; from src.delay_calibration.run_pilot import inspect_resources; print(inspect_resources(Path('data/delay_pilot/resource_check_20260911')))"
python -B -m src.delay_calibration.run_pilot screen --manifest data/delay_pilot/workload_manifest.json --output-root data/delay_pilot/phase0_screening_20260911 --repetitions 3 --warmup
python -B -m src.delay_calibration.run_pilot micro --manifest data/delay_pilot/workload_manifest.json --screening data/delay_pilot/phase0_screening_20260911/phase0_screening.json --output-root data/delay_pilot/micro_pilot_20260911 --seed 20260911
```

## Verification evidence

```text
python -B -m unittest tests.test_delay_calibration_workloads tests.test_delay_calibration_design tests.test_delay_calibration_telemetry tests.test_delay_calibration_harness tests.test_delay_calibration_validation tests.test_delay_calibration_analysis tests.test_delay_calibration_cli
30 focused delay-pilot tests: OK

python -B -m unittest discover -s tests -p 'test_*.py'
160 tests: OK

dry-run micro: PASS, 16 cells and 60 initial request rows
repository/revision preflight: PASS for 2 candidates
resource check: FAIL for measured execution because Merge-Bench PID 19564 is active
screen: preflight executed, then blocked by active Merge-Bench PID 19564; no subprocesses started
micro: preflight only; state artifact is BLOCKED/MERGEBENCH_CONTAMINATION; no subprocesses started
```

The full-suite output includes expected temporary Merge-Bench test conflict messages; the process exited `0` and reported `OK`. The existing worktree also contains unrelated pre-existing Merge-Bench/TravisTorrent modifications; this task added only the delay-pilot subsystem and its documentation/artifacts.

## Deferred execution sequence

Run these commands only after Merge-Bench activity has independently stopped. They are intentionally not scheduled or launched automatically. Use a fresh empty output directory for each attempt.

```powershell
Set-Location F:\Paper\pact-multiagent\artifact

# 1. Resource and repository/revision preflight; exits nonzero if unsafe or contaminated.
python -B -c "import json; from pathlib import Path; from src.delay_calibration.run_pilot import inspect_resources; from src.delay_calibration.workload_select import load_workload_manifest, check_workload_environment; w=load_workload_manifest(Path('data/delay_pilot/workload_manifest.json')); r=inspect_resources(Path('data/delay_pilot/preflight_after_mergebench')); e=check_workload_environment(w); print(json.dumps({'resources':r,'repository_errors':e},indent=2)); raise SystemExit(2 if e or not r.get('measured_execution_allowed') else 0)"

# 2. Phase 0 only: k=1, three measured repetitions/workload, explicit warm-up.
python -B -m src.delay_calibration.run_pilot screen --manifest data/delay_pilot/workload_manifest.json --output-root data/delay_pilot/phase0_after_mergebench --repetitions 3 --warmup

# 3. Inspect Phase 0 acceptance; nonzero means fewer than two stable candidates.
python -B -c "import json; from pathlib import Path; p=Path('data/delay_pilot/phase0_after_mergebench/phase0_screening.json'); d=json.loads(p.read_text(encoding='utf-8')); accepted=[k for k,v in d.get('workloads',{}).items() if v.get('stable')]; print(json.dumps({'PHASE0_CANDIDATES':len(d.get('workloads',{})),'PHASE0_ACCEPTED':len(accepted),'PHASE0_REJECTED':len(d.get('workloads',{}))-len(accepted),'accepted_workloads':accepted},indent=2)); raise SystemExit(0 if len(accepted)>=2 else 2)"

# 4. Run the 16-cell micro-pilot only when step 3 exits zero.
python -B -m src.delay_calibration.run_pilot micro --manifest data/delay_pilot/workload_manifest.json --screening data/delay_pilot/phase0_after_mergebench/phase0_screening.json --output-root data/delay_pilot/micro_pilot_after_mergebench --seed 20260911

# 5. Validate and print the instrumentation gate.
python -B -c "import json; from pathlib import Path; d=json.loads(Path('data/delay_pilot/micro_pilot_after_mergebench/micro_pilot_validation.json').read_text(encoding='utf-8')); print(json.dumps({k:d.get(k) for k in ['EXECUTION_STATUS','BLOCK_REASON','INSTRUMENTATION_GATE','MAIN_PILOT_READY','expected_cells','completed_cells','request_rows','failed_requests','retries']},indent=2)); raise SystemExit(0 if d.get('EXECUTION_STATUS')=='COMPLETED' and d.get('INSTRUMENTATION_GATE') in {'PASS','FAIL'} else 2)"

# 6. STOP. Do not run main pilot, and do not merge/commit/push.
```
