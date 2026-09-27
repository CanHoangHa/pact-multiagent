# Log-linear sensitivity r2 on Ubuntu

This is the pinned build, release, preflight, dispatch, resume, monitoring and
verification procedure for the current machine. The run is exploratory
sensitivity evidence, not confirmatory RQ3 evidence.

The execution identity is intentionally pinned:

| Field | Required value |
| --- | --- |
| Runtime source revision | `f2995524a6131f39991fb921530f2ccd86fcda53` |
| Runtime tracked-tree SHA-256 | `cccdb8f6696541c191003e9816c40a12407f7316fb43e41b9dd2e38bb11ba207` |
| Runtime image tag | `pact-multiagent:benchmark-highs-v2-log-linear-r2-f2995524` |
| Image config digest | `sha256:51cdf31e37f83c02301b141d62100d0a8ef89eaefa29c24073c980f275235255` |
| Release | `confirmatory_v6_active_v5_log_linear_sensitivity_r2` |
| Cells | 2,916 per shard; 11,664 total |

Later documentation commits such as `c8056ab8` are not runtime revisions for
this release. Do not build or run a `c8056ab8` image against the pinned r2
release. Do not edit or regenerate the locked r1 selection.

## 0. Check whether a run is already active

Run this first in any terminal:

```bash
docker ps \
  --filter 'ancestor=pact-multiagent:benchmark-highs-v2-log-linear-r2-f2995524' \
  --format 'container={{.ID}} status={{.Status}} name={{.Names}}'
```

If this prints a container, do not rebuild, rematerialize, preflight again or
start another shard. Go directly to Section 10 and monitor the active run.

## 1. Install and verify host prerequisites

```bash
set -euo pipefail

command -v git
command -v docker
command -v jq
command -v zip
command -v unzip
command -v sha256sum
command -v tar
docker info >/dev/null
```

If a command other than Docker is missing:

```bash
sudo apt-get update
sudo apt-get install -y git jq zip unzip coreutils tar
```

Docker must work as the current user. Do not prefix the experiment containers
with `sudo`; root-owned release directories are handled explicitly below.

## 2. Export the pinned paths and identities

These variables are safe to paste into every new terminal used for this run:

```bash
set -euo pipefail

export PACT_CONTROL_REPO='/home/khanhnguyen2712/Documents/Capstone Project - FSE Paper/pact-multiagent'
export PACT_DATA_ROOT="$PACT_CONTROL_REPO/artifact/data"
export PACT_BUILD_ROOT="$HOME/pact-loglinear-r2-f2995524"

export PACT_SOURCE_REVISION='f2995524a6131f39991fb921530f2ccd86fcda53'
export PACT_TREE_SHA256='cccdb8f6696541c191003e9816c40a12407f7316fb43e41b9dd2e38bb11ba207'
export PACT_SHORT_REVISION='f2995524'

export PACT_IMAGE_TAG='pact-multiagent:benchmark-highs-v2-log-linear-r2-f2995524'
export PACT_TEST_IMAGE_TAG="$PACT_IMAGE_TAG-test"
export PACT_EXPECTED_IMAGE_CONFIG_ID='sha256:51cdf31e37f83c02301b141d62100d0a8ef89eaefa29c24073c980f275235255'

export PACT_R1_RELEASE="$PACT_DATA_ROOT/confirmatory_v6_active_v5_log_linear_sensitivity_r1"
export PACT_SELECTION_ROOT="$PACT_R1_RELEASE/selection"
export PACT_RELEASE_NAME='confirmatory_v6_active_v5_log_linear_sensitivity_r2'
export PACT_RELEASE_ROOT="$PACT_DATA_ROOT/$PACT_RELEASE_NAME"
export PACT_GATE="$PACT_DATA_ROOT/exports/pilot-v9-gate-decision.json"

export PACT_STAGE="$HOME/pact-confirmatory/releases/log-linear-r2-f2995524"
export PACT_OUTPUT_BASE="$HOME/pact-confirmatory"

test -d "$PACT_DATA_ROOT/confirmatory_v6_active_v5_runtime_r2"
test -d "$PACT_DATA_ROOT/confirmatory_v6_frozen"
test -f "$PACT_SELECTION_ROOT/selection_lock.json"
test -f "$PACT_GATE"
mkdir -p "$PACT_STAGE" "$PACT_OUTPUT_BASE"
```

Preserve the r1 release and failed r1 output as audit-only evidence. Never
resume r1 or import its rows into r2.

## 3. Prepare a clean runtime worktree

Build only from the pinned runtime commit, not from the dirty operational
checkout and not from the later documentation commit.

