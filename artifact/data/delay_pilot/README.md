# TravisTorrent-backed controlled delay calibration

> **Scope status:** this package is retained as a deferred data-workstream
> extension. The confirmatory allocation study currently consumes the declared,
> pre-registered values in `artifact/configs/parameters.yaml`; it does not consume
> coefficients from TravisTorrent or any output in this directory. Nothing below
> should be described as a source of the frozen confirmatory parameters unless a
> later protocol explicitly reactivates, validates, and freezes this pipeline.

This pipeline turns the frozen TravisTorrent build sample into a historical
workload prior, then estimates delay from a controlled concurrency experiment.
TravisTorrent is not treated as direct evidence for queue coefficients because
it has no trustworthy observation of concurrent occupancy or available worker
capacity.

## Data and measurement contract

- `data/normalized/travis_delay_sample.parquet` is a deterministic 50,000-build,
  inverse-probability-weighted sample. Normalization now creates it automatically.
- Only eligible rows with positive duration enter the profile. Project-level
  train/validation/test assignment is checked for leakage.
- `workload_manifest.json` remains a two-workload smoke/micro manifest. It is not
  a production workload population.
- The production manifest must contain exactly eight pinned, offline workloads:
  six calibration workloads and two held-out workloads on eight distinct
  repositories. It must cover all three size and runtime classes.
- Each production workload records its TravisTorrent size/era stratum, duration
  quantile target, resource class, expected exit codes, pinned commit, and
  deterministic command.
- The capacity sweep uses only the six calibration repositories with
  `k={1,2,4,8}`, literal capacities `{1,2,4,8}`, and three repetitions: 288
  cells and 1,080 initial request rows. The two held-out repositories are never
  executed during this step.
- `C_max` is the smallest even candidate whose median saturated-cell turnaround
  improves by less than 10% when capacity doubles. An inconclusive sweep blocks
  production instead of fabricating a value.
- After `C_max` is measured, the proposal factors are materialized literally as
  `{C_max/2,C_max,2*C_max}`. The eight-workload production design therefore has
  288 cells and 1,080 initial request rows (216 calibration cells and 72 held-out
  cells).

The checked-in schema is
`data/delay_pilot/main_workload_manifest.schema.json`. A production manifest is
deliberately not fabricated from TravisTorrent project names: every selected
repository also needs a locally available pinned snapshot and a verified offline
command.

## Execution order

Run commands from `artifact/`. Use a fresh output directory unless resuming a
main run with `--resume`.

1. Normalize all pinned sources. This also creates the 50,000-build sample and
   its metadata.

   ```powershell
   python -m pact_artifact.data.pipeline.normalize_all
   ```

2. Freeze the TravisTorrent historical profile.

   ```powershell
   python -m pact_artifact.data.delay_calibration.run_pilot profile --sample data/normalized/travis_delay_sample.parquet --output data/delay_pilot/travis_historical_profile.json --language python
   ```

3. Run the two-workload smoke pilot. Screening must complete and every workload
   must have a stable measured `k=1` baseline before micro can run.

   ```powershell
   python -m pact_artifact.data.delay_calibration.run_pilot dry-run --manifest data/delay_pilot/workload_manifest.json --phase micro --output-root data/delay_pilot/dry_run_micro
   python -m pact_artifact.data.delay_calibration.run_pilot screen --manifest data/delay_pilot/workload_manifest.json --output-root data/delay_pilot/phase0_micro --repetitions 3 --warmup
   python -m pact_artifact.data.delay_calibration.run_pilot micro --manifest data/delay_pilot/workload_manifest.json --screening data/delay_pilot/phase0_micro/phase0_screening.json --output-root data/delay_pilot/micro
   ```

4. Prepare and review `data/delay_pilot/main_workload_manifest.json`, then screen
   all eight workloads. Do not reuse the two-workload smoke screening artifact.

   ```powershell
   python -m pact_artifact.data.delay_calibration.run_pilot screen --manifest data/delay_pilot/main_workload_manifest.json --output-root data/delay_pilot/phase0_main --repetitions 3 --warmup
   ```

5. Review and execute the calibration-only capacity sweep. It writes
   `capacity_evidence.json`; the command exits non-zero if no candidate satisfies
   the locked 10% saturation rule. Measurement is offline and resumable.

   ```powershell
   python -m pact_artifact.data.delay_calibration.run_pilot capacity-design --manifest data/delay_pilot/main_workload_manifest.json --output-root data/delay_pilot/capacity_design
   python -m pact_artifact.data.delay_calibration.run_pilot capacity-sweep --manifest data/delay_pilot/main_workload_manifest.json --historical-profile data/delay_pilot/travis_historical_profile.json --screening data/delay_pilot/phase0_main/phase0_screening.json --micro-validation data/delay_pilot/micro/micro_pilot_validation.json --capacity-preregistration data/delay_pilot/capacity_design/capacity_sweep_execution_config.json --output-root data/delay_pilot/capacity_sweep --repetitions 3
   ```

