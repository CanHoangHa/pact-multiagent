# Active-v5 Pilot Runbook

This is the only active path for the next Pilot-v9 execution. Historical v4
runs remain `audit_only`; do not resume them with these releases and do not mix
their CSV or JSONL files with active-v5 output.

Every active-v5 shard command uses `--resume`. For a new run, that flag starts
the first missing cell. After interruption it validates the journal and existing
traces, reconstructs the derived CSV, and continues at the first missing cell.
If the journal was not written but a completed trace exists, the runner adopts
that trace only after validating its release, lock, cell, manifest, protocol,
parameter and snapshot identities. A mismatched trace or output without an
authoritative journal fails closed.

The release built from commit `361da326dfbe503033341611cdd511bffa82f860`
(ZIP SHA-256 `653b6aac4f13f433abd15912c5fff9bce8c3a6595225688b7a9fe045a1245beb`)
is withdrawn. Its primary locks incorrectly included ablation cells.

## 1. Freeze source and build one image

Run from the repository root after the final code commit. Tracked files must be
clean; untracked historical results may remain.

```powershell
if (git status --short --untracked-files=no) { throw "tracked worktree is dirty" }

$Source = python artifact/scripts/print_source_identity.py | ConvertFrom-Json
$env:PACT_BUILD_REVISION = $Source.execution_revision
$env:PACT_BUILD_TREE_SHA256 = $Source.repo_tree_sha256

docker compose -f docker/docker-compose.benchmark.yml build benchmark
$env:PACT_EXECUTION_IMAGE = docker image inspect pact-multiagent:benchmark-highs-v2 --format '{{.Id}}'
if ($env:PACT_EXECUTION_IMAGE -notmatch '^sha256:[0-9a-f]{64}$') { throw "invalid image identity" }
```

Every operator must use that exact commit, tracked-tree checksum and Docker
Image ID. Rebuilding after a source change creates a different release.

## 2. Materialize the four releases once

The input ZIP remains read-only. Release descriptors, indexes, locks and later
results use a new output root, so no v4 artifact is overwritten.

```powershell
$env:PACT_INPUT_ROOT = (Resolve-Path artifact/data).Path
$ReleaseSuffix = $Source.execution_revision.Substring(0, 8)
$OutputRootPath = "artifact/results/active_v5_pilot_$ReleaseSuffix"
if (Test-Path $OutputRootPath) { throw "release output must be a clean directory" }
$OutputRoot = New-Item -ItemType Directory $OutputRootPath
$env:PACT_OUTPUT_ROOT = $OutputRoot.FullName

docker compose -f docker/docker-compose.benchmark.yml run --rm -T benchmark `
  artifact/scripts/materialize_active_v5_pilot_release.py `
  --bundle-root . `
  --bundle-zip artifact/data/runtime-inputs/pilot_manifests_v9_bundle.zip `
  --expected-bundle-sha256 49f64887cbacb081925a3ef5a92a44546bfa3ef0c02cac5d2254104b81bf2ccf `
  --shards-root artifact/data/runtime-inputs/pilot_manifests_v9/shards `
  --output-root artifact/data/runtime-outputs/releases `
  --runtime-output-root artifact/data/runtime-outputs `
  --image-digest $env:PACT_EXECUTION_IMAGE `
  --bundle-generation-revision be1021eab65b08d8508a69e0d2469739b8b871f0 `
  --analysis-revision $env:PACT_BUILD_REVISION
```

Acceptance: `release_set.json` reports four releases, 1,080 disjoint manifests,
and the same image/commit/tree identity used above. The four cell counts must be
48,689, 48,689, 49,051, and 49,051; every lock must contain exactly the six
`primary_methods` registered by the protocol. Each shard directory must contain
exactly `release.json`, `cell_plan_lock.json`, and `manifest_index.jsonl`.

## 3. Preflight every shard

Run all four before dispatch. Each command must return `"errors": []`.

```powershell
1..4 | ForEach-Object {
  $Shard = $_.ToString('00')
  docker compose -f docker/docker-compose.benchmark.yml run --rm -T benchmark `
    artifact/scripts/check_setup.py `
    --release "artifact/data/runtime-outputs/releases/shard-$Shard/release.json" `
    --manifest-list "artifact/data/runtime-inputs/pilot_manifests_v9/shards/shard-$Shard.txt" `
    --parameters artifact/configs/parameters.yaml `
    --pilot-blinded --require-solver
  if ($LASTEXITCODE -ne 0) { throw "preflight failed for shard-$Shard" }
}
```

## 4. Fixed shard commands

All commands use the same frozen image and `--resume`, but each has a distinct
release, run ID, output and journal binding.

Khang — shard 01:

```powershell
docker compose -f docker/docker-compose.benchmark.yml run --rm -T benchmark artifact/scripts/run_slice.py --release artifact/data/runtime-outputs/releases/shard-01/release.json --manifest-list artifact/data/runtime-inputs/pilot_manifests_v9/shards/shard-01.txt --methods primary --parameters artifact/configs/parameters.yaml --pilot-blinded --resume --run-id pilot-v9-active-v5-khang-shard-01-primary --runs-root artifact/data/runtime-outputs/raw --output artifact/data/runtime-outputs/results/pilot-v9-active-v5-khang-shard-01-primary.csv
```

Nam — shard 02:

```powershell
docker compose -f docker/docker-compose.benchmark.yml run --rm -T benchmark artifact/scripts/run_slice.py --release artifact/data/runtime-outputs/releases/shard-02/release.json --manifest-list artifact/data/runtime-inputs/pilot_manifests_v9/shards/shard-02.txt --methods primary --parameters artifact/configs/parameters.yaml --pilot-blinded --resume --run-id pilot-v9-active-v5-nam-shard-02-primary --runs-root artifact/data/runtime-outputs/raw --output artifact/data/runtime-outputs/results/pilot-v9-active-v5-nam-shard-02-primary.csv
```

Hà — shard 03:

```powershell
docker compose -f docker/docker-compose.benchmark.yml run --rm -T benchmark artifact/scripts/run_slice.py --release artifact/data/runtime-outputs/releases/shard-03/release.json --manifest-list artifact/data/runtime-inputs/pilot_manifests_v9/shards/shard-03.txt --methods primary --parameters artifact/configs/parameters.yaml --pilot-blinded --resume --run-id pilot-v9-active-v5-ha-shard-03-primary --runs-root artifact/data/runtime-outputs/raw --output artifact/data/runtime-outputs/results/pilot-v9-active-v5-ha-shard-03-primary.csv
```

Khánh — shard 04:

```powershell
docker compose -f docker/docker-compose.benchmark.yml run --rm -T benchmark artifact/scripts/run_slice.py --release artifact/data/runtime-outputs/releases/shard-04/release.json --manifest-list artifact/data/runtime-inputs/pilot_manifests_v9/shards/shard-04.txt --methods primary --parameters artifact/configs/parameters.yaml --pilot-blinded --resume --run-id pilot-v9-active-v5-khanh-shard-04-primary --runs-root artifact/data/runtime-outputs/raw --output artifact/data/runtime-outputs/results/pilot-v9-active-v5-khanh-shard-04-primary.csv
```

Do not add `--gamma`, do not change the method set, and do not reuse a v4 run
ID. Raw traces and CSV files remain pilot evidence, not confirmatory results.
