# Candidate benchmark release notes

Release: `benchmark_package_highs_v1_20260917`

This package is for the trace-driven static-allocation **candidate audit
benchmark**. It is not confirmatory output. Confirmatory execution remains
`NOT_RUN`.

## Contents and required data

Keep the repository-relative layout unchanged. The package is expected at:

```text
artifact/interaction_graph_v3/workload_revision_v3/benchmark_package_highs_v1_20260917/
```

The package contains the runtime protocol, frozen parameters snapshot,
COCHANGE-only graph inputs, 8 physical JSONL shards, 4 logical audit-v2
runlists, candidate manifest index, and the HiGHS pilot.

The full candidate manifest JSON release is external because it is about
7.87 GiB. Place it at exactly:

```text
artifact/interaction_graph_v3/workload_revision_v3/episode_manifests_candidate_v3_20260916/
```

It must contain 9,261 manifest JSON files plus:

```text
candidate_release_binding_report.json
manifest_index.parquet
manifest_release_validation_report.json
```

Expected candidate index SHA-256:

```text
8c8dc360012060300989a8ced7b21797e6341834a2768d7144df8be286ebfa34
```

The package manifest and `checksums.sha256` are the authoritative checksums
for the package files. Do not rename, rewrite, normalize, or regenerate the
candidate manifest release.

## Docker execution

The repository provides `docker/Dockerfile.benchmark` and
`docker/docker-compose.benchmark.yml`. The image pins the benchmark solver extras
(`pulp==3.2.1`, `highspy==1.15.1`) and installs `git` for the setup gate. The
large candidate release is deliberately mounted from the host; it is not
copied into the image. The root `.dockerignore` stays at repository root because
the Compose build context is the repository root.

On Windows, clone near a drive root (for example `F:\pact-multiagent`) or enable
Windows long-path support before checkout. The external candidate payload must
remain at the exact v3 path above; do not rename it to a legacy v2 path.

From the repository root:

```powershell
docker compose -f docker/docker-compose.benchmark.yml build benchmark
```

Verify the assigned logical shard through Docker:

```powershell
docker compose -f docker/docker-compose.benchmark.yml run --rm benchmark `
  artifact/scripts/check_setup.py `
  --protocol artifact/configs/runtime_protocol.yaml `
  --parameters artifact/configs/parameters.yaml `
  --require-solver `
  --manifest-list artifact/interaction_graph_v3/workload_revision_v3/audit_runlists/shard-01.txt
```

Run the benchmark through Docker after preflight passes:

```powershell
$runId = "audit-v2-shard-01-<operator>"
$list = "artifact/interaction_graph_v3/workload_revision_v3/audit_runlists/shard-01.txt"

docker compose -f docker/docker-compose.benchmark.yml run --rm benchmark `
  artifact/scripts/run_slice.py `
  --protocol artifact/configs/runtime_protocol.yaml `
  --parameters artifact/configs/parameters.yaml `
  --manifest-list $list `
  --methods primary `
  --run-id $runId `
  --resume `
  --runs-root artifact/runs/raw `
  --output "artifact/results/episode_level/${runId}-primary.csv"
```

Run the `ablations` pass with the same run ID and a separate output file.
The bind mount must expose the external candidate release at the exact path
listed above.

## Frozen execution controls

- Backend: HiGHS `1.15.1`.
- Solver time limit: `1.0` seconds.
- Process time limit: `2.0` seconds.
- Threads: `1`.
- Relative gap: `0.0`.
- Seed slots: `0..5`; repetitions: `6`.
- Primary gamma: `1.0`.
- Activation order: `hash_shuffle_v1`.
- Tie-breaking: `task_local_sha256_v1`.
- Runtime protocol effective checksum:
  `5f63f9b2f8dd214045a5016c52c2dabfbdba21511d88666a0197b5d21aecb33d`.
- Parameters file checksum:
  `30fba9f7dc37eebb7849609a863049b09e1a3b4b48cd68a99b80934889d8c4c6`.

Do not change solver limits, seeds, activation order, methods, parameters, or
manifest contents after observing results. A timeout without a verified
incumbent is non-reportable; do not increase limits to force a PASS.

## Install and preflight

Run from the repository root:

