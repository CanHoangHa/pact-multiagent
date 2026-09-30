# Confirmatory v6 ablation-core r2 — Ubuntu, shards 03 and 04

Runbook này dùng immutable handoff `ec2e82f3`, chạy đồng thời core-ablation
shard 03 và 04, và ghi kết quả vào checkout hiện tại:

```text
/home/khanhnguyen2712/Documents/Capstone Project - FSE Paper/pact-multiagent/artifact/results
```

Core-r2 chỉ gồm `pact`, `pact_no_prices`, `pact_congestion_only` và
`pact_conflict_only` tại gamma `1.0`. Mỗi shard có 972 manifests và 139.968
cells. Không đưa `pact_log_linear`, ILP, primary-r2 hoặc ablation-r1 vào output
này.

Script `CONFIRMATORY_V6_ABLATION_CORE_R2_ARCHIVER.py` là tùy chọn tiết kiệm
dung lượng. Nó chỉ nén trace sau khi cell đã có journal record durable, xác minh
SHA-256 của nội dung giải nén, ghi index rồi mới xóa `events.jsonl`. Runner không
đọc `.jsonl.gz`; phải phục hồi toàn bộ trace của shard trước mọi lần `--resume`
hoặc validation-resume.

## 1. Biến cố định

Chạy bằng Bash từ repository root:

```bash
set -euo pipefail

export REPO='/home/khanhnguyen2712/Documents/Capstone Project - FSE Paper/pact-multiagent'
cd "$REPO"

export DATA_ROOT="$REPO/artifact/data"
export EXPORTS="$DATA_ROOT/exports"
export RELEASE_NAME='confirmatory_v6_active_v5_ablation_core_r2'
export RELEASE_ROOT="$DATA_ROOT/$RELEASE_NAME"

export IMAGE_REF='pact-multiagent:benchmark-highs-v2-rescoped-ablation-ec2e82f3'
export IMAGE_ID='sha256:962ec63c37573606932882b49a2f5e35a57a260134d5db14a8956c4e5289395b'
export IMAGE_TAR_NAME='pact-multiagent-benchmark-highs-v2-962ec63c.tar'
export IMAGE_TAR_SHA256='bf148626326c6fe2ba8b8b18d4fd15070e6ce5fba2fc31ca127af7813630d3f2'

export GATE="$EXPORTS/pilot-v9-gate-decision.json"
export HANDOFF_ROOT="$EXPORTS/rescoped-ec2e82f3-unpacked"
export RESULTS_ROOT="$REPO/artifact/results"
export RAW_ROOT="$RESULTS_ROOT/raw"

mkdir -p "$HANDOFF_ROOT" "$RESULTS_ROOT" "$RAW_ROOT"

command -v docker
command -v jq
command -v unzip
command -v sha256sum
command -v python3
command -v gzip

git merge-base --is-ancestor \
  ec2e82f3b715e91da1ba7c7ba7db9fbba19289d6 HEAD
```

Không build lại image từ checkout đang có thay đổi. Execution code đến từ
immutable image bên dưới.

## 2. Xác minh handoff và frozen dataset

```bash
cd "$EXPORTS"
sha256sum -c CONFIRMATORY_V6_RESCOPE_EC2E82F3_SHA256SUMS.txt

export FREEZE_LOCK="$DATA_ROOT/confirmatory_v6_frozen/freeze_lock.json"
test "$(sha256sum "$FREEZE_LOCK" | awk '{print $1}')" = \
  '23c3ea3474c9e0c9533ed82a9308f89a67795ca8acdd7d7d8954e0e01f412c8f'

jq -e '
  .schema == "pact.confirmatory-expansion-decision/v1" and
  .status == "PILOT_GATE_DECISION" and
  .method_blinded == true and
  .confirmatory_repositories == 20 and
  .repository_expansion_triggered == false and
  .seed_expansion_triggered == false
' "$GATE" >/dev/null
```

Tất cả lệnh phải trả mã 0.

## 3. Giải nén và xác minh core-r2 release

Chỉ giải nén nếu release root chưa tồn tại. Không ghi đè một release dở dang.