```bash
cd "$PACT_CONTROL_REPO"

if ! test -e "$PACT_BUILD_ROOT/.git"; then
  git worktree add "$PACT_BUILD_ROOT" "$PACT_SOURCE_REVISION"
fi

cd "$PACT_BUILD_ROOT"
test "$(git rev-parse HEAD)" = "$PACT_SOURCE_REVISION"
test -z "$(git status --short)"
git diff --check

PACT_SOURCE_JSON="$(python3 artifact/scripts/print_source_identity.py)"
test "$(jq -r .execution_revision <<<"$PACT_SOURCE_JSON")" = "$PACT_SOURCE_REVISION"
test "$(jq -r .repo_tree_sha256 <<<"$PACT_SOURCE_JSON")" = "$PACT_TREE_SHA256"
```

Do not amend or add files to this worktree after these checks.

## 4. Build or verify the pinned image

If the runtime image is absent, build and test it. If it already exists, skip
the build and verify its baked identity.

```bash
cd "$PACT_BUILD_ROOT"

if ! docker image inspect "$PACT_IMAGE_TAG" >/dev/null 2>&1; then
  docker build --platform linux/amd64 \
    --target test \
    --file docker/Dockerfile.benchmark \
    --tag "$PACT_TEST_IMAGE_TAG" \
    --build-arg "PACT_BUILD_REVISION=$PACT_SOURCE_REVISION" \
    --build-arg "PACT_BUILD_TREE_SHA256=$PACT_TREE_SHA256" \
    .

  docker run --rm --platform linux/amd64 \
    "$PACT_TEST_IMAGE_TAG" -m pytest -q

  docker build --platform linux/amd64 \
    --target runtime \
    --file docker/Dockerfile.benchmark \
    --tag "$PACT_IMAGE_TAG" \
    --build-arg "PACT_BUILD_REVISION=$PACT_SOURCE_REVISION" \
    --build-arg "PACT_BUILD_TREE_SHA256=$PACT_TREE_SHA256" \
    .
fi

PACT_IMAGE_REVISION="$(
  docker image inspect "$PACT_IMAGE_TAG" \
    --format '{{range .Config.Env}}{{println .}}{{end}}' |
    sed -n 's/^PACT_BUILD_REVISION=//p'
)"
PACT_IMAGE_TREE="$(
  docker image inspect "$PACT_IMAGE_TAG" \
    --format '{{range .Config.Env}}{{println .}}{{end}}' |
    sed -n 's/^PACT_BUILD_TREE_SHA256=//p'
)"

test "$PACT_IMAGE_REVISION" = "$PACT_SOURCE_REVISION"
test "$PACT_IMAGE_TREE" = "$PACT_TREE_SHA256"
```

## 5. Export the image and obtain the config digest

Docker 29 may expose an OCI index digest through `docker image inspect`.
Release locks require the config digest obtained from `docker save`.

```bash
export PACT_IMAGE_TAR="$PACT_STAGE/pact-multiagent-log-linear-r2-f2995524.tar"

if ! test -f "$PACT_IMAGE_TAR"; then
  docker image save --output "$PACT_IMAGE_TAR" "$PACT_IMAGE_TAG"
fi

export PACT_IMAGE_CONFIG_ID="sha256:$(
  tar -xOf "$PACT_IMAGE_TAR" manifest.json |
    jq -er '.[0].Config | split("/")[-1]'
)"

export PACT_IMAGE_INDEX_DIGEST="$(
  docker image inspect "$PACT_IMAGE_TAG" --format '{{.Id}}'
)"

test "$PACT_IMAGE_CONFIG_ID" = "$PACT_EXPECTED_IMAGE_CONFIG_ID"

printf '%s\n' "$PACT_IMAGE_CONFIG_ID" > "$PACT_STAGE/image-config-id.txt"
printf '%s\n' "$PACT_IMAGE_INDEX_DIGEST" > "$PACT_STAGE/image-index-digest.txt"
sha256sum "$PACT_IMAGE_TAR" > "$PACT_IMAGE_TAR.sha256"
```

Do not substitute `PACT_IMAGE_INDEX_DIGEST` for `PACT_IMAGE_CONFIG_ID`.

## 6. Materialize or verify the r2 release

Materialization is atomic and must run only when the r2 release root does not
exist. An existing release is verified, never overwritten.

