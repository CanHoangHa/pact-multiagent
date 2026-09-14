# Controlled delay pilot

This directory contains manifests and generated observations for the controlled concurrency pilot. It is separate from `data/normalized/` and does not rewrite TravisTorrent or Merge-Bench artifacts.

The workload manifest is one JSON object with a `workloads` list. Every workload must pin a repository path and commit, deterministic command, timeout, size/runtime class, fold (`calibration` or `held_out`), and `network_required: false`. One request attempt is one row in `*_pilot_runs.parquet`; a cell/batch emits exactly `k_requested` initial rows and retries add new rows with a new `run_id` and incremented `attempt`.

All event timestamps are UTC epoch seconds. `queue_seconds`, `service_seconds`, and `turnaround_seconds` are retained as separate derived fields. `capacity_slots` is a literal enforced worker-slot count; it is never called `C_max` or a fraction of `C_max`.

Run from `artifact/`:

```powershell
python -m pact_artifact.data.delay_calibration.run_pilot dry-run --manifest artifact/data/delay_pilot/workload_manifest.json --phase micro --output-root artifact/data/delay_pilot/dry_run_micro
python -m pact_artifact.data.delay_calibration.run_pilot screen --manifest artifact/data/delay_pilot/workload_manifest.json --output-root artifact/data/delay_pilot/phase0 --repetitions 3 --warmup
python -m pact_artifact.data.delay_calibration.run_pilot micro --manifest artifact/data/delay_pilot/workload_manifest.json --screening artifact/data/delay_pilot/phase0/phase0_screening.json --output-root artifact/data/delay_pilot/micro
python -m pact_artifact.data.delay_calibration.run_pilot main-design --manifest artifact/data/delay_pilot/workload_manifest.json --output-root artifact/data/delay_pilot/main_design
```

The screen and micro commands refuse incomplete manifests, contaminated/non-empty output namespaces, unsafe resources, and unstable baseline prerequisites. `main-design` only writes the 192-cell configuration; it does not execute the main pilot.
