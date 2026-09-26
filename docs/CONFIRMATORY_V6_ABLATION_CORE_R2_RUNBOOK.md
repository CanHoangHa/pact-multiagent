# Confirmatory v6 ablation-core r2 runbook

This runbook creates the full-grid deterministic price-ablation release. It
does not rerun primary-r2 and does not include `pact_log_linear` or `ilp`.
Commands are PowerShell commands run from the repository root.

## 1. Preconditions and source identity

Do not delete the old ablation-r1 release or partial output. Before archiving
any partial r1 output, create its byte-level inventory in that output root:

```powershell
$OldOutput = 'C:\pact-confirmatory\confirmatory_v6_active_v5_ablation_r1'
if (Test-Path $OldOutput) {
  Get-ChildItem $OldOutput -Recurse -File | Sort-Object FullName | ForEach-Object {
    $Relative = [IO.Path]::GetRelativePath($OldOutput, $_.FullName).Replace('\', '/')
    "$((Get-FileHash $_.FullName -Algorithm SHA256).Hash.ToLower())  $Relative"
  } | Set-Content -Encoding ascii (Join-Path $OldOutput 'ablation-r1-partial-output-checksums.sha256')
}
```

Verify the implementation checkout:

```powershell
if (git status --short --untracked-files=no) { throw 'tracked worktree is dirty' }
git diff --check
if ($LASTEXITCODE -ne 0) { throw 'git diff --check failed' }

$Source = python artifact/scripts/print_source_identity.py | ConvertFrom-Json
$env:PACT_BUILD_REVISION = $Source.execution_revision
$env:PACT_BUILD_TREE_SHA256 = $Source.repo_tree_sha256
$ShortRevision = $Source.execution_revision.Substring(0, 8)
$BundleRevision = '8f87da3b377be83e66c8a01ad6defcf27eac26d8'
```

## 2. Build and test the immutable image

The full Docker suite is deliberately operator-run:

```powershell
$ImageTag = "pact-multiagent:benchmark-highs-v2-rescoped-ablation-$ShortRevision"
$TestImageTag = "$ImageTag-test"

docker build --platform linux/amd64 --target test --file docker/Dockerfile.benchmark `
  --tag $TestImageTag `
  --build-arg "PACT_BUILD_REVISION=$($Source.execution_revision)" `
  --build-arg "PACT_BUILD_TREE_SHA256=$($Source.repo_tree_sha256)" .
if ($LASTEXITCODE -ne 0) { throw 'test image build failed' }

docker run --rm --platform linux/amd64 $TestImageTag -m pytest -q
if ($LASTEXITCODE -ne 0) { throw 'Python 3.12 Docker suite failed' }

docker build --platform linux/amd64 --target runtime --file docker/Dockerfile.benchmark `
  --tag $ImageTag `
  --build-arg "PACT_BUILD_REVISION=$($Source.execution_revision)" `
  --build-arg "PACT_BUILD_TREE_SHA256=$($Source.repo_tree_sha256)" .
if ($LASTEXITCODE -ne 0) { throw 'runtime image build failed' }

$ImageId = docker image inspect $ImageTag --format '{{.Id}}'
if ($ImageId -notmatch '^sha256:[0-9a-f]{64}$') { throw 'invalid image ID' }
```

## 3. Materialize ablation-core r2

The frozen dataset and canonical runtime-r2 source release must already exist.
The destination must not exist.

