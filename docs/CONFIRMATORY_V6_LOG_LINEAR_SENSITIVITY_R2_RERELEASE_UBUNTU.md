# Confirmatory v6 log-linear sensitivity r2 corrective re-release — Ubuntu

This runbook replaces the execution-blocked r1 package. The r1 runner rejected
the locked selection provenance before its first cell. Preserve r1 logs and
artifacts as audit-only evidence; never resume or import them into r2.

R2 reuses the exact locked pre-outcome r1 selection. It changes only the source,
image, release identity and runner validation needed to accept that provenance.

## 1. Prepare a clean committed source

Commit the runner fix, r2 materializer support, supersession ledger and tests
before release work. Run these commands in a clean checkout or isolated
worktree at that commit:

```bash
set -euo pipefail

export PACT_REPO="$(pwd)"
test -z "$(git status --short --untracked-files=no)"
git diff --check

export PACT_SOURCE_JSON="$(python3 artifact/scripts/print_source_identity.py)"
export PACT_SOURCE_REVISION="$(jq -r .execution_revision <<<"$PACT_SOURCE_JSON")"
export PACT_TREE_SHA256="$(jq -r .repo_tree_sha256 <<<"$PACT_SOURCE_JSON")"
export PACT_SHORT_REVISION="${PACT_SOURCE_REVISION:0:8}"
```

Do not build from the current dirty operational checkout. Do not amend the
commit after recording these values.

## 2. Bind existing data and preserve r1 evidence

Point `PACT_DATA_ROOT` at the existing canonical data directory on the machine:

```bash
export PACT_DATA_ROOT='/home/khanhnguyen2712/Documents/Capstone Project - FSE Paper/pact-multiagent/artifact/data'
export PACT_R1_RELEASE="$PACT_DATA_ROOT/confirmatory_v6_active_v5_log_linear_sensitivity_r1"
export PACT_SELECTION_ROOT="$PACT_R1_RELEASE/selection"
export PACT_RELEASE_NAME='confirmatory_v6_active_v5_log_linear_sensitivity_r2'
export PACT_RELEASE_ROOT="$PACT_DATA_ROOT/$PACT_RELEASE_NAME"
export PACT_GATE="$PACT_DATA_ROOT/exports/pilot-v9-gate-decision.json"
export PACT_R1_OUTPUT="$HOME/pact-confirmatory/confirmatory_v6_active_v5_log_linear_sensitivity_r1"
export PACT_STAGE="$HOME/pact-confirmatory/releases/log-linear-r2-$PACT_SHORT_REVISION"

test -d "$PACT_DATA_ROOT/confirmatory_v6_active_v5_runtime_r2"
test -f "$PACT_SELECTION_ROOT/selection_lock.json"
test -f "$PACT_GATE"
test ! -e "$PACT_RELEASE_ROOT"
test ! -e "$PACT_STAGE"
mkdir -p "$PACT_STAGE"

if test -d "$PACT_R1_OUTPUT"; then
  find "$PACT_R1_OUTPUT" -type f -print0 \
    | sort -z \
    | xargs -0 -r sha256sum \
    > "$PACT_STAGE/log-linear-r1-failed-output.sha256"
fi
```

Do not delete, move or edit the r1 release, selection or failed output.

## 3. Build and test the replacement image

```bash
export PACT_IMAGE_TAG="pact-multiagent:benchmark-highs-v2-log-linear-r2-$PACT_SHORT_REVISION"
export PACT_TEST_IMAGE_TAG="$PACT_IMAGE_TAG-test"

docker build --platform linux/amd64 \
  --target test \
  --file docker/Dockerfile.benchmark \
  --tag "$PACT_TEST_IMAGE_TAG" \
  --build-arg "PACT_BUILD_REVISION=$PACT_SOURCE_REVISION" \
  --build-arg "PACT_BUILD_TREE_SHA256=$PACT_TREE_SHA256" \
  .

docker run --rm --platform linux/amd64 "$PACT_TEST_IMAGE_TAG" -m pytest -q

docker build --platform linux/amd64 \
  --target runtime \
  --file docker/Dockerfile.benchmark \
  --tag "$PACT_IMAGE_TAG" \
  --build-arg "PACT_BUILD_REVISION=$PACT_SOURCE_REVISION" \
  --build-arg "PACT_BUILD_TREE_SHA256=$PACT_TREE_SHA256" \
  .
```

Both builds and the complete Docker test suite must exit zero.

## 4. Export and identify the immutable image

Docker 29 may report the OCI index digest from `docker image inspect`; release
locks require the config digest recorded by `docker save`. Keep both values.

```bash
export PACT_IMAGE_TAR="$PACT_STAGE/pact-multiagent-log-linear-r2-$PACT_SHORT_REVISION.tar"
docker image save --output "$PACT_IMAGE_TAR" "$PACT_IMAGE_TAG"

export PACT_IMAGE_CONFIG_ID="sha256:$(
  tar -xOf "$PACT_IMAGE_TAR" manifest.json \
    | jq -er '.[0].Config | split("/")[-1]'
)"
export PACT_IMAGE_INDEX_DIGEST="$(
  docker image inspect "$PACT_IMAGE_TAG" --format '{{.Id}}'
)"

(
  cd "$PACT_STAGE"
  sha256sum "$(basename "$PACT_IMAGE_TAR")" \
    > "$(basename "$PACT_IMAGE_TAR").sha256"
)
printf '%s\n' "$PACT_IMAGE_CONFIG_ID" > "$PACT_STAGE/image-config-id.txt"
printf '%s\n' "$PACT_IMAGE_INDEX_DIGEST" > "$PACT_STAGE/image-index-digest.txt"
```