```bash
if test ! -e "$RELEASE_ROOT"; then
  unzip -q \
    "$EXPORTS/confirmatory_v6_active_v5_ablation_core_r2.zip" \
    -d "$DATA_ROOT"
fi

jq -e '
  .release_count == 4 and
  .manifest_count == 3888 and
  ([.releases[].manifest_count] | add) == 3888 and
  ([.releases[].cell_count] | add) == 559872
' "$RELEASE_ROOT/release_set.json" >/dev/null

for SHARD in 03 04; do
  jq -e '
    .cell_plan_family == "primary_ablation_core" and
    .evidence_class == "confirmatory" and
    .inference_class == "confirmatory" and
    .manifest_count == 972 and
    .cell_count == 139968 and
    .gamma_values == [1.0] and
    (.method_ids | sort) ==
      (["pact", "pact_no_prices", "pact_congestion_only", "pact_conflict_only"] | sort)
  ' "$RELEASE_ROOT/locks/shard-$SHARD/cell_plan_lock.json" >/dev/null
done
```

## 4. Load immutable Docker image

```bash
if test ! -e "$HANDOFF_ROOT/$IMAGE_TAR_NAME"; then
  unzip -q \
    "$EXPORTS/pact-confirmatory-v6-rescoped-ec2e82f3-bundle.zip" \
    -d "$HANDOFF_ROOT"
fi

test "$(sha256sum "$HANDOFF_ROOT/$IMAGE_TAR_NAME" | awk '{print $1}')" = \
  "$IMAGE_TAR_SHA256"

sudo systemctl start docker
docker info >/dev/null

docker image inspect "$IMAGE_REF" >/dev/null 2>&1 || \
  docker load --input "$HANDOFF_ROOT/$IMAGE_TAR_NAME"

test "$(docker image inspect "$IMAGE_REF" --format '{{.Id}}')" = "$IMAGE_ID"
```

Không pull, rebuild hoặc retag image.

## 5. Tạo output riêng cho shard 03 và 04

```bash
for SHARD in 03 04; do
  RUN_ID="confirmatory-v6-active-v5-ablation-core-r2-shard-$SHARD"
  mkdir -p \
    "$RESULTS_ROOT/logs/$RUN_ID" \
    "$RESULTS_ROOT/reports/$RUN_ID"
done
```

Với một run mới, các lệnh sau phải pass. Khi resume đúng output cũ, bỏ bước
này và thực hiện bước phục hồi gzip ở mục 11 trước khi chạy runner.

```bash
for SHARD in 03 04; do
  RUN_ID="confirmatory-v6-active-v5-ablation-core-r2-shard-$SHARD"
  test ! -e "$RESULTS_ROOT/$RUN_ID.csv"
  test ! -e "$RESULTS_ROOT/$RUN_ID.csv.journal.jsonl"
  test ! -e "$RAW_ROOT/$RUN_ID"
done
```

## 6. Operator preflight cho cả hai shard

```bash
for SHARD in 03 04; do
  RUN_ID="confirmatory-v6-active-v5-ablation-core-r2-shard-$SHARD"
  PREFLIGHT="$RESULTS_ROOT/reports/$RUN_ID/preflight-shard-$SHARD.json"

  docker run --rm --init \
    --platform linux/amd64 \
    --read-only \
    --tmpfs /tmp:rw,noexec,nosuid,size=512m \
    -e "PACT_EXECUTION_IMAGE=$IMAGE_ID" \
    --mount "type=bind,source=$DATA_ROOT,target=/workspace/artifact/data,readonly" \
    --mount "type=bind,source=$GATE,target=/inputs/pilot-v9-gate-decision.json,readonly" \
    "$IMAGE_REF" \
    artifact/scripts/check_setup.py \
    --release "artifact/data/$RELEASE_NAME/releases/shard-$SHARD/release.json" \
    --manifest-list "artifact/data/$RELEASE_NAME/runlists/shard-$SHARD.txt" \
    --parameters artifact/configs/parameters.yaml \
    --pilot-gate-report /inputs/pilot-v9-gate-decision.json \
    --require-solver \
    > "$PREFLIGHT"

  jq -e --arg image "$IMAGE_ID" '
    .errors == [] and
    .cell_plan.status == "PASS" and
    .cell_plan.manifest_count == 972 and
    .cell_plan.cell_count == 139968 and
    .environment_identity.execution_image == $image
  ' "$PREFLIGHT" >/dev/null

  echo "PASS: shard-$SHARD preflight"
done
```

## 7. ETA và disk readiness

Mỗi report cần phép đo thật tối thiểu 1.000 cells trên cùng image, filesystem và
chế độ chạy đồng thời. Repo không có `--max-cells`; không tự sửa lock hoặc tạo
subset. Nếu chưa có phép đo được nhóm duyệt, dừng ở đây.

