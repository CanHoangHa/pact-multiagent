# Confirmatory v6 primary-ablation r1 runbook

This runbook creates and dispatches the separate confirmatory ablation family.
It never resumes or replaces primary-r2.

## Isolation rules

- Completed primary shards are not rerun.
- Interrupted primary shards resume only with primary-r2 image
  sha256:f37aa8edab4925aed771264713b26a7f49bb35aeca19b907837c83ac7b55395e.
- Never use the ablation image, release, run IDs or output paths for primary.
- Do not rebuild, retag, stop or exec into a primary container.
- Retain image/TAR 867293fd..., but mark it SUPERSEDED_NONCANONICAL.

Commands below use PowerShell 7 from the repository root.

## 1. Verify and freeze source identity

~~~powershell
if (git status --short --untracked-files=no) { throw "tracked worktree is dirty" }

uv run --all-extras --locked pytest -q artifact/tests/coordination/test_materialize_confirmatory_active_v5_release.py artifact/tests/coordination/test_materialize_cell_plan_lock.py artifact/tests/test_run_slice_protocol.py artifact/tests/test_analysis_protocol.py artifact/tests/test_render_results.py
if ($LASTEXITCODE -ne 0) { throw "focused tests failed" }

git diff --check
if ($LASTEXITCODE -ne 0) { throw "git diff --check failed" }

$Source = uv run --locked python artifact/scripts/print_source_identity.py | ConvertFrom-Json
$env:PACT_BUILD_REVISION = $Source.execution_revision
$env:PACT_BUILD_TREE_SHA256 = $Source.repo_tree_sha256
$ShortRevision = $Source.execution_revision.Substring(0, 8)
~~~

Do not continue with a host Python identity failure. The canonical image uses
Python 3.12 from docker/Dockerfile.benchmark.

## 2. Build a uniquely tagged image

~~~powershell
$ImageTag = "pact-multiagent:benchmark-highs-v2-ablation-r1-$ShortRevision"
$TestImageTag = "$ImageTag-test"
$BuildArgs = @(
  "build", "--platform", "linux/amd64", "--target", "test",
  "--file", "docker/Dockerfile.benchmark", "--tag", $TestImageTag,
  "--build-arg", "PACT_BUILD_REVISION=$($Source.execution_revision)",
  "--build-arg", "PACT_BUILD_TREE_SHA256=$($Source.repo_tree_sha256)", "."
)
docker @BuildArgs
if ($LASTEXITCODE -ne 0) { throw "ablation test image build failed" }

docker run --rm --platform linux/amd64 $TestImageTag -m pytest -q
if ($LASTEXITCODE -ne 0) { throw "official Python 3.12 full suite failed" }

$RuntimeBuildArgs = @(
  "build", "--platform", "linux/amd64", "--target", "runtime",
  "--file", "docker/Dockerfile.benchmark", "--tag", $ImageTag,
  "--build-arg", "PACT_BUILD_REVISION=$($Source.execution_revision)",
  "--build-arg", "PACT_BUILD_TREE_SHA256=$($Source.repo_tree_sha256)", "."
)
docker @RuntimeBuildArgs
if ($LASTEXITCODE -ne 0) { throw "ablation runtime image build failed" }

$ImageIndexDigest = docker image inspect $ImageTag --format '{{.Id}}'
$IdentityTar = Join-Path $env:TEMP "pact-ablation-r1-image-identity.tar"
docker image save --output $IdentityTar $ImageTag
if ($LASTEXITCODE -ne 0) { throw "image identity export failed" }
$ArchiveManifest = tar -xOf $IdentityTar manifest.json | ConvertFrom-Json
$ImageId = "sha256:$([IO.Path]::GetFileName($ArchiveManifest[0].Config))"
Remove-Item $IdentityTar
if ($ImageId -notmatch '^sha256:[0-9a-f]{64}$') { throw "invalid config image ID" }
if ($ImageIndexDigest -notmatch '^sha256:[0-9a-f]{64}$') { throw "invalid index digest" }
~~~

Do not assign this image to the primary tag
pact-multiagent:benchmark-highs-v2.

## 3. Smoke-test both ablation CLI boundaries

~~~powershell
docker run --rm --platform linux/amd64 $ImageTag artifact/scripts/materialize_confirmatory_active_v5_release.py --help | Select-String -Pattern '--scope'
if ($LASTEXITCODE -ne 0) { throw "materializer smoke failed" }

docker run --rm --platform linux/amd64 $ImageTag artifact/scripts/run_slice.py --help | Select-String -Pattern 'ablation-study'
if ($LASTEXITCODE -ne 0) { throw "runner alias smoke failed" }
~~~

The materialization command must contain --scope ablation. Omitting --scope
must exit with argparse status 2.

## 4. Materialize the four releases

~~~powershell
$DataRoot = (Resolve-Path artifact/data).Path
$ReleaseName = "confirmatory_v6_active_v5_ablation_r1"
$ReleaseRoot = Join-Path $DataRoot $ReleaseName
if (Test-Path $ReleaseRoot) { throw "ablation release root already exists" }

