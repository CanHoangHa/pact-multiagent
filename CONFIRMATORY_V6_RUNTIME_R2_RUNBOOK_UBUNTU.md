# Confirmatory-v6 Runtime-r2 — Ubuntu Terminal (Bash)

Hướng dẫn cho Nam (shard 02), Hà (shard 03), Khánh (shard 04). Mỗi người chạy **một shard**. Không dùng output Pilot/runtime r1; không analyze hoặc unblind từng shard. Các số về thời gian và tài nguyên ở cuối là **ước lượng vận hành**, không phải kết quả thí nghiệm.

Yêu cầu: Ubuntu x86-64, Bash, Git, Docker Engine đang chạy, `unzip`, `sha256sum`, `python3`; tài khoản có quyền dùng Docker. Chạy các lệnh ở repository root. Thay đường dẫn `cd` và vị trí output theo máy của bạn.

## 1. Cập nhật code

```bash
cd "$HOME/workspace/pact-multiagent"
git fetch origin
git switch feat/pilot-data-manifests
git pull --ff-only origin feat/pilot-data-manifests
git rev-parse HEAD
git status --short --untracked-files=no
```

`HEAD` phải là `2bf15e32830146fffe704dabd1b4d7a5d6770faf`; `git status --short --untracked-files=no` không được hiện tracked change. Dừng nếu khác.

## 2. Đặt và kiểm tra bốn file đầu vào

Đặt các file này vào `artifact/data/exports/`:

```text
confirmatory_v6_frozen.zip
confirmatory_v6_active_v5_runtime_r2.zip
pact-multiagent-benchmark-highs-v2-f37aa8ed.tar
pilot-v9-gate-decision.json
```

Kiểm tra tất cả SHA-256 trong một lần; `sha256sum -c` phải báo bốn dòng `OK`:

```bash
sha256sum -c <<'SHA256'
2f6e295c65dec3bc97363de0ef31d30684cc034db9b15eb2a350dc978d723562  artifact/data/exports/confirmatory_v6_frozen.zip
6e6306892282b009f7f33f4c60f9231b9e464e5d4410020a98c96d804c30683f  artifact/data/exports/confirmatory_v6_active_v5_runtime_r2.zip
0c77b261a1b266f216dcb16ef47b1b62bb0a1e345bacf6d9f82374fe68e76c65  artifact/data/exports/pact-multiagent-benchmark-highs-v2-f37aa8ed.tar
837f8f23a0d7294a71733dd0a572d738a8bf7dde99eb265d01244459737f733b  artifact/data/exports/pilot-v9-gate-decision.json
SHA256
```

Sai bất kỳ SHA nào thì dừng.

## 3. Giải nén dữ liệu

Chỉ giải nén khi **cả hai** thư mục đích chưa tồn tại; nếu một thư mục đã có, kiểm tra nguồn gốc trước khi tiếp tục, không ghi đè:

```bash
if test -e artifact/data/confirmatory_v6_frozen || test -e artifact/data/confirmatory_v6_active_v5_runtime_r2; then
  echo 'Đã có thư mục đích; dừng và kiểm tra nguồn gốc.' >&2
else
  unzip -q artifact/data/exports/confirmatory_v6_frozen.zip -d artifact/data
  unzip -q artifact/data/exports/confirmatory_v6_active_v5_runtime_r2.zip -d artifact/data
fi
```

Phải có `artifact/data/confirmatory_v6_frozen/{freeze_lock.json,manifests}` và `artifact/data/confirmatory_v6_active_v5_runtime_r2/{releases,locks,runlists,archives}`. Kiểm tra:

```bash
find artifact/data/confirmatory_v6_frozen/manifests -maxdepth 1 -type f -name '*.json' | wc -l
find artifact/data/confirmatory_v6_active_v5_runtime_r2 -type f | wc -l
sha256sum artifact/data/confirmatory_v6_frozen/freeze_lock.json
```

Kỳ vọng lần lượt: `3888`, `18`, và SHA-256 của `freeze_lock.json` là `23c3ea3474c9e0c9533ed82a9308f89a67795ca8acdd7d7d8954e0e01f412c8f`. Dừng nếu khác.

## 4. Load Docker image

```bash
docker load -i artifact/data/exports/pact-multiagent-benchmark-highs-v2-f37aa8ed.tar
docker image inspect pact-multiagent:benchmark-highs-v2 --format '{{.Id}}'
```

Docker config ID phải là `sha256:bea6037dd50db870a2d1ea2e5b1f05093112af38d1d39ba82a1bf5af6e13ea78`. Execution identity dùng khi chạy là `sha256:f37aa8edab4925aed771264713b26a7f49bb35aeca19b907837c83ac7b55395e`.

