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

## 4A. Optional ALNS + DGLS confirmatory extension kit

ALNS (the requested “ANLS” baseline) and DGLS are additive extensions and are
**not** part of the primary or ablation-core registry. MGM-2 remains deferred.
The extension image is a local transfer artifact; it does not contain the
confirmatory dataset. Keep extension outputs in a separate root and never merge
them into the ablation release.

The replacement ALNS implementation completes 64 iterations in a production
cell. Repair scores each insertion with exact incremental marginal cost on the
currently assigned partial allocation; it does not place unresolved tasks into
their first candidate. Acceptance and final-incumbent checks use the canonical
evaluator on complete allocations. Traces report completed iterations,
candidate evaluations and full-objective evaluations as separate counters.
These counters are diagnostics with different units and must not be treated as
equivalent effort to DGLS rounds or candidate evaluations.

An active confirmatory invocation must pass exactly `--methods pact,alns,dgls`
in that order. Subsets, additions and reordered tuples are development-only
uses and are rejected when `--release` is supplied.

The existing ALNS-only handoff is **not** a valid combined kit: it was built
from `d976a1e5fe5847c2393d1988331b09aac99ef070`, whereas DGLS was added later
(`d6a2ebe1d1a95ef58c3a69373d310dcded6b9cd6`). It may be used only for an ALNS-
only run:

```text
Image tag:       pact-multiagent:extension-alns
Image ID:        sha256:bc1a3330d2a408382d5c6fcf48f1dd6b9929a858d6766e9777f33c028196eea4
Image archive:   artifact/docker/pact-multiagent-extension-alns-d976a1e.tar
Archive SHA-256: 67e407958c507b14d15c33f5b17b8f9f4cd78f5b0bdaf31ce14b0a1a270869ac
Target:          linux/amd64
ALNS package:    alns==7.0.0
Contains DGLS:   no
```

Build the combined image once from a clean source checkout after the DGLS
changes are committed. The tag, image ID and archive checksum below are
release identities and must be copied into the dispatch record; do not replace
an image under an existing tag during a run.

```powershell
if (git status --short --untracked-files=no) { throw 'tracked worktree is dirty' }
git diff --check
if ($LASTEXITCODE -ne 0) { throw 'git diff --check failed' }

$Source = python artifact/scripts/print_source_identity.py | ConvertFrom-Json
$ShortRevision = $Source.execution_revision.Substring(0, 8)
$BaselineImageTag = "pact-multiagent:extension-baselines-$ShortRevision"
$BaselineImageTar = "artifact/docker/pact-multiagent-extension-baselines-$ShortRevision.tar"
if (Test-Path $BaselineImageTar) { throw 'baseline image archive already exists' }

docker build --platform linux/amd64 --target extension `
  --file docker/Dockerfile.benchmark --tag $BaselineImageTag `
  --build-arg "PACT_BUILD_REVISION=$($Source.execution_revision)" `
  --build-arg "PACT_BUILD_TREE_SHA256=$($Source.repo_tree_sha256)" .
if ($LASTEXITCODE -ne 0) { throw 'baseline extension image build failed' }

$BaselineImageId = docker image inspect $BaselineImageTag --format '{{.Id}}'
if ($BaselineImageId -notmatch '^sha256:[0-9a-f]{64}$') { throw 'invalid baseline image ID' }
docker save --output $BaselineImageTar $BaselineImageTag
if ($LASTEXITCODE -ne 0) { throw 'baseline image export failed' }
$BaselineArchiveSha256 = (Get-FileHash $BaselineImageTar -Algorithm SHA256).Hash.ToLowerInvariant()

