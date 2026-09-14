# Controlled Concurrency Pilot Design

## Scope

This subsystem creates reproducible controlled-concurrency observations for the PACT delay-function pilot. TravisTorrent is used only as a historical service-profile guide. It is not used to infer runtime concurrency, queue state, worker capacity, `C_max`, scheduler variance, `alpha`, or `beta`.

The pilot has three executable stages:

1. Phase 0 screens reproducible workloads with three measured `k=1` repetitions by default, with explicitly marked warm-up runs excluded from measured statistics.
2. The micro-pilot contains 16 experimental cells: two workloads, four `k` levels, two repetitions, and one literal capacity. Each cell submits exactly `k` independent requests and therefore emits `k` request rows.
3. The main design contains 192 cells: eight workloads, four `k` levels, three repetitions, and two literal capacity settings. Six workloads are calibration workloads and two are held out.

## Architecture

`design.py` owns deterministic cell construction and randomized execution order. `workload_select.py` validates the workload manifest and computes Phase 0 baseline stability. `harness.py` owns explicit capacity enforcement and per-request execution isolation. `telemetry.py` records wall-clock events, derived timings, worker/process state, and best-effort host snapshots. `validate.py` checks invariants without repairing rows. `analyze_pilot.py` computes raw queue/service/turnaround summaries, workload/capacity-specific baseline deltas, normalized slowdown, affine and quadratic diagnostics, calibration/held-out predictions, and confounding warnings. `run_pilot.py` is the only CLI entry point and supports dry-run, screening, and micro execution; it never launches the 192-cell main pilot automatically.

## Scientific contracts

- `k_requested`, `capacity_slots`, observed running counts, and observed queued counts are separate fields.
- Capacity is a literal enforced worker/resource-slot count and is never labeled as a fraction or multiple of `C_max`.
- One row represents one individual request attempt. A retry receives a new unique `run_id`, a higher `attempt`, and a shared logical-request identifier.
- Queue, service, and turnaround timings remain separate. The primary end-to-end metric is turnaround time, while queue/service effects are analyzed separately.
- Pilot output is evidence for deciding whether a later calibration is justified. It never freezes final `alpha`, `beta`, `C_max`, or `SD_d`.
- Failure, timeout, cancellation, and retry rows are retained.
- Main-pilot execution is a separately reviewed command and is not run in this task.