```powershell
$DataRoot = (Resolve-Path 'artifact/data').Path
$ReleaseName = 'confirmatory_v6_active_v5_ablation_core_r2'
$ReleaseRoot = Join-Path $DataRoot $ReleaseName
if (Test-Path $ReleaseRoot) { throw 'core-r2 release root already exists' }

docker run --rm --platform linux/amd64 --read-only `
  --tmpfs /tmp:rw,noexec,nosuid,size=512m `
  --env "PACT_EXECUTION_IMAGE=$ImageId" `
  --volume "$($DataRoot):/workspace/artifact/data:rw" `
  $ImageTag artifact/scripts/materialize_confirmatory_active_v5_release.py `
  --scope ablation-core `
  --source-root artifact/data/confirmatory_v6_active_v5_runtime_r2 `
  --dataset-root artifact/data/confirmatory_v6_frozen `
  --output-root "artifact/data/$ReleaseName" `
  --release-root-reference "artifact/data/$ReleaseName" `
  --runtime-output-root /outputs `
  --image-digest $ImageId `
  --bundle-generation-revision $BundleRevision `
  --analysis-revision $Source.execution_revision
if ($LASTEXITCODE -ne 0) { throw 'core-r2 materialization failed' }
```

Review `release_set.json`. It must contain four releases, 3,888 disjoint
manifests, 139,968 cells per shard and 559,872 cells total. Every lock must use
family `primary_ablation_core` and exactly `pact`, `pact_no_prices`,
`pact_congestion_only`, and `pact_conflict_only`.

## 4. Preflight all four shards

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
  if ($LASTEXITCODE -ne 0) { throw "core preflight process failed: shard-$Shard" }
  $Report | Set-Content -Encoding utf8 (Join-Path $PreflightRoot "shard-$Shard.json")
  $Parsed = $Report | ConvertFrom-Json
  if (@($Parsed.errors).Count -ne 0) { throw "core preflight errors: shard-$Shard" }
}
```

Do not dispatch until all four reports have `errors: []` and independent review
accepts the image, release locks and handoff checksums.

## 5. ETA and disk readiness gate

Before dispatch, each assigned machine must provide a measured sample from the
same image and storage path. Use at least 1,000 cells. The gate projects one
139,968-cell shard with a 25% disk safety factor, retains 40 GiB free, and
rejects a projected runtime above 36 hours. The complete release bound by the
report is 559,872 cells.

```powershell
$Shard = '01'
$RunId = "confirmatory-v6-active-v5-ablation-core-r2-shard-$Shard"
$SampleCells = 1000       # replace with measured value
$SampleSeconds = 1        # replace with measured elapsed seconds
$SampleBytes = 1          # replace with measured output-byte growth
$FreeBytes = (Get-PSDrive -Name C).Free  # use the actual output volume
$ReserveBytes = 40GB
$Readiness = Join-Path $PreflightRoot "readiness-shard-$Shard.json"

python artifact/scripts/check_dispatch_readiness.py `
  --release-set (Join-Path $ReleaseRoot 'release_set.json') `
  --run-id $RunId `
  --sample-cells $SampleCells --sample-seconds $SampleSeconds `
  --sample-bytes $SampleBytes --free-bytes $FreeBytes `
  --reserve-bytes $ReserveBytes --max-hours 36 `
  --disk-safety-factor 1.25 --output $Readiness
if ($LASTEXITCODE -ne 0) { throw "dispatch readiness failed: shard-$Shard" }
```

Do not use the placeholder sample values above. All four operator reports must
say `status: PASS`; retain them with the preflight reports.

## 6. Operator execution after approval

Assign one shard per operator. Use an empty output root and the exact lock-bound
run ID. Example for shard 01:

```powershell
$Shard = '01'
$RunId = "confirmatory-v6-active-v5-ablation-core-r2-shard-$Shard"
$OutputRoot = "C:\pact-confirmatory\$RunId"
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
  --methods ablation-core --parameters artifact/configs/parameters.yaml `
  --provenance-ledger artifact/configs/supersession_ledger_v5.json `
  --pilot-gate-report /inputs/pilot-v9-gate-decision.json --resume `
  --run-id $RunId --runs-root /outputs/raw `
  --output "/outputs/results/$RunId.csv" `
  --journal "/outputs/results/$RunId.csv.journal.jsonl"
```

Never combine this output with ablation-r1 or log-linear-sensitivity rows.
