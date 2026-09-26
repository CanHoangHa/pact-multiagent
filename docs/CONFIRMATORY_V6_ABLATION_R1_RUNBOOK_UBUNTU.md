# Confirmatory v6 ablation r1 — Ubuntu trên máy Khánh

Runbook này chỉ chạy **một ablation shard** trên checkout hiện tại. Không dùng
image, release, run ID hoặc output ablation để resume primary-r2.

## 0. Identity đã khóa

```text
Repository: /home/khanhnguyen2712/Documents/Capstone Project - FSE Paper/pact-multiagent
Branch: feat/pilot-data-manifests
Release revision: 8f3521129a294eec875dc6554bbef6f19996995b
Minimum branch revision: 87f37cd2962f11452d78618243f931b5fe03178b
Tree SHA-256: 352799a2b67ce04b45eebb9864095f637ea3b6dde2eef6d124eedd27fffa84a8
Image ID (TAR config): sha256:35203cf6ca7f357b0b945fbbd4e699e551b0276d75797621bed2fc0faebe804c
OCI index digest: sha256:bedbd2a17a69c8a92705b5266fc4a7cbae1b2181edd327b4b053930b21575e39
```

Máy hiện là Ubuntu x86-64, Docker Engine 29.8.1. Không pull, rebuild hoặc
retag image trong lúc primary đang chạy.

## 1. Mở terminal tại đúng repository

```bash
set -euo pipefail

export REPO='/home/khanhnguyen2712/Documents/Capstone Project - FSE Paper/pact-multiagent'
cd "$REPO"

test "$(git branch --show-current)" = 'feat/pilot-data-manifests'
test "$(git rev-parse origin/feat/pilot-data-manifests)" = "$(git rev-parse HEAD)"
git merge-base --is-ancestor 87f37cd2962f11452d78618243f931b5fe03178b HEAD
git merge-base --is-ancestor 8f3521129a294eec875dc6554bbef6f19996995b HEAD
```

Checkout này có các deletion/artifact primary do công việc đang chạy. Không
dùng `git clean`, `git reset`, `git restore` hoặc xóa thư mục dữ liệu.

## 2. Xác minh bộ handoff và release

```bash
export EXPORTS="$REPO/artifact/data/exports"
export RELEASE_NAME='confirmatory_v6_active_v5_ablation_r1'
export RELEASE_ROOT="$REPO/artifact/data/$RELEASE_NAME"
export IMAGE_ID='sha256:35203cf6ca7f357b0b945fbbd4e699e551b0276d75797621bed2fc0faebe804c'
export IMAGE_INDEX_DIGEST='sha256:bedbd2a17a69c8a92705b5266fc4a7cbae1b2181edd327b4b053930b21575e39'
export IMAGE_REF='pact-multiagent:benchmark-highs-v2-ablation-r1-8f352112'
export IMAGE_TAR="$EXPORTS/pact-multiagent-benchmark-highs-v2-ablation-r1-8f352112.tar"
export RELEASE_ZIP="$EXPORTS/confirmatory-v6-active-v5-ablation-r1-8f352112.zip"

sha256sum -c <<'SHA256'
0e8da2f35e58cd22d16f97f23809217d362ed2007db8d57c513469809c41f903  artifact/data/exports/pact-multiagent-benchmark-highs-v2-ablation-r1-8f352112.tar
109f06863f29d7ba6bc2223e05c9aaea30d5c5b318964abf6a2c42fad248a15b  artifact/data/exports/confirmatory-v6-active-v5-ablation-r1-8f352112.zip
SHA256

(cd "$RELEASE_ROOT" && sha256sum -c checksums.sha256)

jq -e '
  .release_count == 4 and
  .manifest_count == 3888 and
  ([.releases[].manifest_count] | add) == 3888 and
  ([.releases[].cell_count] | add) == 699840
' "$RELEASE_ROOT/release_set.json" >/dev/null
```

Nếu image không còn trong local Docker cache thì load đúng TAR; bình thường
trên máy này lệnh `inspect` đầu tiên đã thành công.

```bash
archive_image_id="sha256:$(tar -xOf "$IMAGE_TAR" manifest.json | jq -r '.[0].Config | split("/")[-1]')"
test "$archive_image_id" = "$IMAGE_ID"
docker image inspect "$IMAGE_REF" >/dev/null 2>&1 || docker image load -i "$IMAGE_TAR"
observed_image_id="$(docker image inspect "$IMAGE_REF" --format '{{.Id}}')"
case "$observed_image_id" in
  "$IMAGE_ID"|"$IMAGE_INDEX_DIGEST") ;;
  *) echo "unexpected loaded image ID: $observed_image_id" >&2; exit 2;;
esac
```

## 3. Chọn đúng một shard và output riêng

Đổi `01` thành shard được phân công: `01`, `02`, `03` hoặc `04`.