## 5. Materialize the r2 release

The materializer verifies and copies the existing selection package. It must
create new r2 release IDs and must not rewrite r1.

If an older image failed here with `selected manifest ... path mismatch`, do
not edit the locked selection. Rebuild Steps 3–4 from the current source; the
materializer must validate the runlists from their copied release location.

```bash
docker run --rm --platform linux/amd64 --read-only \
  --tmpfs /tmp:rw,noexec,nosuid,size=512m \
  -e "PACT_EXECUTION_IMAGE=$PACT_IMAGE_CONFIG_ID" \
  --mount "type=bind,source=$PACT_DATA_ROOT,target=/workspace/artifact/data" \
  "$PACT_IMAGE_TAG" artifact/scripts/materialize_confirmatory_active_v5_release.py \
  --scope log-linear-sensitivity \
  --sensitivity-release-revision r2 \
  --source-root artifact/data/confirmatory_v6_active_v5_runtime_r2 \
  --dataset-root artifact/data/confirmatory_v6_frozen \
  --selection-root artifact/data/confirmatory_v6_active_v5_log_linear_sensitivity_r1/selection \
  --output-root "artifact/data/$PACT_RELEASE_NAME" \
  --release-root-reference "artifact/data/$PACT_RELEASE_NAME" \
  --runtime-output-root /outputs \
  --image-digest "$PACT_IMAGE_CONFIG_ID" \
  --bundle-generation-revision "$PACT_SOURCE_REVISION" \
  --analysis-revision "$PACT_SOURCE_REVISION"
```

Validate counts, r2 identities and unchanged selection:

```bash
jq -e '
  .manifest_count == 972 and
  .release_count == 4 and
  .inference_class == "exploratory_sensitivity" and
  ([.releases[].cell_count] | add) == 11664 and
  all(.releases[]; .manifest_count == 243) and
  all(.releases[]; .cell_count == 2916) and
  all(.releases[]; .run_id | contains("log-linear-sensitivity-r2"))
' "$PACT_RELEASE_ROOT/release_set.json" >/dev/null

test "$(sha256sum "$PACT_SELECTION_ROOT/selection_lock.json" | cut -d' ' -f1)" = \
  "$(sha256sum "$PACT_RELEASE_ROOT/selection/selection_lock.json" | cut -d' ' -f1)"
```

## 6. Preflight all four r2 shards

```bash
set -euo pipefail

sudo install -d -o "$(id -u)" -g "$(id -g)" -m 0755 \
  "$PACT_RELEASE_ROOT/operator-preflight"
test -w "$PACT_RELEASE_ROOT/operator-preflight"

for PACT_SHARD in 01 02 03 04; do
  PACT_REPORT="$PACT_RELEASE_ROOT/operator-preflight/shard-$PACT_SHARD.json"

  docker run --rm --init --platform linux/amd64 --read-only \
    --tmpfs /tmp:rw,noexec,nosuid,size=512m \
    -e "PACT_EXECUTION_IMAGE=$PACT_IMAGE_CONFIG_ID" \
    --mount "type=bind,source=$PACT_DATA_ROOT,target=/workspace/artifact/data,readonly" \
    --mount "type=bind,source=$PACT_GATE,target=/inputs/pilot-v9-gate-decision.json,readonly" \
    "$PACT_IMAGE_TAG" artifact/scripts/check_setup.py \
    --release "artifact/data/$PACT_RELEASE_NAME/releases/shard-$PACT_SHARD/release.json" \
    --manifest-list "artifact/data/$PACT_RELEASE_NAME/runlists/shard-$PACT_SHARD.txt" \
    --parameters artifact/configs/parameters.yaml \
    --pilot-gate-report /inputs/pilot-v9-gate-decision.json \
    --require-solver > "$PACT_REPORT"

  jq -e --arg image "$PACT_IMAGE_CONFIG_ID" '
    .errors == [] and
    .cell_plan.status == "PASS" and
    .cell_plan.manifest_count == 243 and
    .cell_plan.cell_count == 2916 and
    .environment_identity.execution_image == $image
  ' "$PACT_REPORT" >/dev/null
done
```

## 7. Package for independent review

```bash
(
  cd "$PACT_DATA_ROOT"
  zip -qr "$PACT_STAGE/$PACT_RELEASE_NAME.zip" "$PACT_RELEASE_NAME"
)

cp "$PACT_GATE" "$PACT_STAGE/pilot-v9-gate-decision.json"
cp "$PACT_REPO/docs/CONFIRMATORY_V6_LOG_LINEAR_SENSITIVITY_R2_RERELEASE_UBUNTU.md" \
  "$PACT_STAGE/"

(
  cd "$PACT_STAGE"
  sha256sum \
    "$PACT_RELEASE_NAME.zip" \
    "$(basename "$PACT_IMAGE_TAR")" \
    pilot-v9-gate-decision.json \
    CONFIRMATORY_V6_LOG_LINEAR_SENSITIVITY_R2_RERELEASE_UBUNTU.md \
    > SHA256SUMS.txt
  sha256sum -c SHA256SUMS.txt
)
```

Independent review must confirm the source commit/tree, image config ID, r2
release IDs, unchanged selection lock, four empty-error preflights, package
checksums and r1 supersession. Only then dispatch r2 sequentially using
`--methods log-linear-sensitivity`; never resume the r1 output directory.