6. Generate the proposal-compatible main design, then run the six calibration
   repositories. `C_max` comes from the evidence artifact, never from a manual
   declaration. The held-out relative-MAE limit defaults to the pre-registered
   artifact rule of `0.20` and is frozen in the model lock.

   ```powershell
   python -m pact_artifact.data.delay_calibration.run_pilot main-design --manifest data/delay_pilot/main_workload_manifest.json --capacity-evidence data/delay_pilot/capacity_sweep/capacity_evidence.json --output-root data/delay_pilot/main_design
   python -m pact_artifact.data.delay_calibration.run_pilot main-calibration --manifest data/delay_pilot/main_workload_manifest.json --historical-profile data/delay_pilot/travis_historical_profile.json --screening data/delay_pilot/phase0_main/phase0_screening.json --micro-validation data/delay_pilot/micro/micro_pilot_validation.json --capacity-evidence data/delay_pilot/capacity_sweep/capacity_evidence.json --output-root data/delay_pilot/main_calibration --repetitions 3 --cmax-mode measured --max-heldout-relative-mae 0.20
   ```

7. Run the untouched held-out workloads using the calibration lock. Checkpoints
   are validated before reuse.

   ```powershell
   python -m pact_artifact.data.delay_calibration.run_pilot main-heldout --manifest data/delay_pilot/main_workload_manifest.json --historical-profile data/delay_pilot/travis_historical_profile.json --screening data/delay_pilot/phase0_main/phase0_screening.json --micro-validation data/delay_pilot/micro/micro_pilot_validation.json --capacity-evidence data/delay_pilot/capacity_sweep/capacity_evidence.json --calibration-lock data/delay_pilot/main_calibration/calibration_model_lock.json --output-root data/delay_pilot/main_heldout --repetitions 3
   ```

8. Freeze consumer parameters. Finalization refuses a modified calibration
   summary, a changed held-out set, a changed `C_max`, or a post-hoc error
   threshold. It emits `FINAL` only when every gate passes.

   ```powershell
   python -m pact_artifact.data.delay_calibration.run_pilot finalize --manifest data/delay_pilot/main_workload_manifest.json --historical-profile data/delay_pilot/travis_historical_profile.json --calibration-summary data/delay_pilot/main_calibration/main_calibration_pilot_summary.parquet --heldout-summary data/delay_pilot/main_heldout/main_held_out_pilot_summary.parquet --heldout-validation data/delay_pilot/main_heldout/main_held_out_pilot_validation.json --capacity-evidence data/delay_pilot/capacity_sweep/capacity_evidence.json --calibration-lock data/delay_pilot/main_calibration/calibration_model_lock.json --cmax-mode measured --max-heldout-relative-mae 0.20 --output data/delay_pilot/delay_parameters.json
   ```

## Outputs and interpretation

Every request retains queue, service, and turnaround time separately, plus
monotonic clocks, host snapshots, process-tree peak RSS, CPU time, and I/O. The
primary class-aware model is the normalized affine relation
`d_r(q) = alpha_r*q + beta_r`, where `q=max(0,k/C-1)`, `beta_r` is the
`k=1` baseline for the same workload and literal capacity, and the shared
class-level coefficient determines `alpha_r=beta_r*alpha_relative`. Baselines
are never pooled across fast and slow workloads. The equivalent saturated
branch in literal concurrency is exported for every workload/capacity pair.
The quadratic fit is diagnostic only. Production instrumentation requires at
least 95% process-telemetry coverage. Parameter intervals use a deterministic
2,000-iteration workload-cluster bootstrap within each resource class.

The final artifact is valid only for the measured `k` domain. PACT must reject
occupancy above the frozen maximum or a worker capacity outside the measured
`{C_max/2,C_max,2*C_max}` set unless a separate stress-validation artifact
extends the domain. `SD_d` is not inferred from historical TravisTorrent
variance; it remains a paired repository-level estimate from the registered
production experiment.

## Run04 confirmatory recovery

`run03` remains immutable diagnostic evidence: its instrumentation passed, but
the pooled-baseline model failed held-out relative MAE. Because its held-out
outcomes were inspected during the model correction, `dbader/schedule` and
`pre-commit/pre-commit-hooks` are development data and are not reused for
confirmation.

`main_workload_manifest_run04.json` keeps the same six calibration repositories
and replaces only the held-out pair with pinned, offline `pika/pika` and
`inveniosoftware/dictdiffer` snapshots selected from the TravisTorrent test
fold. `relock-calibration` reuses the successful run03 calibration summary,
records the post-hoc provenance, freezes the normalized model and 20% gate, and
does not execute a subprocess. The capacity sweep is reusable because it used
only the unchanged six calibration workloads.

From the repository root, run the complete confirmatory sequence with:

```cmd
run_travis_confirmatory_run04.cmd
```

The script performs fresh phase-0 screening, creates the revised model lock,
runs only the 72 new held-out cells (270 initial requests), and finalizes. A
nonzero exit means a gate failed; it must not be bypassed by loosening the 20%
threshold.