@{
  image_tag = $BaselineImageTag
  image_id = $BaselineImageId
  image_archive = $BaselineImageTar
  archive_sha256 = $BaselineArchiveSha256
  source_revision = $Source.execution_revision
  repo_tree_sha256 = $Source.repo_tree_sha256
  target = 'linux/amd64'
  python = '3.12-slim-bookworm'
  uv = '0.8.14'
  alns = '7.0.0'
  numpy = '2.5.3'
  highspy = '1.15.1'
  pulp = '3.2.1'
  pyyaml = '6.0.3'
  inputs = @{
    pyproject_sha256 = (Get-FileHash pyproject.toml -Algorithm SHA256).Hash.ToLowerInvariant()
    uv_lock_sha256 = (Get-FileHash uv.lock -Algorithm SHA256).Hash.ToLowerInvariant()
    dockerfile_sha256 = (Get-FileHash docker/Dockerfile.benchmark -Algorithm SHA256).Hash.ToLowerInvariant()
    alns_config_file_sha256 = (Get-FileHash artifact/configs/methods/alns.yaml -Algorithm SHA256).Hash.ToLowerInvariant()
    dgls_config_file_sha256 = (Get-FileHash artifact/configs/methods/dgls.yaml -Algorithm SHA256).Hash.ToLowerInvariant()
    alns_config_hash = 'b069733e8013f1ae444d8a987de43b7280b6bda82362f6463075f743859e37dd'
    dgls_config_hash = 'be9c81d44ca0dc8a6daee2a9cdae1e2c7e2ebd04aa281fa332568ab8b15fde64'
    freeze_lock_sha256 = '23c3ea3474e9c0c9533ed82a9308f89a67795ca8acdd7d7d8954e0e01f412c8'
    manifest_index_sha256 = 'c8651741df532c1aeba33366280bc9a01e91471a6dc75e9e727897f59d26e2ec'
  }
  base_images = @{
    python = 'docker.io/library/python:3.12-slim-bookworm@sha256:392307d22300de8b5986851a12d9176dfc0fc073e65bf6523ebd7dcbeb23564e'
    uv = 'ghcr.io/astral-sh/uv:0.8.14@sha256:f3660c56d5b08d6c516360981bedc439f499b9bf37f46a216018da3777a74011'
  }
  methods = @('pact', 'alns', 'dgls')
  extension_metadata_schema = 'pact.established-baseline-extension/v4'
  dgls_reference_commit = '0c4bc46f715d735e1b52f48538ae45220e515938'
} | ConvertTo-Json | Set-Content -Encoding utf8 "artifact/docker/extension-baselines-$ShortRevision.image.json"
```

The superseded predecessor built on 2026-09-28 is recorded in
`artifact/docker/extension-baselines-4324534.image.json`:

```text
Image tag:       pact-multiagent:extension-baselines-4324534
Image ID:        sha256:6ca3d0503a4de1a51cf2caa7dda53b205e94a103007686965bfcdea568201ff9
Archive manifest SHA-256: sha256:46e0aa82ab807e2085f0df9319d1a5a2b160186470c0be1c392b27254732e4c7
Image archive:   artifact/docker/pact-multiagent-extension-baselines-4324534.tar
Archive SHA-256: e85e9a224ce68daf65729de472d5749ebf634d60a02ebb599edf642d2faed489
Archive size:    1,242,712,576 bytes
Source revision: 4324534265b03fb2668717dfbf2d00d7fc986743
Tree SHA-256:    1a4f0b11b2a91dd0d3c8bb95a774d8ea9cce3ceb495e385235a68a538da63dcf
Target:          linux/amd64
Packages:        alns==7.0.0, numpy==2.5.3, highspy==1.15.1, pulp==3.2.1
Package-set SHA-256: faa039ff594ffd962ead7cb94d79ced53f17e4fea893b3aa8b351e41e9a01875
```

The previous `9f1e99c7` kit remains historical and is **not dispatchable**.
The predecessor kit built from `1ad6c899` is recorded in
`artifact/docker/extension-baselines-1ad6c899.image.json`:

```text
Image tag:       pact-multiagent:extension-baselines-1ad6c899
Image ID:        sha256:584f1d6e29c1f33aec774c5abdbf363ee46bfd69d1e679b1c584b9d45e049249
Archive manifest SHA-256: sha256:ee17e19def036af88efa6cea7c55c81c83933f7b7d87df1fe29a7382d11575a9
Image archive:   artifact/docker/pact-multiagent-extension-baselines-1ad6c899.tar
Archive SHA-256: 6a887acc3baacb0fce98b43347a18f06def436d1feca62b384b5b17e1ba154f7
Archive size:    1,242,718,208 bytes
Source revision: 1ad6c89926bb3e1fd1b1c52ba0c9a8eac6305029
Tree SHA-256:    ff5d15546c2b67a36906a7ff37c5920eba8e96e190d8cd827407133f1c35989e
Target:          linux/amd64
Package-set SHA-256: faa039ff594ffd962ead7cb94d79ced53f17e4fea893b3aa8b351e41e9a01875
```

The current replacement kit built from commit `7990e196` is recorded in
`artifact/docker/extension-baselines-7990e196.image.json`:

```text
Image tag:       pact-multiagent:extension-baselines-7990e196
Image ID:        sha256:38f34dd501bc2ad78e6ee1e7f20057eeec4954f1ae9495855bc1ecb18ea4a60c
OCI manifest:    sha256:14c4081456b64eef0b136bdfa3e07fb3424b3800fd50520e96f251321abf9c67
Image archive:   artifact/docker/pact-multiagent-extension-baselines-7990e196.tar
Archive SHA-256: 11ff3818e76dedde02bfd985a8ef602db9592b77339f06fba83d0af125731657
Archive size:    1,242,719,744 bytes
Source revision: 7990e196a07cd236bad1d1ba35740f47801ac1a5
Tree SHA-256:    e80490eee280dd2de08587e598055a36c25f5a33251ff4555e1b9c728434468f
Target:          linux/amd64
Packages:        alns==7.0.0, numpy==2.5.3, highspy==1.15.1, pulp==3.2.1
Package-set SHA-256: faa039ff594ffd962ead7cb94d79ced53f17e4fea893b3aa8b351e41e9a01875
```

The replacement uses the baked revision/tree fallback, stamps the actual
extension image identity into v2 JSONL traces, enforces locked parameters and
frozen extension configs, prevents concurrent writers, and supports journaled
readiness/resume. The current sidecar and TAR must travel together. The
`image_manifest_digest` is the OCI image-manifest blob digest; the sidecar also
records the Docker-save compatibility `manifest.json` hash. The immutable
runtime image identity is the `image_id` field.

The `4324534` image predates the parameter-authorization, single-writer, and
bounded-readiness changes and is superseded. Do not reuse its tag, TAR, or
sidecar for a new dispatch. The `1ad6c899` kit is likewise superseded by
`7990e196`; use only the current sidecar above.

The combined kit must be accepted only when the archive, loaded image and
source metadata agree:

```powershell
$Handoff = Get-Content "artifact/docker/extension-baselines-7990e196.image.json" | ConvertFrom-Json
$BaselineImageTag = $Handoff.image_tag
$BaselineImageTar = $Handoff.image_archive
$ExpectedImageId = $Handoff.image_id
$ExpectedArchiveSha256 = $Handoff.archive_sha256
if ((Get-FileHash $BaselineImageTar -Algorithm SHA256).Hash.ToLowerInvariant() -ne $ExpectedArchiveSha256) {
  throw 'baseline extension archive checksum mismatch'
}
docker load --input $BaselineImageTar
$BaselineImageId = docker image inspect $BaselineImageTag --format '{{.Id}}'
if ($BaselineImageId -ne $ExpectedImageId) {
  throw 'baseline extension image ID mismatch after load'
}
```

The extension reuses the frozen manifests already used by primary and
ablation. The source release is
`artifact/data/confirmatory_v6_active_v5_runtime_r2`, and its scientific frozen
dataset lock is:

```text
Dataset root:       artifact/data/confirmatory_v6_frozen
freeze_lock SHA-256: 23c3ea3474e9c0c9533ed82a9308f89a67795ca8acdd7d7d8954e0e01f412c8
manifest_index SHA:  c8651741df532c1aeba33366280bc9a01e91471a6dc75e9e727897f59d26e2ec
```

Run one shard at a time with an empty, dedicated output root. For a stopped or
failed shard, rerun the identical command and output root with `--resume`; do
not delete the root or start a second writer concurrently. Resume checks the
batch identity, each journaled trace checksum and full trace identity before
skipping it. A trace published just before a crash is validated and adopted.
Interrupted `.attempt-*` files are retained for diagnosis but are not counted
as completed cells. Never resume outputs created with the v3 runner; use a new
output root with the replacement image. The working
directory is intentional: runlist entries are relative to the frozen dataset,
while the other paths are absolute inside the container.

```powershell
$Shard = '02'                    # use 01, 02, 03 or 04
$DataRoot = (Resolve-Path 'artifact/data').Path
$BaselineOutputRoot = "C:\pact-confirmatory\established-baselines\shard-$Shard"
New-Item -ItemType Directory -Force $BaselineOutputRoot | Out-Null
if (@(Get-ChildItem -Force $BaselineOutputRoot).Count -ne 0) {
  throw 'baseline extension output root must be empty for a new batch'
}