```bash
export SHARD=04
case "$SHARD" in 01|02|03|04) ;; *) echo 'SHARD phải là 01..04' >&2; exit 2;; esac

export RUN_ID="confirmatory-v6-active-v5-ablation-r1-shard-$SHARD"
export OUT="$HOME/pact-confirmatory/confirmatory_v6_active_v5_ablation_r1/shard-$SHARD"
export STDOUT_LOG="$OUT/stdout-progress.log"
export STDERR_LOG="$OUT/stderr.log"
export PREFLIGHT="$OUT/preflight-shard-$SHARD.json"

mkdir -p "$OUT"
df -h "$OUT"
```

Filesystem `/home` hiện chỉ còn khoảng 100 GiB. Chưa có phép đo full-shard
ablation để khẳng định đủ chỗ. Theo dõi dung lượng; dừng và chuyển `OUT` sang
ổ khác nếu còn dưới 30 GiB. Không dùng archiver primary-r2; ablation chỉ dùng
`CONFIRMATORY_V6_ABLATION_R1_ARCHIVER.py`.

Thư mục `OUT` đã tồn tại chỉ được dùng để resume **cùng shard và cùng image**.
Không chép output primary hoặc shard khác vào đây.

### 3A. Tùy chọn nén trace tự động

Nén giúp giảm dung lượng nhưng runner không đọc `events.jsonl.gz`. Sau khi đã
nén, muốn resume hoặc chạy validation-resume phải phục hồi **toàn bộ** trace
về `events.jsonl` trước. Nếu không đủ chỗ để phục hồi, chuyển output sang ổ
khác; không đánh dấu shard complete chỉ bằng kiểm tra gzip.

Trong terminal thứ hai, đặt lại đúng `SHARD` và `OUT`, chạy self-test rồi bật
archiver trước khi bắt đầu bước 5:

```bash
cd "$REPO"
/usr/bin/python3 CONFIRMATORY_V6_ABLATION_R1_ARCHIVER.py --self-test
sudo /usr/bin/python3 CONFIRMATORY_V6_ABLATION_R1_ARCHIVER.py "$OUT" "$SHARD"
```

Archiver chỉ xử lý cell đã có durable journal record, xác minh SHA-256 nội
dung giải nén, ghi `trace-sha256-shard-$SHARD.jsonl`, rồi mới xóa raw trace.
Nó tự dừng ở `174960/174960`. Nếu runner dừng sớm, dừng archiver bằng
`Ctrl+C`, rồi xử lý nốt journal hiện có:

```bash
sudo /usr/bin/python3 CONFIRMATORY_V6_ABLATION_R1_ARCHIVER.py \
  "$OUT" "$SHARD" --once
```

Trước khi resume, cần đủ dung lượng và phục hồi tất cả trace:

```bash
sudo find "$OUT/raw/$RUN_ID" -type f -name 'events.jsonl.gz' \
  -exec gzip -d -- {} +
```

## 4. Preflight shard được giao

```bash
docker run --rm --init --platform linux/amd64 --read-only \
  --tmpfs /tmp:rw,noexec,nosuid,size=512m \
  -e "PACT_EXECUTION_IMAGE=$IMAGE_ID" \
  --mount "type=bind,source=$REPO/artifact/data,target=/workspace/artifact/data,readonly" \
  "$IMAGE_REF" artifact/scripts/check_setup.py \
  --release "artifact/data/$RELEASE_NAME/releases/shard-$SHARD/release.json" \
  --manifest-list "artifact/data/$RELEASE_NAME/runlists/shard-$SHARD.txt" \
  --parameters artifact/configs/parameters.yaml \
  --pilot-gate-report "artifact/data/$RELEASE_NAME/gates/pilot-v9-gate-decision.json" \
  --require-solver > "$PREFLIGHT"

jq -e '
  .errors == [] and
  .cell_plan.status == "PASS" and
  .cell_plan.manifest_count == 972 and
  .cell_plan.cell_count == 174960 and
  .environment_identity.execution_image ==
    "sha256:35203cf6ca7f357b0b945fbbd4e699e551b0276d75797621bed2fc0faebe804c"
' "$PREFLIGHT" >/dev/null

echo "PASS: shard-$SHARD preflight errors=[]"
```

Dừng ngay nếu preflight hoặc `jq` trả mã khác 0.

## 5. Chạy hoặc resume ablation shard

Array dưới đây là lệnh canonical. Giữ nguyên `--methods ablation-study`,
`--resume`, release, runlist, run ID và các output path.