$MaterializeArgs = @(
  "run", "--rm", "--platform", "linux/amd64", "--read-only",
  "--tmpfs", "/tmp:rw,noexec,nosuid,size=512m",
  "--env", "PACT_EXECUTION_IMAGE=$ImageId",
  "--volume", "$($DataRoot):/workspace/artifact/data:ro",
  "--volume", "$($DataRoot):/outputs:rw",
  $ImageTag,
  "artifact/scripts/materialize_confirmatory_active_v5_release.py",
  "--scope", "ablation",
  "--source-root", "artifact/data/confirmatory_v6_active_v5_runtime_r2",
  "--dataset-root", "artifact/data/confirmatory_v6_frozen",
  "--output-root", "/outputs/$ReleaseName",
  "--release-root-reference", "artifact/data/$ReleaseName",
  "--runtime-output-root", "/outputs",
  "--image-digest", $ImageId,
  "--bundle-generation-revision", "8f87da3b377be83e66c8a01ad6defcf27eac26d8",
  "--analysis-revision", $Source.execution_revision
)
docker @MaterializeArgs
if ($LASTEXITCODE -ne 0) { throw "ablation materialization failed" }
~~~

Acceptance from release_set.json:

- release_count is 4;
- manifest_count is 3,888;
- every release has 972 manifests and 174,960 cells;
- total cells are 699,840;
- every lock family is primary_ablation;
- the exact methods are pact plus the four registered variants;
- no lock contains ilp;
- revision, tracked-tree SHA-256 and image ID match this build.

## 5. Preflight all four shards

~~~powershell
$Gate = "artifact/data/exports/pilot-v9-gate-decision.json"
$PreflightRoot = New-Item -ItemType Directory (Join-Path $ReleaseRoot "preflight")

1..4 | ForEach-Object {
  $Shard = $_.ToString('00')
  $ReportPath = Join-Path $PreflightRoot "shard-$Shard.json"
  $PreflightArgs = @(
    "run", "--rm", "--platform", "linux/amd64", "--read-only",
    "--tmpfs", "/tmp:rw,noexec,nosuid,size=512m",
    "--env", "PACT_EXECUTION_IMAGE=$ImageId",
    "--volume", "$($DataRoot):/workspace/artifact/data:ro",
    $ImageTag, "artifact/scripts/check_setup.py",
    "--release", "artifact/data/$ReleaseName/releases/shard-$Shard/release.json",
    "--manifest-list", "artifact/data/$ReleaseName/runlists/shard-$Shard.txt",
    "--parameters", "artifact/configs/parameters.yaml",
    "--pilot-gate-report", $Gate, "--require-solver"
  )
  $Report = docker @PreflightArgs
  if ($LASTEXITCODE -ne 0) { throw "preflight process failed for shard-$Shard" }
  $Report | Set-Content -Encoding utf8 $ReportPath
  $Parsed = $Report | ConvertFrom-Json
  if (@($Parsed.errors).Count -ne 0) { throw "preflight errors for shard-$Shard" }
}
~~~

Do not dispatch any shard unless all four reports contain errors: [].

## 6. Freeze and export handoff artifacts

~~~powershell
$Exports = New-Item -ItemType Directory -Force artifact/data/exports
$GateRoot = New-Item -ItemType Directory -Force (Join-Path $ReleaseRoot "gates")
Copy-Item artifact/data/exports/pilot-v9-gate-decision.json (Join-Path $GateRoot "pilot-v9-gate-decision.json")
Copy-Item docs/CONFIRMATORY_V6_ABLATION_R1_RUNBOOK.md (Join-Path $ReleaseRoot "RUNBOOK.md")