```bash
export SAMPLE_CELLS_03=1000
export SAMPLE_SECONDS_03='<SỐ_ĐO_THỰC_TẾ_KHI_CHẠY_ĐỒNG_THỜI>'
export SAMPLE_BYTES_03='<SỐ_BYTE_TĂNG_THỰC_TẾ_KHI_NÉN>'

export SAMPLE_CELLS_04=1000
export SAMPLE_SECONDS_04='<SỐ_ĐO_THỰC_TẾ_KHI_CHẠY_ĐỒNG_THỜI>'
export SAMPLE_BYTES_04='<SỐ_BYTE_TĂNG_THỰC_TẾ_KHI_NÉN>'
```

Tạo readiness reports:

```bash
FREE_BYTES="$(df --output=avail -B1 "$RESULTS_ROOT" | tail -n 1 | tr -d ' ')"

for SHARD in 03 04; do
  RUN_ID="confirmatory-v6-active-v5-ablation-core-r2-shard-$SHARD"
  READINESS="$RESULTS_ROOT/reports/$RUN_ID/readiness-shard-$SHARD.json"

  if test "$SHARD" = 03; then
    SAMPLE_CELLS="$SAMPLE_CELLS_03"
    SAMPLE_SECONDS="$SAMPLE_SECONDS_03"
    SAMPLE_BYTES="$SAMPLE_BYTES_03"
  else
    SAMPLE_CELLS="$SAMPLE_CELLS_04"
    SAMPLE_SECONDS="$SAMPLE_SECONDS_04"
    SAMPLE_BYTES="$SAMPLE_BYTES_04"
  fi

  test ! -e "$READINESS"

  python3 artifact/scripts/check_dispatch_readiness.py \
    --release-set "$RELEASE_ROOT/release_set.json" \
    --run-id "$RUN_ID" \
    --sample-cells "$SAMPLE_CELLS" \
    --sample-seconds "$SAMPLE_SECONDS" \
    --sample-bytes "$SAMPLE_BYTES" \
    --free-bytes "$FREE_BYTES" \
    --reserve-bytes $((40 * 1024 * 1024 * 1024)) \
    --max-hours 36 \
    --disk-safety-factor 1.25 \
    --output "$READINESS"

  jq -e '.status == "PASS"' "$READINESS" >/dev/null
done
```

Hai report riêng lẻ cùng nhìn thấy một free-space value. Kiểm tra tổng dự báo
cho hai shard và chỉ giữ một reserve 40 GiB:

```bash
READINESS_03="$RESULTS_ROOT/reports/confirmatory-v6-active-v5-ablation-core-r2-shard-03/readiness-shard-03.json"
READINESS_04="$RESULTS_ROOT/reports/confirmatory-v6-active-v5-ablation-core-r2-shard-04/readiness-shard-04.json"

PROJECTED_03="$(jq -r '.projection.output_bytes' "$READINESS_03")"
PROJECTED_04="$(jq -r '.projection.output_bytes' "$READINESS_04")"
FREE_BYTES="$(df --output=avail -B1 "$RESULTS_ROOT" | tail -n 1 | tr -d ' ')"
RESERVE_BYTES=$((40 * 1024 * 1024 * 1024))
COMBINED_REQUIRED=$((PROJECTED_03 + PROJECTED_04 + RESERVE_BYTES))

printf 'free=%s combined-required=%s\n' "$FREE_BYTES" "$COMBINED_REQUIRED"
test "$COMBINED_REQUIRED" -le "$FREE_BYTES"
```

Không dispatch nếu một readiness report hoặc combined disk gate fail.

## 8. Bật hai archiver

Archiver dùng được cho core-r2 nhưng là công cụ host-side, không thuộc immutable
execution image. Nó không thay đổi CSV, journal, release hoặc lock.

Chạy self-test:

```bash
export REPO='/home/khanhnguyen2712/Documents/Capstone Project - FSE Paper/pact-multiagent'
export RESULTS_ROOT="$REPO/artifact/results"

: "${RESULTS_ROOT:?RESULTS_ROOT chưa được đặt}"
test -d "$RESULTS_ROOT"

for SHARD in 03 04; do
  RUN_ID="confirmatory-v6-active-v5-ablation-core-r2-shard-$SHARD"
  mkdir -p "$RESULTS_ROOT/logs/$RUN_ID"
done

cd "$REPO"
/usr/bin/python3 CONFIRMATORY_V6_ABLATION_CORE_R2_ARCHIVER.py --self-test
```