```bash
RUN_ARGS=(
  docker run --rm --init --platform linux/amd64 --read-only
  --tmpfs /tmp:rw,noexec,nosuid,size=512m
  -e "PACT_EXECUTION_IMAGE=$IMAGE_ID"
  --mount "type=bind,source=$REPO/artifact/data,target=/workspace/artifact/data,readonly"
  --mount "type=bind,source=$OUT,target=/outputs"
  "$IMAGE_REF" artifact/scripts/run_slice.py
  --release "artifact/data/$RELEASE_NAME/releases/shard-$SHARD/release.json"
  --manifest-list "artifact/data/$RELEASE_NAME/runlists/shard-$SHARD.txt"
  --methods ablation-study
  --parameters artifact/configs/parameters.yaml
  --pilot-gate-report "artifact/data/$RELEASE_NAME/gates/pilot-v9-gate-decision.json"
  --resume
  --run-id "$RUN_ID"
  --runs-root /outputs/raw
  --output "/outputs/results/$RUN_ID.csv"
  --journal "/outputs/results/$RUN_ID.csv.journal.jsonl"
)

set +e
"${RUN_ARGS[@]}" \
  2> >(tee -a "$STDERR_LOG" >&2) \
  | tee -a "$STDOUT_LOG"
run_status=${PIPESTATUS[0]}
set -e

if (( run_status != 0 )); then
  echo "Shard dừng với exit=$run_status; giữ nguyên OUT và hai log để resume." >&2
  exit "$run_status"
fi
```

Nếu máy reboot hoặc process bị dừng, chạy lại từ bước 1, chọn đúng `SHARD`,
giữ nguyên `OUT`, rồi chạy lại bước 4 và bước 5. Runner chỉ reuse trace hoàn
chỉnh có identity khớp lock; trace hoặc journal sai sẽ fail closed.

## 6. Theo dõi từ terminal khác

```bash
export SHARD=01
export OUT="$HOME/pact-confirmatory/confirmatory_v6_active_v5_ablation_r1/shard-$SHARD"
export RUN_ID="confirmatory-v6-active-v5-ablation-r1-shard-$SHARD"
export JOURNAL="$OUT/results/$RUN_ID.csv.journal.jsonl"

while true; do
  if test -f "$JOURNAL"; then cells=$(wc -l < "$JOURNAL"); else cells=0; fi
  printf '%s cells=%s/174960\n' "$(date '+%F %T')" "$cells"
  df -h "$OUT" | tail -n 1
  sleep 30
done
```

Dừng vòng theo dõi bằng `Ctrl+C`. Không xóa trace, CSV hoặc journal đang chạy.

## 7. Closure bắt buộc

Lần chạy thành công phải in `completed cells : 174960` và
`evidence : ['confirmatory']`. Sau đó chạy lại chính array `RUN_ARGS` trong
cùng terminal để `--resume` kiểm tra toàn bộ journal và canonical traces.
Nếu đã bật archiver, trước tiên chạy `--verify`, sau đó phục hồi toàn bộ gzip
như bước 3A; validation-resume không thể chạy trên trace còn nén:

```bash
sudo /usr/bin/python3 CONFIRMATORY_V6_ABLATION_R1_ARCHIVER.py \
  "$OUT" "$SHARD" --verify
sudo find "$OUT/raw/$RUN_ID" -type f -name 'events.jsonl.gz' \
  -exec gzip -d -- {} +
```

Sau đó chạy closure:

```bash
export VALIDATION_LOG="$OUT/resume-validation.log"
"${RUN_ARGS[@]}" > "$VALIDATION_LOG" 2>&1
grep -Fx 'completed cells : 174960' "$VALIDATION_LOG"
grep -Fx "evidence        : ['confirmatory']" "$VALIDATION_LOG"

export CSV="$OUT/results/$RUN_ID.csv"
export JOURNAL="$OUT/results/$RUN_ID.csv.journal.jsonl"
test "$(( $(wc -l < "$CSV") - 1 ))" -eq 174960
test "$(wc -l < "$JOURNAL")" -eq 174960

sha256sum "$CSV" "$JOURNAL" "$PREFLIGHT" "$STDERR_LOG" > "$OUT/SHA256SUMS"
sha256sum -c "$OUT/SHA256SUMS"
```

Gửi custodian:

- shard ID và xác nhận `174960/174960`;
- CSV, journal, `SHA256SUMS`;
- preflight JSON;
- `stdout-progress.log`, `stderr.log`, `resume-validation.log`;
- toàn bộ `raw/` hoặc đường dẫn lưu trữ đã thống nhất;
- nếu có nén: `trace-sha256-shard-$SHARD.jsonl` và bản gzip trước khi phục hồi.

Không analyze, unblind hoặc ghép kết quả từng shard. Không đánh dấu complete
nếu validation-resume, số dòng hay checksum chưa pass.

## 8. Primary vẫn giữ nguyên

- Người hoàn thành primary không chạy lại.
- Primary đang chạy hoặc shard 02 primary bị dừng chỉ resume bằng image
  `sha256:f37aa8edab4925aed771264713b26a7f49bb35aeca19b907837c83ac7b55395e`.
- Tuyệt đối không dùng tag ablation hoặc execution image `35203cf6...` cho primary.
- Không stop, retag, rebuild hoặc sửa output/container primary từ runbook này.