docker run --rm --init --platform linux/amd64 --read-only `
  --tmpfs /tmp:rw,noexec,nosuid,size=512m `
  --env "PACT_EXECUTION_IMAGE=$BaselineImageId" `
  --volume "$($DataRoot):/workspace/artifact/data:ro" `
  --volume "$($BaselineOutputRoot):/outputs/established-baselines:rw" `
  --workdir /workspace/artifact/data/confirmatory_v6_active_v5_runtime_r2/runlists `
  $BaselineImageTag /workspace/artifact/scripts/run_extension_baselines.py `
  --release "/workspace/artifact/data/confirmatory_v6_active_v5_runtime_r2/releases/shard-$Shard/release.json" `
  --manifest-list "shard-$Shard.txt" `
  --parameters /workspace/artifact/configs/parameters.yaml `
  --protocol /workspace/artifact/configs/runtime_protocol.yaml `
  --alns-config /workspace/artifact/configs/methods/alns.yaml `
  --dgls-config /workspace/artifact/configs/methods/dgls.yaml `
  --methods pact,alns,dgls `
  --output-root /outputs/established-baselines
if ($LASTEXITCODE -ne 0) { throw "established-baseline extension failed: shard-$Shard" }
```

For a restart, remove the empty-root check above and add `--resume` to the
runner arguments. Keep the same image ID, dataset, configs, runlist and output
root. A scientific-identity mismatch or a corrupted completed trace is a hard
error requiring investigation, not a signal to overwrite evidence.

Before full dispatch, run the same command against the intended shard and
storage with `--stop-after-cells 1000`. A successful bounded run records
`status: readiness_sample_completed` after exactly 1,000 durable journal
records. Rerun the identical bounded command with `--resume` to validate all
1,000 trace checksums and identities without executing another cell. Measure
elapsed time, output growth, and free space from this run. Only after the
readiness report passes should the operator rerun with `--resume` and without
`--stop-after-cells` to complete the shard. The bound is operational only and
is deliberately excluded from the scientific run identity. Preserve
`extension-readiness-sample.json`; it binds the durable journal hash and run
identity and is not overwritten by the later full resume.

The runner holds `.extension-batch.lock` for its entire process lifetime. An
active second writer for the same output root is a hard error; never remove the
lock file to bypass this check. The file may remain after a stopped process,
but the OS lock is released automatically and a normal `--resume` reacquires
it.

The resulting `extension-metadata.json` and JSONL traces are extension evidence
only. Preserve the image ID, archive checksum, source revision/tree hash, lock
checksum, shard, output inventory and metadata together; do not report ALNS or
DGLS as primary or ablation-core results.

The metadata contract is `pact.established-baseline-extension/v4`. The small
`extension-metadata.json` is written at batch start and finish/failure, not
after each cell. Each completed cell appends one durable line to
`extension-cells.journal.jsonl`. At minimum,
the handoff must retain:

```text
run_identity.protocol_checksum
run_identity.methods                    # pact, alns, dgls
run_identity.manifest_identities[]      # content + file checksum per manifest
run_identity.cell_controls[]            # gamma, seed_slot, repetition_index
run_identity.source_revision
run_identity.repo_tree_sha256
run_identity.lock_checksum               # SHA-256(uv.lock)
run_identity.package_set_checksum
run_identity.config_identity.alns.hash
run_identity.config_identity.dgls.hash
run_identity.execution_image             # immutable sha256 image ID
run_identity.dgls_reference_commit
method_configs.alns.config_hash
method_configs.dgls.config_hash
release.release_checksum
release.execution_evidence_plan_checksum
journal                                  # extension-cells.journal.jsonl
expected_cells, completed_cells
journal[].trace                          # relative JSONL trace path
journal[].trace_sha256                   # SHA-256 of canonical trace
```

Every v2 JSONL event retains the frozen release/lock identity but stamps the
extension source revision, tree, package lock/set and actual extension image
ID in its runtime provenance fields. Verify the trace `execution_image`
against the replacement sidecar's immutable image ID. `PACT_EXECUTION_IMAGE`
must be set to the image ID inspected from the loaded image; a tag alone is
not sufficient provenance.

The frozen semantic config hashes for the checked-in controls are
`ALNS=b069733e8013f1ae444d8a987de43b7280b6bda82362f6463075f743859e37dd` and
`DGLS=be9c81d44ca0dc8a6daee2a9cdae1e2c7e2ebd04aa281fa332568ab8b15fde64`.
The DGLS reference is the clean-room reference at commit
`0c4bc46f715d735e1b52f48538ae45220e515938`; no explicit reuse licence was
found. A DGLS run is invalid if either config hash, the immutable image ID, the
`uv.lock` checksum, or the release identity differs from the metadata.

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