Docker thường tạo trace với owner `root`. Làm mới sudo credential rồi chạy hai
archiver nền trước runner:

```bash
sudo -v

sudo /usr/bin/python3 CONFIRMATORY_V6_ABLATION_CORE_R2_ARCHIVER.py \
  "$RESULTS_ROOT" 03 \
  > "$RESULTS_ROOT/logs/confirmatory-v6-active-v5-ablation-core-r2-shard-03/archiver.log" \
  2>&1 &
ARCHIVER_PID_03=$!

sudo /usr/bin/python3 CONFIRMATORY_V6_ABLATION_CORE_R2_ARCHIVER.py \
  "$RESULTS_ROOT" 04 \
  > "$RESULTS_ROOT/logs/confirmatory-v6-active-v5-ablation-core-r2-shard-04/archiver.log" \
  2>&1 &
ARCHIVER_PID_04=$!

printf 'archiver shard-03 PID=%s\n' "$ARCHIVER_PID_03"
printf 'archiver shard-04 PID=%s\n' "$ARCHIVER_PID_04"
```

Mỗi archiver chờ journal, xử lý đúng shard của nó và tự dừng tại
`139968/139968`. Nếu archiver báo lỗi, dừng runner và giữ nguyên mọi file.

## 9. Chạy đồng thời shard 03 và 04

Khai báo runner dùng chung:

```bash
run_shard() {
  local shard="$1"
  local run_id="confirmatory-v6-active-v5-ablation-core-r2-shard-$shard"

  docker run --rm --init \
    --name "pact-core-r2-shard-$shard" \
    --platform linux/amd64 \
    --read-only \
    --tmpfs /tmp:rw,noexec,nosuid,size=512m \
    -e "PACT_EXECUTION_IMAGE=$IMAGE_ID" \
    --mount "type=bind,source=$DATA_ROOT,target=/workspace/artifact/data,readonly" \
    --mount "type=bind,source=$GATE,target=/inputs/pilot-v9-gate-decision.json,readonly" \
    --mount "type=bind,source=$RESULTS_ROOT,target=/outputs/results" \
    --mount "type=bind,source=$RAW_ROOT,target=/outputs/raw" \
    "$IMAGE_REF" \
    artifact/scripts/run_slice.py \
    --release "artifact/data/$RELEASE_NAME/releases/shard-$shard/release.json" \
    --manifest-list "artifact/data/$RELEASE_NAME/runlists/shard-$shard.txt" \
    --methods ablation-core \
    --parameters artifact/configs/parameters.yaml \
    --provenance-ledger artifact/configs/supersession_ledger_v5.json \
    --pilot-gate-report /inputs/pilot-v9-gate-decision.json \
    --resume \
    --run-id "$run_id" \
    --runs-root /outputs/raw \
    --output "/outputs/results/$run_id.csv" \
    --journal "/outputs/results/$run_id.csv.journal.jsonl"
}
```

Fail nếu container cùng tên đã tồn tại:

```bash
for SHARD in 03 04; do
  if docker container inspect "pact-core-r2-shard-$SHARD" >/dev/null 2>&1; then
    echo "Container pact-core-r2-shard-$SHARD đã tồn tại" >&2
    exit 2
  fi
done
```

Khởi chạy hai runner:

```bash
run_shard 03 \
  >> "$RESULTS_ROOT/logs/confirmatory-v6-active-v5-ablation-core-r2-shard-03/stdout-progress.log" \
  2>> "$RESULTS_ROOT/logs/confirmatory-v6-active-v5-ablation-core-r2-shard-03/stderr.log" &
RUNNER_PID_03=$!

run_shard 04 \
  >> "$RESULTS_ROOT/logs/confirmatory-v6-active-v5-ablation-core-r2-shard-04/stdout-progress.log" \
  2>> "$RESULTS_ROOT/logs/confirmatory-v6-active-v5-ablation-core-r2-shard-04/stderr.log" &
RUNNER_PID_04=$!

printf 'runner shard-03 PID=%s\n' "$RUNNER_PID_03"
printf 'runner shard-04 PID=%s\n' "$RUNNER_PID_04"
```

Giữ terminal mở. Không logout hoặc đóng shell chứa hai background jobs.

## 10. Theo dõi hai runner và hai archiver