```bash
if ! test -e "$PACT_RELEASE_ROOT"; then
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
fi

jq -e \
  --arg revision "$PACT_SOURCE_REVISION" \
  --arg tree "$PACT_TREE_SHA256" \
  --arg image "$PACT_IMAGE_CONFIG_ID" '
    .execution_revision == $revision and
    .repo_tree_sha256 == $tree and
    .execution_image == $image and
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

for PACT_SHARD in 01 02 03 04; do
  jq -e \
    --arg revision "$PACT_SOURCE_REVISION" \
    --arg tree "$PACT_TREE_SHA256" \
    --arg image "$PACT_IMAGE_CONFIG_ID" '
      .execution_revision == $revision and
      .repo_tree_checksum == $tree and
      .execution_image == $image and
      .machine == "log-linear-sensitivity-r2" and
      .cell_plan_family == "log_linear_exploratory" and
      .method_ids == ["pact", "pact_log_linear"] and
      .cell_count == 2916
    ' "$PACT_RELEASE_ROOT/locks/shard-$PACT_SHARD/cell_plan_lock.json" >/dev/null
done
```

If this reports `selected manifest ... path mismatch`, the image predates
`f2995524`. Stop; do not edit the selection runlists.

## 7. Preflight all four shards

The Docker materializer creates the release as root. Give only the preflight
report directory back to the invoking user so shell redirection can write.

```bash
set -euo pipefail

PACT_RELEASE_REVISION="$(jq -er .execution_revision "$PACT_RELEASE_ROOT/release_set.json")"
PACT_RELEASE_IMAGE="$(jq -er .execution_image "$PACT_RELEASE_ROOT/release_set.json")"
test "$PACT_RELEASE_REVISION" = "$PACT_IMAGE_REVISION"
test "$PACT_RELEASE_IMAGE" = "$PACT_IMAGE_CONFIG_ID"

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

An `execution_revision` mismatch means the image tag and release were built
from different commits. For this release, both sides must be `f2995524`.

## 8. Package the reviewed release

Package only after all four preflights pass. Existing packages are verified,
not silently replaced.

```bash
export PACT_RELEASE_ZIP="$PACT_STAGE/$PACT_RELEASE_NAME.zip"

if ! test -f "$PACT_RELEASE_ZIP"; then
  (
    cd "$PACT_DATA_ROOT"
    zip -qr "$PACT_RELEASE_ZIP" "$PACT_RELEASE_NAME"
  )
fi

cp "$PACT_GATE" "$PACT_STAGE/pilot-v9-gate-decision.json"
cp "$PACT_CONTROL_REPO/docs/CONFIRMATORY_V6_LOG_LINEAR_SENSITIVITY_R2_RERELEASE_UBUNTU.md" \
  "$PACT_STAGE/"

(
  cd "$PACT_STAGE"
  sha256sum \
    "$(basename "$PACT_RELEASE_ZIP")" \
    "$(basename "$PACT_IMAGE_TAR")" \
    pilot-v9-gate-decision.json \
    CONFIRMATORY_V6_LOG_LINEAR_SENSITIVITY_R2_RERELEASE_UBUNTU.md \
    > SHA256SUMS.txt
  sha256sum -c SHA256SUMS.txt
)
```

## 9. Check disk space and dispatch all four shards sequentially

The four runtime outputs are expected to use about 45 GB. Reserve at least
60 GB before a fresh dispatch.

```bash
PACT_DONE_CELLS="$(
  find "$PACT_OUTPUT_BASE" \
    -mindepth 3 -maxdepth 3 \
    -type f \
    -path '*/confirmatory-v6-active-v5-log-linear-sensitivity-r2-shard-*/results/*.journal.jsonl' \
    -print0 |
    xargs -0 -r wc -l |
    awk '$NF != "total" {sum += $1} END {print sum + 0}'
)"
PACT_AVAILABLE_BYTES="$(df --output=avail -B1 "$HOME" | tail -n1 | tr -d ' ')"
PACT_REQUIRED_BYTES="$((5000000000 + (11664 - PACT_DONE_CELLS) * 4700000))"

test "$PACT_AVAILABLE_BYTES" -ge "$PACT_REQUIRED_BYTES" || {
  echo "Insufficient disk for remaining cells: need $PACT_REQUIRED_BYTES bytes" >&2
  exit 1
}

for PACT_SHARD in 01 02 03 04; do
  PACT_REPORT="$PACT_RELEASE_ROOT/operator-preflight/shard-$PACT_SHARD.json"
  jq -e --arg image "$PACT_IMAGE_CONFIG_ID" '
    .errors == [] and
    .cell_plan.status == "PASS" and
    .cell_plan.manifest_count == 243 and
    .cell_plan.cell_count == 2916 and
    .environment_identity.execution_image == $image
  ' "$PACT_REPORT" >/dev/null