## 5. Chọn shard và output

Chọn **một** dòng tương ứng:

```bash
export SHARD=02  # Nam
# export SHARD=03  # Hà
# export SHARD=04  # Khánh
```

```bash
export REPO="$PWD"
export OUT="$HOME/pact-confirmatory/confirmatory_v6_active_v5_runtime_r2"
export GATE="$REPO/artifact/data/exports/pilot-v9-gate-decision.json"
mkdir -p "$OUT"
df -h "$OUT"
```

Nếu muốn output trên ổ khác (ví dụ ổ ngoài gắn tại `/mnt/pact-output`), đổi `OUT` thành **đường dẫn tuyệt đối** trên ổ đó trước `mkdir`, chẳng hạn `export OUT=/mnt/pact-output/confirmatory_v6_active_v5_runtime_r2`. Kiểm tra `df -h "$OUT"` sau khi tạo thư mục để chắc chắn output thực sự nằm trên ổ đó. Linux không có bước `compact` của NTFS. Nếu giữ raw trace không nén, dành ít nhất **200 GiB trống ban đầu** trên filesystem của `OUT` như mức vận hành thận trọng; đây không phải mức đã được đo và **không bảo đảm** đủ. Theo dõi dung lượng khi chạy; dừng và báo nhóm nếu còn dưới 30 GiB. Filesystem chứa repository cũng cần đủ chỗ cho zip, dữ liệu giải nén và Docker image.

Nếu home chỉ còn khoảng **90 GB** và chỉ cần kiểm chứng hậu kỳ, dùng công cụ nén sau journal ở bước 7A. Nó giữ raw trace dưới dạng `.jsonl.gz` và bảng SHA-256 rồi mới xóa `.jsonl`; CSV/journal không bị sửa. **Không xóa thủ công trace chưa có journal.** Runner hiện không đọc `.jsonl.gz`, vì vậy `--resume` sẽ thất bại cho đến khi phục hồi **tất cả** trace cũ về đúng đường dẫn. Trên home ext4 không có nén trong suốt; 90 GB chỉ đủ nếu dung lượng bản nén đo thực tế phù hợp. Giữ 30 GB trống dự phòng. `512m` của `/tmp` không phải giới hạn output hoặc RAM container.

## 6. Preflight shard

```bash
docker run --rm --init --platform linux/amd64 --read-only \
  --tmpfs /tmp:rw,noexec,nosuid,size=512m \
  -e PACT_EXECUTION_IMAGE=sha256:f37aa8edab4925aed771264713b26a7f49bb35aeca19b907837c83ac7b55395e \
  --mount "type=bind,source=$REPO/artifact/data,target=/workspace/artifact/data,readonly" \
  --mount "type=bind,source=$GATE,target=/inputs/pilot-v9-gate-decision.json,readonly" \
  pact-multiagent:benchmark-highs-v2 artifact/scripts/check_setup.py \
  --release "artifact/data/confirmatory_v6_active_v5_runtime_r2/releases/shard-$SHARD/release.json" \
  --manifest-list "artifact/data/confirmatory_v6_active_v5_runtime_r2/runlists/shard-$SHARD.txt" \
  --parameters artifact/configs/parameters.yaml \
  --pilot-gate-report /inputs/pilot-v9-gate-decision.json --require-solver \
  > "$OUT/preflight-shard-$SHARD.json"
```

```bash
python3 - "$OUT/preflight-shard-$SHARD.json" <<'PY'
import json, sys
with open(sys.argv[1], encoding='utf-8') as f:
    errors = json.load(f)['errors']
print('PASS: errors=[]' if errors == [] else f'FAIL: errors={errors}')
sys.exit(0 if errors == [] else 1)
PY
```

Chỉ chạy tiếp khi hiện `PASS: errors=[]`.

## 7A. Nếu chỉ có khoảng 90 GB: bật lưu raw trace dạng nén

Gửi kèm file `CONFIRMATORY_V6_RUNTIME_R2_ARCHIVER.py` với runbook và chép vào repository root. Mở **terminal thứ hai** tại repository root, đặt lại đúng `SHARD` và `OUT` như bước 5. Chạy kiểm tra nhỏ rồi để công cụ lưu trữ chạy **trước khi** bắt đầu lệnh Docker ở bước 7:

```bash
export SHARD=04  # đổi thành 03 hoặc 04 nếu cần
export OUT="$HOME/pact-confirmatory/confirmatory_v6_active_v5_runtime_r2"
/usr/bin/python3 CONFIRMATORY_V6_RUNTIME_R2_ARCHIVER.py --self-test
sudo /usr/bin/python3 CONFIRMATORY_V6_RUNTIME_R2_ARCHIVER.py "$OUT" "$SHARD"
```

