# Confirmatory v6 log-linear exploratory sensitivity r1 runbook

> **SUPERSEDED — DO NOT DISPATCH OR RESUME.** The r1 image rejects its locked
> selection provenance before the first cell. Use
> `CONFIRMATORY_V6_LOG_LINEAR_SENSITIVITY_R2_RERELEASE_UBUNTU.md` to build and
> review the corrective r2 release.

This runbook selects a locked pre-outcome 25% manifest subset and creates a
separate exploratory release containing only `pact` and `pact_log_linear`.
It is not a confirmatory RQ3 release. Commands are PowerShell commands run from
the repository root.

## 1. Prerequisites

Use the same clean source revision, tracked-tree SHA, image tag, image ID,
frozen dataset, source runtime-r2 release, bundle revision and pilot gate as the
core-r2 runbook. Complete its sections 1 and 2 first. Do not inspect
method-level ablation-r1 outcomes before materializing the selection.

```powershell
$DataRoot = (Resolve-Path 'artifact/data').Path
$BundleRevision = '8f87da3b377be83e66c8a01ad6defcf27eac26d8'
$SelectionName = 'confirmatory_v6_log_linear_selection_r1'
$SelectionRoot = Join-Path $DataRoot $SelectionName
if (Test-Path $SelectionRoot) { throw 'selection root already exists' }
```

## 2. Materialize and verify the selection

```powershell
docker run --rm --platform linux/amd64 --read-only `
  --tmpfs /tmp:rw,noexec,nosuid,size=512m `
  --volume "$($DataRoot):/workspace/artifact/data:rw" `
  $ImageTag artifact/scripts/materialize_log_linear_subset.py `
  --manifest-index artifact/data/confirmatory_v6_active_v5_runtime_r2/manifest_index.jsonl `
  --runlists-root artifact/data/confirmatory_v6_active_v5_runtime_r2/runlists `
  --output-root "artifact/data/$SelectionName" `
  --selector-revision $Source.execution_revision
if ($LASTEXITCODE -ne 0) { throw 'selection materialization failed' }

$SelectionReport = Get-Content (Join-Path $SelectionRoot 'selection_report.json') -Raw | ConvertFrom-Json
if ($SelectionReport.counts.selected_manifests -ne 972) { throw 'wrong selected total' }
foreach ($Count in $SelectionReport.counts.selected_by_shard.PSObject.Properties.Value) {
  if ($Count -ne 243) { throw 'wrong selected shard count' }
}
```

The package is immutable. Never rerun selection into the same path or replace
its runlists after outcomes exist.

## 3. Materialize log-linear-sensitivity r1

```powershell
$ReleaseName = 'confirmatory_v6_active_v5_log_linear_sensitivity_r1'
$ReleaseRoot = Join-Path $DataRoot $ReleaseName
if (Test-Path $ReleaseRoot) { throw 'sensitivity release root already exists' }

docker run --rm --platform linux/amd64 --read-only `
  --tmpfs /tmp:rw,noexec,nosuid,size=512m `
  --env "PACT_EXECUTION_IMAGE=$ImageId" `
  --volume "$($DataRoot):/workspace/artifact/data:rw" `
  $ImageTag artifact/scripts/materialize_confirmatory_active_v5_release.py `
  --scope log-linear-sensitivity `
  --source-root artifact/data/confirmatory_v6_active_v5_runtime_r2 `
  --dataset-root artifact/data/confirmatory_v6_frozen `
  --selection-root "artifact/data/$SelectionName" `
  --output-root "artifact/data/$ReleaseName" `
  --release-root-reference "artifact/data/$ReleaseName" `
  --runtime-output-root /outputs `
  --image-digest $ImageId `
  --bundle-generation-revision $BundleRevision `
  --analysis-revision $Source.execution_revision