done

test -z "$(docker ps --filter "ancestor=$PACT_IMAGE_TAG" --format '{{.ID}}')" || {
  echo "A log-linear container is already running" >&2
  exit 1
}
```

The following loop is restart-safe. It creates a new output root when absent
and resumes only when the matching locked journal already exists. Any mismatched
journal or trace fails closed inside `run_slice.py`.

```bash
for PACT_SHARD in 01 02 03 04; do
  PACT_RUN_ID="confirmatory-v6-active-v5-log-linear-sensitivity-r2-shard-$PACT_SHARD"
  PACT_OUTPUT_ROOT="$PACT_OUTPUT_BASE/$PACT_RUN_ID"
  PACT_HOST_JOURNAL="$PACT_OUTPUT_ROOT/results/$PACT_RUN_ID.csv.journal.jsonl"

  if test -e "$PACT_OUTPUT_ROOT"; then
    if ! test -f "$PACT_HOST_JOURNAL"; then
      if test -n "$(find "$PACT_OUTPUT_ROOT" -mindepth 1 -print -quit)"; then
        echo "Refusing non-empty output without its locked journal: $PACT_OUTPUT_ROOT" >&2
        exit 1
      fi
    fi
  else
    mkdir "$PACT_OUTPUT_ROOT"
  fi

  docker run --rm --init \
    --name "$PACT_RUN_ID" \
    --platform linux/amd64 \
    --read-only \
    --tmpfs /tmp:rw,noexec,nosuid,size=512m \
    -e "PACT_EXECUTION_IMAGE=$PACT_IMAGE_CONFIG_ID" \
    --mount "type=bind,source=$PACT_DATA_ROOT,target=/workspace/artifact/data,readonly" \
    --mount "type=bind,source=$PACT_GATE,target=/inputs/pilot-v9-gate-decision.json,readonly" \
    --mount "type=bind,source=$PACT_OUTPUT_ROOT,target=/outputs" \
    "$PACT_IMAGE_TAG" artifact/scripts/run_slice.py \
    --release "artifact/data/$PACT_RELEASE_NAME/releases/shard-$PACT_SHARD/release.json" \
    --manifest-list "artifact/data/$PACT_RELEASE_NAME/runlists/shard-$PACT_SHARD.txt" \
    --methods log-linear-sensitivity \
    --parameters artifact/configs/parameters.yaml \
    --provenance-ledger artifact/configs/supersession_ledger_v5.json \
    --pilot-gate-report /inputs/pilot-v9-gate-decision.json \
    --resume \
    --run-id "$PACT_RUN_ID" \
    --runs-root /outputs/raw \
    --output "/outputs/results/$PACT_RUN_ID.csv" \
    --journal "/outputs/results/$PACT_RUN_ID.csv.journal.jsonl"
done
```

Never run two shards concurrently. If the terminal or container stops, export
the variables from Section 2, confirm no container is active, and rerun this
same loop. Completed cells are validated and reused from the locked journal.

## 10. Monitor time, CPU, memory and progress

Run this in a second terminal. `Ctrl+C` stops only the monitor.

```bash
export PACT_OUTPUT_BASE="$HOME/pact-confirmatory"
export PACT_IMAGE_TAG='pact-multiagent:benchmark-highs-v2-log-linear-r2-f2995524'