```powershell
python -m pip install -e ".[all]"
```

Run preflight for the assigned logical shard. Replace `shard-01` as needed:

```powershell
python artifact/scripts/check_setup.py `
  --protocol artifact/configs/runtime_protocol.yaml `
  --parameters artifact/configs/parameters.yaml `
  --require-solver `
  --manifest-list artifact/interaction_graph_v3/workload_revision_v3/audit_runlists/shard-01.txt
```

Do not start allocation if preflight fails. Send the complete error output to
the coordinator; do not silently fall back to a v2 path, legacy manifest
seed/order, CBC, or compatibility mode.

## Shard assignment

There are 8 physical JSONL files but 4 logical audit-v2 assignments:

| Logical runlist | Physical files |
| --- | --- |
| `shard-01.txt` | `shard-00.jsonl` + `shard-04.jsonl` |
| `shard-02.txt` | `shard-01.jsonl` + `shard-05.jsonl` |
| `shard-03.txt` | `shard-02.jsonl` + `shard-06.jsonl` |
| `shard-04.txt` | `shard-03.jsonl` + `shard-07.jsonl` |

Each operator owns one complete logical runlist and runs all primary and
ablation methods on that list. Do not split a logical runlist between
operators unless the coordinator records a new assignment.

## Run the benchmark

Use a unique run ID containing the logical shard and operator name. The same
run ID may be used for the primary and ablation passes because their method
names occupy separate trace paths.

Example for `shard-01`:

```powershell
$runId = "audit-v2-shard-01-<operator>"
$list = "artifact/interaction_graph_v3/workload_revision_v3/audit_runlists/shard-01.txt"

python artifact/scripts/run_slice.py `
  --protocol artifact/configs/runtime_protocol.yaml `
  --parameters artifact/configs/parameters.yaml `
  --manifest-list $list `
  --methods primary `
  --run-id $runId `
  --resume `
  --runs-root artifact/runs/raw `
  --output "artifact/results/episode_level/${runId}-primary.csv"

python artifact/scripts/run_slice.py `
  --protocol artifact/configs/runtime_protocol.yaml `
  --parameters artifact/configs/parameters.yaml `
  --manifest-list $list `
  --methods ablations `
  --run-id $runId `
  --resume `
  --runs-root artifact/runs/raw `
  --output "artifact/results/episode_level/${runId}-ablations.csv"
```

The primary methods are `independent_choice`, `fixed_order_greedy`,
`conflict_aware_greedy`, `central_greedy`, `ilp`, and `pact`. The ablations
are `pact_no_prices`, `pact_congestion_only`, `pact_conflict_only`, and
`pact_log_linear`.

The default production run uses gamma `1.0`. Gamma sensitivity points `0.25`
and `4.0` must only be run when explicitly assigned by the coordinator; use a
separate run ID for each sensitivity point and pass `--gamma` explicitly.

`--resume` is required for shard execution. It streams one runtime cell at a
time, validates an existing trace's manifest/protocol/seed/repetition identity,
and checkpoints to `<output>.journal.jsonl` after every cell. Preserve the
journal with the raw JSONL traces; an incomplete or mismatched trace fails
closed and must not be overwritten.

## Outputs and handoff

Canonical raw traces are JSONL files under:

```text
artifact/runs/raw/<run-id>/<episode-id>/<method>/gamma-<gamma>/slot-<slot>/rep-<repetition>/events.jsonl
```

Keep all raw JSONL traces, including failed or timed-out cells. Derived CSV
files are convenience outputs and must not replace the raw traces.

When handing off, provide:

1. The run ID and logical shard.
2. The exact commit or repository revision used.
3. The preflight output.
4. The generated episode-level CSV files.
5. The complete `artifact/runs/raw/<run-id>/` directory.
6. Any solver/process failure messages.

Use a new run ID for retries. Never overwrite an existing trace, edit a trace
by hand, or report candidate rows as confirmatory results.

## Explicit exclusions

Do not include or use confirmatory manifests, `interaction_graph_v2` release
paths, `.pytest-temp-*` directories, old CBC pilot outputs, or diagnostic
artifacts as benchmark inputs. The Interaction Graph release used here is the
v3 DAG-derived, `COCHANGE-only` candidate release included in this package.