Docker tạo `OUT/raw/` và thư mục cell với owner `root:root`, nên **archiver phải chạy qua `sudo`** để ghi file nén ngay cạnh trace; self-test vẫn chạy bằng tài khoản thường. Công cụ chờ journal, chỉ nén trace sau khi journal ghi xong cell tương ứng; nó kiểm tra SHA-256 của nội dung giải nén, ghi `trace-sha256-shard-$SHARD.jsonl`, rồi mới xóa bản chưa nén. Nếu công cụ báo lỗi, dừng Docker bằng `Ctrl+C` và giữ nguyên mọi file để kiểm tra. **Sau khi một trace đã được nén, không chạy lại `--resume` trên output này nếu chưa phục hồi toàn bộ trace.** Công cụ này chỉ dùng thư viện chuẩn Python và không thay đổi code/lock trong Docker image.

## 7. Chạy confirmatory shard

```bash
docker run --rm --init --platform linux/amd64 --read-only \
  --tmpfs /tmp:rw,noexec,nosuid,size=512m \
  -e PACT_EXECUTION_IMAGE=sha256:f37aa8edab4925aed771264713b26a7f49bb35aeca19b907837c83ac7b55395e \
  --mount "type=bind,source=$REPO/artifact/data,target=/workspace/artifact/data,readonly" \
  --mount "type=bind,source=$GATE,target=/inputs/pilot-v9-gate-decision.json,readonly" \
  --mount "type=bind,source=$OUT,target=/outputs" \
  pact-multiagent:benchmark-highs-v2 artifact/scripts/run_slice.py \
  --release "artifact/data/confirmatory_v6_active_v5_runtime_r2/releases/shard-$SHARD/release.json" \
  --manifest-list "artifact/data/confirmatory_v6_active_v5_runtime_r2/runlists/shard-$SHARD.txt" \
  --methods primary --parameters artifact/configs/parameters.yaml \
  --pilot-gate-report /inputs/pilot-v9-gate-decision.json --resume \
  --run-id "confirmatory-v6-active-v5-runtime-r2-shard-$SHARD-primary" \
  --runs-root /outputs/raw \
  --output "/outputs/results/confirmatory-v6-active-v5-runtime-r2-shard-$SHARD-primary.csv"
```

Không thêm `--pilot-blinded`. Nếu **không** dùng bước 7A, có thể chạy lại nguyên lệnh với cùng `OUT` để `--resume`. Nếu đã nén trace ở bước 7A, phải phục hồi toàn bộ `.jsonl` từ `.jsonl.gz` trước khi resume; việc này cần thêm dung lượng.

## 8. Theo dõi tiến độ

Mở terminal khác; đặt đúng `SHARD` và `OUT` như bước 5:

```bash
export SHARD=04
export OUT="$HOME/pact-confirmatory/confirmatory_v6_active_v5_runtime_r2"
JOURNAL="$OUT/results/confirmatory-v6-active-v5-runtime-r2-shard-$SHARD-primary.csv.journal.jsonl"
while true; do
  if test -f "$JOURNAL"; then n=$(wc -l < "$JOURNAL"); else n=0; fi
  printf '%s cells=%s/175932\n' "$(date +%H:%M:%S)" "$n"
  if test -f "$OUT/trace-sha256-shard-$SHARD.jsonl"; then
    printf 'archived=%s\n' "$(wc -l < "$OUT/trace-sha256-shard-$SHARD.jsonl")"
  fi
  df -h "$OUT" | tail -n 1
  free -h | head -n 2
  sleep 30
done
```

`free` là RAM **toàn máy**, không phải peak RSS của container. Nếu filesystem của `OUT` còn dưới 30 GiB, dừng run bằng `Ctrl+C` ở terminal chạy Docker và báo nhóm. Với bước 7A, số `archived` nên bám sát số `cells`; không xóa file thủ công để bắt kịp. Sau khoảng 1–5% cells, chạy riêng `du -sh "$OUT"` và so tốc độ tăng dung lượng với số `archived` để ước lượng tổng dung lượng bản nén.

## 9. Khi hoàn tất

Output phải báo `completed cells : 175932` và `evidence : ['confirmatory']`. Nếu dùng bước 7A, dừng công cụ nén ở terminal thứ hai bằng `Ctrl+C`, rồi xử lý các dòng journal còn lại và kiểm tra toàn bộ bản nén:

```bash
sudo /usr/bin/python3 CONFIRMATORY_V6_RUNTIME_R2_ARCHIVER.py "$OUT" "$SHARD" --once
sudo /usr/bin/python3 CONFIRMATORY_V6_RUNTIME_R2_ARCHIVER.py "$OUT" "$SHARD" --verify
```

