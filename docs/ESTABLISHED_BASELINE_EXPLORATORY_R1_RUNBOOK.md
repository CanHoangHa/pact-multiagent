# Established-baseline exploratory R1 runbook

## Frozen scientific scope

This release is a **stratified exploratory established-baseline extension**. It
is not a full-grid confirmatory extension and must not be described as one.

- Source selector: `confirmatory_v6_log_linear_selection_r1`
- Selector identity: `d26aa7bf25115382b845c0f007ff32388ea3a3a491773f60c62b8d5cbe83119b`
- Selector lock SHA-256: `b75d75a85f6186b05ad801b7c60d659c913070a37f48e37ab8fc9b7ab785cb26`
- Manifest count: 972 total; 243 in each of four disjoint shards
- Strata: source shard × repository × N × interaction-control class
- Controls: seed slots `{0,2,4}` × repetitions `{0,1}` at primary gamma
- Methods, in order: `pact,alns,dgls`
- Cells: 4,374 per shard; 17,496 total
- Missingness: any missing/incomplete paired cell makes closure fail; no
  imputation and no silent complete-case deletion
- Analysis: paired within manifest/control, mean controls within manifest,
  mean manifests within repository, equal-weight repository bootstrap, Holm
  correction across PACT–ALNS and PACT–DGLS

The full-grid extension plan and every pre-rescope smoke cell are audit-only.
They are recorded in
`artifact/configs/established_baseline_extension_supersession_r1.json` and must
not be imported into this release.

## Image decision

Do not dispatch with `extension-baselines-7990e196`. The solver/configuration is
unchanged, but the new release family, fail-closed extension contract,
stratified readiness mode, and analysis integrity gate are runtime code. Build
and export a new `extension` image after the implementation commit is clean.

```powershell
if (git status --short --untracked-files=no) { throw 'tracked worktree is dirty' }
git diff --check
if ($LASTEXITCODE -ne 0) { throw 'git diff --check failed' }

$Source = python artifact/scripts/print_source_identity.py | ConvertFrom-Json
$ShortRevision = $Source.execution_revision.Substring(0, 8)
$ImageTag = "pact-multiagent:extension-baselines-$ShortRevision"
$ImageTar = "artifact/docker/pact-multiagent-extension-baselines-$ShortRevision.tar"

docker build --platform linux/amd64 --target extension `
  --file docker/Dockerfile.benchmark --tag $ImageTag `
  --build-arg "PACT_BUILD_REVISION=$($Source.execution_revision)" `
  --build-arg "PACT_BUILD_TREE_SHA256=$($Source.repo_tree_sha256)" .
if ($LASTEXITCODE -ne 0) { throw 'image build failed' }

$ImageId = docker image inspect $ImageTag --format '{{.Id}}'
docker save --output $ImageTar $ImageTag
$ImageTarSha256 = (Get-FileHash $ImageTar -Algorithm SHA256).Hash.ToLowerInvariant()
```

Record at least image tag, image ID, TAR path/SHA-256/size, source revision,
tree SHA-256, package-lock SHA-256, package-set SHA-256, ALNS/DGLS config hashes,
and the frozen dataset/selector identities in the sidecar. The TAR and sidecar
must travel together.

## Materialize the official release

Run this once inside the new image. The two frozen dataset directories and the
pre-outcome selector must already exist under `artifact/data`.

```powershell
$Data = (Resolve-Path 'artifact/data').Path
$ReleaseName = 'confirmatory_v6_established_baseline_exploratory_r1'
$ReleaseHost = Join-Path $Data $ReleaseName
if (Test-Path $ReleaseHost) { throw 'release output already exists' }