while true; do
  TOTAL=11664
  PER_SHARD=2916

  CURRENT="$(
    find "$PACT_OUTPUT_BASE" \
      -mindepth 3 -maxdepth 3 \
      -type f \
      -path '*/confirmatory-v6-active-v5-log-linear-sensitivity-r2-shard-*/results/*.journal.jsonl' \
      -printf '%T@ %p\n' |
      sort -nr |
      head -n1 |
      cut -d' ' -f2-
  )"

  DONE="$(
    find "$PACT_OUTPUT_BASE" \
      -mindepth 3 -maxdepth 3 \
      -type f \
      -path '*/confirmatory-v6-active-v5-log-linear-sensitivity-r2-shard-*/results/*.journal.jsonl' \
      -print0 |
      xargs -0 -r wc -l |
      awk '$NF != "total" {sum += $1} END {print sum + 0}'
  )"

  CID="$(
    docker ps \
      --filter "ancestor=$PACT_IMAGE_TAG" \
      --format '{{.ID}}' |
      head -n1
  )"

  clear
  date '+%F %T'

  PCT="$(awk -v d="$DONE" -v t="$TOTAL" 'BEGIN {printf "%.2f", 100*d/t}')"
  printf 'overall        : %d/%d cells (%s%%)\n' "$DONE" "$TOTAL" "$PCT"

  if test -n "$CURRENT"; then
    CURRENT_DONE="$(wc -l < "$CURRENT")"
    CURRENT_RUN="$(basename "$CURRENT" .csv.journal.jsonl)"
    SHARD_PCT="$(awk -v d="$CURRENT_DONE" -v t="$PER_SHARD" 'BEGIN {printf "%.2f", 100*d/t}')"
    printf 'current run    : %s\n' "$CURRENT_RUN"
    printf 'current shard  : %d/%d cells (%s%%)\n' "$CURRENT_DONE" "$PER_SHARD" "$SHARD_PCT"
  fi

  if test -n "$CID" && test -n "$CURRENT"; then
    STARTED="$(docker inspect -f '{{.State.StartedAt}}' "$CID" 2>/dev/null || true)"
    if test -n "$STARTED"; then
      ELAPSED="$(( $(date +%s) - $(date -d "$STARTED" +%s) ))"
      RATE="$(awk -v d="$CURRENT_DONE" -v e="$ELAPSED" 'BEGIN {if(e>0) printf "%.1f", 3600*d/e; else print "0"}')"
      ETA="$(awk -v left="$((TOTAL-DONE))" -v d="$CURRENT_DONE" -v e="$ELAPSED" 'BEGIN {if(d>0) printf "%.0f", left*e/d; else print "0"}')"
      printf 'shard elapsed  : %02d:%02d:%02d\n' "$((ELAPSED/3600))" "$(((ELAPSED%3600)/60))" "$((ELAPSED%60))"
      printf 'rate           : %s cells/hour\n' "$RATE"
      printf 'estimated left : %02d:%02d:%02d\n' "$((ETA/3600))" "$(((ETA%3600)/60))" "$((ETA%60))"
    fi

    timeout 8s docker stats --no-stream \
      --format 'CPU={{.CPUPerc}} | RAM={{.MemUsage}} ({{.MemPerc}}) | Block I/O={{.BlockIO}} | PIDs={{.PIDs}}' \
      "$CID" || echo 'Docker stats temporarily unavailable'
  elif test "$DONE" -ge "$TOTAL"; then
    echo 'status         : COMPLETE'
  else
    echo 'status         : no active container; between shards or stopped'
  fi

  sleep 5
done
```

Each journal line is one completed cell. ETA is an estimate based on the
current shard rate and will move as manifest sizes change.

## 11. Monitor disk usage

Expected final sizes on this machine are approximately 45 GB for runtime
outputs, 48.4 GB including release/staging, and about 50 GB including the
logical Docker image size. Keep a 60 GB safety budget.

```bash
watch -n 30 '
  du -sh "$HOME"/pact-confirmatory/confirmatory-v6-active-v5-log-linear-sensitivity-r2-shard-* 2>/dev/null
  df -h "$HOME"
'
```

## 12. Verify completion and checksum results

Run only after no log-linear container remains:

```bash
test -z "$(docker ps --filter "ancestor=$PACT_IMAGE_TAG" --format '{{.ID}}')"

PACT_TOTAL_ROWS=0
for PACT_SHARD in 01 02 03 04; do
  PACT_RUN_ID="confirmatory-v6-active-v5-log-linear-sensitivity-r2-shard-$PACT_SHARD"
  PACT_OUTPUT_ROOT="$PACT_OUTPUT_BASE/$PACT_RUN_ID"
  PACT_JOURNAL="$PACT_OUTPUT_ROOT/results/$PACT_RUN_ID.csv.journal.jsonl"
  PACT_CSV="$PACT_OUTPUT_ROOT/results/$PACT_RUN_ID.csv"

  test -f "$PACT_JOURNAL"
  test -f "$PACT_CSV"
  PACT_ROWS="$(wc -l < "$PACT_JOURNAL")"
  test "$PACT_ROWS" -eq 2916
  PACT_TOTAL_ROWS="$((PACT_TOTAL_ROWS + PACT_ROWS))"

  find "$PACT_OUTPUT_ROOT/results" -type f -print0 \
    | sort -z \
    | xargs -0 sha256sum \
    > "$PACT_OUTPUT_ROOT/SHA256SUMS.results.txt"
done

test "$PACT_TOTAL_ROWS" -eq 11664
printf 'verified completed cells: %d\n' "$PACT_TOTAL_ROWS"
```

Keep the four output roots separate. Downstream analysis must retain
`inference_class=exploratory_sensitivity`, the selection identity and the
selection-lock checksum, and must set `reportable=false`.