Block này chạy độc lập trong terminal khác; nó không dùng `RUNNER_PID_*` hoặc
`ARCHIVER_PID_*` của terminal launch.

```bash
export REPO='/home/khanhnguyen2712/Documents/Capstone Project - FSE Paper/pact-multiagent'
export RESULTS_ROOT="$REPO/artifact/results"
export TOTAL_CELLS=139968

while true; do
  ACTIVE=0
  JOURNAL_03="$RESULTS_ROOT/confirmatory-v6-active-v5-ablation-core-r2-shard-03.csv.journal.jsonl"
  JOURNAL_04="$RESULTS_ROOT/confirmatory-v6-active-v5-ablation-core-r2-shard-04.csv.journal.jsonl"
  INDEX_03="$RESULTS_ROOT/reports/confirmatory-v6-active-v5-ablation-core-r2-shard-03/trace-sha256-shard-03.jsonl"
  INDEX_04="$RESULTS_ROOT/reports/confirmatory-v6-active-v5-ablation-core-r2-shard-04/trace-sha256-shard-04.jsonl"

  test -f "$JOURNAL_03" && CELLS_03="$(wc -l < "$JOURNAL_03")" || CELLS_03=0
  test -f "$JOURNAL_04" && CELLS_04="$(wc -l < "$JOURNAL_04")" || CELLS_04=0
  test -f "$INDEX_03" && ARCHIVED_03="$(wc -l < "$INDEX_03")" || ARCHIVED_03=0
  test -f "$INDEX_04" && ARCHIVED_04="$(wc -l < "$INDEX_04")" || ARCHIVED_04=0

  STATUS_03="$(docker container inspect pact-core-r2-shard-03 --format '{{.State.Status}}' 2>/dev/null || echo finished)"
  STATUS_04="$(docker container inspect pact-core-r2-shard-04 --format '{{.State.Status}}' 2>/dev/null || echo finished)"

  case "$STATUS_03" in
    created|running|restarting|paused) ACTIVE=$((ACTIVE + 1)) ;;
  esac
  case "$STATUS_04" in
    created|running|restarting|paused) ACTIVE=$((ACTIVE + 1)) ;;
  esac

  PERCENT_03="$(awk -v n="$CELLS_03" -v total="$TOTAL_CELLS" 'BEGIN {printf "%.2f", 100*n/total}')"
  PERCENT_04="$(awk -v n="$CELLS_04" -v total="$TOTAL_CELLS" 'BEGIN {printf "%.2f", 100*n/total}')"

  printf '%s | 03=%s/%s (%s%%) archived=%s status=%s | 04=%s/%s (%s%%) archived=%s status=%s\n' \
    "$(date '+%F %T')" \
    "$CELLS_03" "$TOTAL_CELLS" "$PERCENT_03" "$ARCHIVED_03" "$STATUS_03" \
    "$CELLS_04" "$TOTAL_CELLS" "$PERCENT_04" "$ARCHIVED_04" "$STATUS_04"

  df -h "$RESULTS_ROOT" | tail -n 1
  docker stats --no-stream pact-core-r2-shard-03 pact-core-r2-shard-04 2>/dev/null || true

  if (( ACTIVE == 0 )); then
    echo 'Hai container đã dừng; kiểm tra exit/log trước closure.'
    break
  fi

  sleep 30
done
```

Tracker chỉ quan sát và luôn để runner tiếp tục. Exit của tracker không phải
exit của experiment. Trong terminal launch, dùng `wait "$RUNNER_PID_03"` và
`wait "$RUNNER_PID_04"` để lấy exit code thật. Nếu free space tiến gần reserve
40 GiB, dừng hai runner có kiểm soát và giữ nguyên output.

## 11. Nếu runner bị dừng và cần resume

Dừng archiver của shard đó bằng `Ctrl+C` nếu đang chạy foreground, hoặc gửi
SIGINT cho PID đã lưu:

```bash
sudo kill -INT "$ARCHIVER_PID_03"  # đổi thành PID shard cần dừng
```

Xử lý hết journal hiện có:

```bash
sudo /usr/bin/python3 CONFIRMATORY_V6_ABLATION_CORE_R2_ARCHIVER.py \
  "$RESULTS_ROOT" 03 --once
```

Runner không đọc gzip. Phục hồi toàn bộ trace của đúng shard trước resume:

```bash
RUN_ID='confirmatory-v6-active-v5-ablation-core-r2-shard-03'
sudo find "$RAW_ROOT/$RUN_ID" -type f -name 'events.jsonl.gz' \
  -exec gzip -d -- {} +

test -z "$(find "$RAW_ROOT/$RUN_ID" -type f -name 'events.jsonl.gz' -print -quit)"
```

Sau đó chạy lại archiver follow-mode rồi chạy lại `run_shard 03`. `--resume`
chỉ reuse trace hoàn chỉnh có identity khớp lock; không xóa journal hoặc trace.

## 12. Hoàn tất archiver và kiểm tra gzip

Khi runner đã hoàn thành, archiver follow-mode phải tự dừng. Nếu còn chạy, chờ
nó bắt kịp. Sau đó xử lý lần cuối và verify:

```bash
for SHARD in 03 04; do
  sudo /usr/bin/python3 CONFIRMATORY_V6_ABLATION_CORE_R2_ARCHIVER.py \
    "$RESULTS_ROOT" "$SHARD" --once
  sudo /usr/bin/python3 CONFIRMATORY_V6_ABLATION_CORE_R2_ARCHIVER.py \
    "$RESULTS_ROOT" "$SHARD" --verify
done
```

Mỗi lệnh `--verify` phải báo `139968/139968`.

## 13. Validation-resume từng shard

Không giải nén cả hai shard cùng lúc nếu dung lượng hạn chế. Làm tuần tự: phục
hồi một shard, validation-resume, rồi nén lại trước khi xử lý shard tiếp theo.

```bash
for SHARD in 03 04; do
  RUN_ID="confirmatory-v6-active-v5-ablation-core-r2-shard-$SHARD"
  VALIDATION_LOG="$RESULTS_ROOT/logs/$RUN_ID/resume-validation.log"

  sudo find "$RAW_ROOT/$RUN_ID" -type f -name 'events.jsonl.gz' \
    -exec gzip -d -- {} +

  test -z "$(find "$RAW_ROOT/$RUN_ID" -type f -name 'events.jsonl.gz' -print -quit)"

  run_shard "$SHARD" > "$VALIDATION_LOG" 2>&1

  grep -Fx 'completed cells : 139968' "$VALIDATION_LOG"
  grep -Fx "evidence        : ['confirmatory']" "$VALIDATION_LOG"

  sudo /usr/bin/python3 CONFIRMATORY_V6_ABLATION_CORE_R2_ARCHIVER.py \
    "$RESULTS_ROOT" "$SHARD" --once
  sudo /usr/bin/python3 CONFIRMATORY_V6_ABLATION_CORE_R2_ARCHIVER.py \
    "$RESULTS_ROOT" "$SHARD" --verify
done
```

## 14. Closure và checksum

```bash
for SHARD in 03 04; do
  RUN_ID="confirmatory-v6-active-v5-ablation-core-r2-shard-$SHARD"
  CSV="$RESULTS_ROOT/$RUN_ID.csv"
  JOURNAL="$CSV.journal.jsonl"
  LOG_ROOT="$RESULTS_ROOT/logs/$RUN_ID"
  REPORT_ROOT="$RESULTS_ROOT/reports/$RUN_ID"
  INDEX="$REPORT_ROOT/trace-sha256-shard-$SHARD.jsonl"

  test "$(( $(wc -l < "$CSV") - 1 ))" -eq 139968
  test "$(wc -l < "$JOURNAL")" -eq 139968
  test "$(wc -l < "$INDEX")" -eq 139968

  sha256sum \
    "$CSV" \
    "$JOURNAL" \
    "$INDEX" \
    "$REPORT_ROOT/preflight-shard-$SHARD.json" \
    "$REPORT_ROOT/readiness-shard-$SHARD.json" \
    "$LOG_ROOT/stdout-progress.log" \
    "$LOG_ROOT/stderr.log" \
    "$LOG_ROOT/archiver.log" \
    "$LOG_ROOT/resume-validation.log" \
    > "$REPORT_ROOT/SHA256SUMS"

  sha256sum -c "$REPORT_ROOT/SHA256SUMS"
  echo "COMPLETE: shard-$SHARD — 139968/139968"
done
```

Giữ toàn bộ `.jsonl.gz`, trace index, CSV, journal, preflight, readiness và log
cho đến khi custodian xác nhận đã nhận và kiểm tra. Không analyze, unblind hoặc
ghép output core-r2 với release khác trên máy operator.