$ChecksumPath = Join-Path $ReleaseRoot "checksums.sha256"
Get-ChildItem $ReleaseRoot -Recurse -File |
  Where-Object FullName -ne $ChecksumPath |
  Sort-Object FullName |
  ForEach-Object {
    $Relative = [IO.Path]::GetRelativePath($ReleaseRoot, $_.FullName).Replace('\', '/')
    "$((Get-FileHash $_.FullName -Algorithm SHA256).Hash.ToLower())  $Relative"
  } | Set-Content -Encoding ascii $ChecksumPath

$ReleaseZip = Join-Path $Exports "confirmatory-v6-active-v5-ablation-r1-$ShortRevision.zip"
Compress-Archive -Path (Join-Path $ReleaseRoot '*') -DestinationPath $ReleaseZip

$ImageTar = Join-Path $Exports "pact-multiagent-benchmark-highs-v2-ablation-r1-$ShortRevision.tar"
docker image save --output $ImageTar $ImageTag
if ($LASTEXITCODE -ne 0) { throw "image export failed" }

$Handoff = [ordered]@{
  schema = "pact.confirmatory-ablation-handoff/v1"
  status = "CANONICAL_AFTER_INDEPENDENT_REVIEW"
  execution_revision = $Source.execution_revision
  repo_tree_sha256 = $Source.repo_tree_sha256
  image_id = $ImageId
  image_index_digest = $ImageIndexDigest
  image_tag = $ImageTag
  image_tar = (Split-Path $ImageTar -Leaf)
  image_tar_sha256 = (Get-FileHash $ImageTar -Algorithm SHA256).Hash.ToLower()
  release_zip = (Split-Path $ReleaseZip -Leaf)
  release_zip_sha256 = (Get-FileHash $ReleaseZip -Algorithm SHA256).Hash.ToLower()
  release_count = 4
  manifests_per_shard = 972
  cells_per_shard = 174960
  total_manifests = 3888
  total_cells = 699840
}
$HandoffPath = Join-Path $Exports "confirmatory-v6-ablation-r1-handoff.json"
$Handoff | ConvertTo-Json -Depth 4 | Set-Content -Encoding utf8 $HandoffPath

[ordered]@{
  schema = "pact.superseded-artifact/v1"
  status = "SUPERSEDED_NONCANONICAL"
  image_prefix = "sha256:867293fd"
  reason = "ablation release contract gates were incomplete"
  replacement_image = $ImageId
  replacement_revision = $Source.execution_revision
} | ConvertTo-Json | Set-Content -Encoding utf8 (Join-Path $Exports "pact-image-867293fd-superseded.json")
~~~

Send exactly the new image TAR, release ZIP, handoff JSON and RUNBOOK.md.
Do not delete the superseded 867293fd... TAR.

## 7. Operator verification and shard execution

Each operator must already have the unchanged
artifact/data/confirmatory_v6_frozen dataset used for primary-r2.

~~~powershell
$Handoff = Get-Content confirmatory-v6-ablation-r1-handoff.json -Raw | ConvertFrom-Json
if ((Get-FileHash $Handoff.image_tar -Algorithm SHA256).Hash.ToLower() -ne $Handoff.image_tar_sha256) { throw "image TAR checksum mismatch" }
if ((Get-FileHash $Handoff.release_zip -Algorithm SHA256).Hash.ToLower() -ne $Handoff.release_zip_sha256) { throw "release ZIP checksum mismatch" }
$ArchiveManifest = tar -xOf $Handoff.image_tar manifest.json | ConvertFrom-Json
$ArchiveImageId = "sha256:$([IO.Path]::GetFileName($ArchiveManifest[0].Config))"
if ($ArchiveImageId -ne $Handoff.image_id) { throw "TAR config image ID mismatch" }

docker image load --input $Handoff.image_tar
$LoadedImage = $Handoff.image_tag
$ObservedImageId = docker image inspect $LoadedImage --format '{{.Id}}'
if ($ObservedImageId -notin @($Handoff.image_id, $Handoff.image_index_digest)) { throw "loaded image ID mismatch" }

$ReleaseName = "confirmatory_v6_active_v5_ablation_r1"
$ReleaseRoot = Join-Path artifact/data $ReleaseName
if (Test-Path $ReleaseRoot) { throw "release root already exists" }
New-Item -ItemType Directory $ReleaseRoot | Out-Null
Expand-Archive $Handoff.release_zip -DestinationPath $ReleaseRoot
~~~

Assign exactly one shard, 01 through 04. Use a new empty output directory. Reuse
that directory only to resume the same ablation shard.

~~~powershell
$Shard = "01"
$DataRoot = (Resolve-Path artifact/data).Path
$RunRoot = New-Item -ItemType Directory "artifact/results/confirmatory-v6-ablation-r1-shard-$Shard"
$RunId = "confirmatory-v6-active-v5-ablation-r1-shard-$Shard"
$Log = Join-Path $RunRoot "stderr-and-progress.log"

$RunArgs = @(
  "run", "--rm", "--platform", "linux/amd64", "--read-only",
  "--tmpfs", "/tmp:rw,noexec,nosuid,size=512m",
  "--env", "PACT_EXECUTION_IMAGE=$($Handoff.image_id)",
  "--volume", "$($DataRoot):/workspace/artifact/data:ro",
  "--volume", "$($RunRoot.FullName):/outputs:rw",
  $LoadedImage, "artifact/scripts/run_slice.py",
  "--release", "artifact/data/$ReleaseName/releases/shard-$Shard/release.json",
  "--manifest-list", "artifact/data/$ReleaseName/runlists/shard-$Shard.txt",
  "--methods", "ablation-study",
  "--parameters", "artifact/configs/parameters.yaml",
  "--pilot-gate-report", "artifact/data/$ReleaseName/gates/pilot-v9-gate-decision.json",
  "--resume", "--run-id", $RunId,
  "--runs-root", "/outputs/raw",
  "--output", "/outputs/results/$RunId.csv",
  "--journal", "/outputs/results/$RunId.csv.journal.jsonl"
)
docker @RunArgs 2>&1 | Tee-Object -FilePath $Log
if ($LASTEXITCODE -ne 0) { throw "ablation shard failed; preserve $Log" }
~~~

Shard closure requires exactly 174,960 CSV rows and journal records, valid
canonical traces, and zero malformed, duplicate, missing or out-of-lock cells.
Timeout and budget outcomes remain in the denominator.