if ($LASTEXITCODE -ne 0) { throw 'sensitivity materialization failed' }
```

Review `release_set.json`. It must contain four releases, 243 selected manifests
and 2,916 cells per shard, 972 manifests and 11,664 cells total. Every lock must
use family `log_linear_exploratory`, methods `{pact, pact_log_linear}`, seed
slots `{0,2,4}`, repetitions `{0,1}`, and the same selection identity.

## 4. Preflight all four sensitivity shards

```powershell
$Gate = (Resolve-Path 'artifact/data/exports/pilot-v9-gate-decision.json').Path
$PreflightRoot = New-Item -ItemType Directory -Force (Join-Path $ReleaseRoot 'preflight')

1..4 | ForEach-Object {
  $Shard = $_.ToString('00')
  $Report = docker run --rm --platform linux/amd64 --read-only `
    --tmpfs /tmp:rw,noexec,nosuid,size=512m `
    --env "PACT_EXECUTION_IMAGE=$ImageId" `
    --volume "$($DataRoot):/workspace/artifact/data:ro" `
    --volume "$($Gate):/inputs/pilot-v9-gate-decision.json:ro" `
    $ImageTag artifact/scripts/check_setup.py `
    --release "artifact/data/$ReleaseName/releases/shard-$Shard/release.json" `
    --manifest-list "artifact/data/$ReleaseName/runlists/shard-$Shard.txt" `
    --parameters artifact/configs/parameters.yaml `
    --pilot-gate-report /inputs/pilot-v9-gate-decision.json --require-solver
  if ($LASTEXITCODE -ne 0) { throw "sensitivity preflight process failed: shard-$Shard" }
  $Report | Set-Content -Encoding utf8 (Join-Path $PreflightRoot "shard-$Shard.json")
  $Parsed = $Report | ConvertFrom-Json
  if (@($Parsed.errors).Count -ne 0) { throw "sensitivity preflight errors: shard-$Shard" }
}
```

Do not dispatch until all eight core/sensitivity preflights pass and independent
review accepts the new image and both release packages.

## 5. Sequential execution by one operator after approval

Run shard 01 through 04 sequentially, never concurrently and never in an
existing output root:

```powershell
foreach ($Number in 1..4) {
  $Shard = $Number.ToString('00')
  $RunId = "confirmatory-v6-active-v5-log-linear-sensitivity-r1-shard-$Shard"
  $OutputRoot = "C:\pact-confirmatory\$RunId"
  if (Test-Path $OutputRoot) { throw "output already exists: $OutputRoot" }
  New-Item -ItemType Directory $OutputRoot | Out-Null
  compact /c /s:$OutputRoot /i /q

  docker run --rm --init --platform linux/amd64 --read-only `
    --tmpfs /tmp:rw,noexec,nosuid,size=512m `
    --env "PACT_EXECUTION_IMAGE=$ImageId" `
    --volume "$($DataRoot):/workspace/artifact/data:ro" `
    --volume "$($Gate):/inputs/pilot-v9-gate-decision.json:ro" `
    --volume "$($OutputRoot):/outputs:rw" `
    $ImageTag artifact/scripts/run_slice.py `
    --release "artifact/data/$ReleaseName/releases/shard-$Shard/release.json" `
    --manifest-list "artifact/data/$ReleaseName/runlists/shard-$Shard.txt" `
    --methods log-linear-sensitivity --parameters artifact/configs/parameters.yaml `
    --provenance-ledger artifact/configs/supersession_ledger_v5.json `
    --pilot-gate-report /inputs/pilot-v9-gate-decision.json --resume `
    --run-id $RunId --runs-root /outputs/raw `
    --output "/outputs/results/$RunId.csv" `
    --journal "/outputs/results/$RunId.csv.journal.jsonl"
  if ($LASTEXITCODE -ne 0) { throw "sensitivity shard failed: $Shard" }
}
```

The final analysis must use scope `LOG_LINEAR_EXPLORATORY`, family
`log_linear_exploratory`, and the copied selection package. It must not merge
raw rows from primary-r2, core-r2, or ablation-r1. Every release, lock, trace,
CSV row and analysis JSON must carry `inference_class=exploratory_sensitivity`
plus the selection identity and selection-lock checksum. The resulting summary
must have `reportable=false` even though its source evidence class is
`confirmatory`.