`--verify` kiểm tra đủ `175932` journal cells và SHA-256 của nội dung giải nén; đây là kiểm tra **tính toàn vẹn raw trace**, chưa tính lại các metric. Tạo checksum:

```bash
sha256sum "$OUT/results/confirmatory-v6-active-v5-runtime-r2-shard-$SHARD-primary.csv" \
  "$OUT/results/confirmatory-v6-active-v5-runtime-r2-shard-$SHARD-primary.csv.journal.jsonl"
# Nếu dùng bước 7A:
sha256sum "$OUT/trace-sha256-shard-$SHARD.jsonl"
```

Gửi người tổng hợp CSV, journal JSONL, hai SHA-256, preflight và xác nhận `175932/175932`. Nếu dùng bước 7A, gửi thêm **toàn bộ** `OUT/raw/` chứa `.jsonl.gz`, `trace-sha256-shard-$SHARD.jsonl` và SHA-256 của file index. Giữ các bản nén cho đến khi custodian xác nhận đã nhận và kiểm tra xong.

Muốn tính lại metric độc lập từ raw trace, sao chép output lên máy/ổ **đủ chỗ cho dữ liệu giải nén**, phục hồi từng file về đường dẫn cũ rồi chạy lại đúng lệnh Docker ở bước 7 với `--resume`:

```bash
find "$OUT/raw" -type f -name 'events.jsonl.gz' -exec gzip -dk -- {} +
```

Lệnh Docker sẽ đọc lại trace, tính lại từng row và đối chiếu với journal. Không phục hồi toàn bộ trên home 90 GB nếu không đủ chỗ.

## 10. Ước lượng thời gian, RAM và ổ đĩa

**Chưa có wall-time hoặc peak-RSS đo trên full shard r2/host Ubuntu này.** Shard gồm `175932` cells; runner ghi từng cell và dùng một outer worker. Thời gian gần đúng bằng `175932 × số giây/cell bình quân` (chưa kể preflight, giải nén và resume):

| Giả định bình quân |     Thời gian một shard |
| ----------------------: | ------------------------: |
|          0,5 giây/cell |                ~24,4 giờ |
|            1 giây/cell |                ~48,9 giờ |
|            2 giây/cell |   ~97,7 giờ (~4,1 ngày) |
|            5 giây/cell | ~244,4 giờ (~10,2 ngày) |

Đây là **kịch bản tính toán, không phải tốc độ đã đo**. ILP có solver limit 5 giây và process limit 6 giây cho cell ILP, nhưng thời gian dựng model, các phương pháp khác và I/O vẫn ảnh hưởng tổng thời gian. Sau khi có khoảng 1–5% journal, lấy `thời gian đã chạy / số cell hoàn tất × 175932` để cập nhật ETA; cơ cấu cell về sau có thể khác.

**RAM:** Chưa thể ước lượng peak đáng tin cậy từ runbook. Runtime có `outer_workers=1`, HiGHS một thread và tmpfs `/tmp` giới hạn 512 MiB; **512 MiB chỉ là giới hạn `/tmp`, không phải RAM của container**. Profile PORTABLE hướng tới qualification trên host 8 GB nhưng hiện `calibration_state=NOT_CALIBRATED` và memory limit/peak là `MEASURE_FIRST`. Để lập kế hoạch, ưu tiên host **từ 16 GiB RAM** và kiểm tra peak thực tế trong lúc chạy (`docker stats --no-stream` khi container đang hoạt động); 8 GiB chỉ nên dùng sau khi qualification xác nhận đủ.

**Ổ đĩa:** Ba archive đầu vào tại checkout tham chiếu xấp xỉ 157 MiB + 173 MiB + 349 MiB; hai ZIP giải nén tổng khoảng **6,4 GB**. Docker image sau load và raw trace/CSV/journal cần thêm chỗ. Mức **175–180 GB** của bản CMD giả định output được nén NTFS; trên ext4 Ubuntu không có giả định nén này. Vì chưa có số byte/cell của raw trace r2, mức **200 GiB trống** ở bước 5 là điểm bắt đầu thận trọng cho chế độ **không nén**, không phải dự báo dung lượng cuối. Với bước 7A, kiểm tra `du -sh "$OUT"` và `df -h "$OUT"` sau 1–5% cells, ngoại suy `dung lượng OUT / số cell đã nén × 175932`, cộng ít nhất 30 GiB dự phòng và phần input/image trên cùng filesystem nếu có. Không khẳng định 90 GB đủ trước khi đo.