docker run --rm --init --platform linux/amd64 `
  --env "PACT_EXECUTION_IMAGE=$ImageId" `
  --volume "$($Data):/workspace/artifact/data:rw" `
  $ImageTag /workspace/artifact/scripts/materialize_confirmatory_active_v5_release.py `
  --scope established-baseline-exploratory `
  --source-root artifact/data/confirmatory_v6_active_v5_runtime_r2 `
  --dataset-root artifact/data/confirmatory_v6_frozen `
  --selection-root artifact/data/confirmatory_v6_log_linear_selection_r1 `
  --output-root "artifact/data/$ReleaseName" `
  --release-root-reference "artifact/data/$ReleaseName" `
  --bundle-generation-revision $($Source.execution_revision) `
  --analysis-revision $($Source.execution_revision)
if ($LASTEXITCODE -ne 0) { throw 'release materialization failed' }

$Set = Get-Content "$ReleaseHost/release_set.json" | ConvertFrom-Json
if ($Set.manifest_count -ne 972 -or $Set.release_count -ne 4 -or
    $Set.extension_cell_count -ne 17496) {
  throw 'release-set production counts are wrong'
}
foreach ($Release in $Set.releases) {
  if ($Release.manifest_count -ne 243 -or $Release.extension_cell_count -ne 4374) {
    throw "bad shard count: $($Release.shard)"
  }
}
```

Run the standard preflight for all four release descriptors. Dispatch is
allowed only if every preflight report has `errors: []`.

## Stratified readiness smoke

Do not use the first N cells as a readiness sample. Create the separate
one-per-stratum subset. With the current frozen selector this is 102 manifests
and 1,836 cells per shard. It is readiness-only evidence and uses its own empty
output root.

```powershell
$Readiness = Join-Path $Data 'established_baseline_readiness_r1'
python artifact/scripts/materialize_established_baseline_readiness.py `
  --selection-root "$Data/confirmatory_v6_log_linear_selection_r1" `
  --output-root $Readiness
```

For the assigned shard, run the same command as the official batch but add
`--readiness-manifest-list` and point to a separate output root. The normal
`--manifest-list` remains the complete 243-manifest authority list.

```powershell
$Shard = '03' # assigned shard only
$Release = "confirmatory_v6_established_baseline_exploratory_r1"
$Output = "D:\pact-extension-readiness\shard-$Shard"
New-Item -ItemType Directory -Force $Output | Out-Null
if (@(Get-ChildItem -Force $Output).Count -ne 0) { throw 'readiness output is not empty' }

docker run --rm --init --platform linux/amd64 --read-only `
  --tmpfs /tmp:rw,noexec,nosuid,size=512m `
  --env "PACT_EXECUTION_IMAGE=$ImageId" `
  --volume "$($Data):/workspace/artifact/data:ro" `
  --volume "$($Output):/outputs:rw" `
  --workdir "/workspace/artifact/data/$Release/runlists" `
  $ImageTag /workspace/artifact/scripts/run_extension_baselines.py `
  --release "/workspace/artifact/data/$Release/releases/shard-$Shard/release.json" `
  --manifest-list "shard-$Shard.txt" `
  --readiness-manifest-list "/workspace/artifact/data/established_baseline_readiness_r1/runlists/shard-$Shard.txt" `
  --methods pact,alns,dgls `
  --output-root /outputs
if ($LASTEXITCODE -ne 0) { throw 'readiness smoke failed' }
```

Require `status=readiness_smoke_completed`, exact expected/completed counts,
ALNS `completed_iterations=64`, DGLS `completed_rounds=64`, valid trace hashes,
and acceptable measured time/disk before dispatch. Do not copy readiness traces
into the official output.

## Official shard execution

Use a new empty output root. Remove only `--readiness-manifest-list` from the
command above and change the output root to the official shard root. A restart
uses the identical release, image, methods, config, manifest list and output
root plus `--resume`. Never delete durable journal/traces merely to restart.

The official terminal metadata must say `status=completed` and
`completed_cells=expected_cells=4374`.

## Four-shard closure and analysis

Do not inspect method outcomes shard by shard. After all four official roots
close, run the integrity-gated analyzer once:

```powershell
python artifact/scripts/analyze_established_baseline_extension.py `
  --batch-root D:\pact-extension\shard-01 `
  --batch-root D:\pact-extension\shard-02 `
  --batch-root D:\pact-extension\shard-03 `
  --batch-root D:\pact-extension\shard-04 `
  --selection-root artifact/data/confirmatory_v6_log_linear_selection_r1 `
  --protocol artifact/configs/runtime_protocol_v5.yaml `
  --output D:\pact-extension\analysis\established-baseline-exploratory-r1.json
```

The analyzer refuses partial, overlapping, non-exhaustive, checksum-mismatched,
non-exploratory, or non-paired inputs. Its output always records
`reportable_as_confirmatory=false`.
