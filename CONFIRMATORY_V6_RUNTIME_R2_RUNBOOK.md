# Confirmatory-v6 Runtime-r2 Runbook

Hướng dẫn này dành cho ba thành viên còn lại:

- Nam: shard 02
- Hà: shard 03
- Khánh: shard 04

Không dùng output Pilot hoặc runtime r1 cũ. Không analyze hoặc unblind từng shard.

## 1. Cập nhật code

Mở **CMD** tại repository. Nếu repository không nằm ở đường dẫn dưới đây, chỉ thay
đường dẫn trong lệnh `cd`:

```cmd
cd /d A:\workspace\pact-multiagent
git fetch origin
git switch feat/pilot-data-manifests
git pull --ff-only origin feat/pilot-data-manifests
git rev-parse HEAD
git status --short --untracked-files=no
```

HEAD bắt buộc là:

```text
2bf15e32830146fffe704dabd1b4d7a5d6770faf
```

`git status --short --untracked-files=no` không được hiện tracked change.

## 2. Đặt bốn file đầu vào

Đặt vào:

```text
<repo>\artifact\data\exports\
```

Gồm:

```text
confirmatory_v6_frozen.zip
confirmatory_v6_active_v5_runtime_r2.zip
pact-multiagent-benchmark-highs-v2-f37aa8ed.tar
pilot-v9-gate-decision.json
```

Kiểm tra SHA-256:

```cmd
certutil -hashfile "artifact\data\exports\confirmatory_v6_frozen.zip" SHA256
certutil -hashfile "artifact\data\exports\confirmatory_v6_active_v5_runtime_r2.zip" SHA256
certutil -hashfile "artifact\data\exports\pact-multiagent-benchmark-highs-v2-f37aa8ed.tar" SHA256
certutil -hashfile "artifact\data\exports\pilot-v9-gate-decision.json" SHA256
```

Kết quả tương ứng phải là:

```text
confirmatory_v6_frozen.zip
2f6e295c65dec3bc97363de0ef31d30684cc034db9b15eb2a350dc978d723562

confirmatory_v6_active_v5_runtime_r2.zip
6e6306892282b009f7f33f4c60f9231b9e464e5d4410020a98c96d804c30683f

pact-multiagent-benchmark-highs-v2-f37aa8ed.tar
0c77b261a1b266f216dcb16ef47b1b62bb0a1e345bacf6d9f82374fe68e76c65

pilot-v9-gate-decision.json
837f8f23a0d7294a71733dd0a572d738a8bf7dde99eb265d01244459737f733b
```

Sai bất kỳ SHA nào thì dừng.

## 3. Giải nén dữ liệu

Chỉ chạy nếu hai thư mục đích chưa tồn tại:

```cmd
tar -xf "artifact\data\exports\confirmatory_v6_frozen.zip" -C "artifact\data"
tar -xf "artifact\data\exports\confirmatory_v6_active_v5_runtime_r2.zip" -C "artifact\data"
```

Sau đó phải có:

```text
artifact\data\confirmatory_v6_frozen\freeze_lock.json
artifact\data\confirmatory_v6_frozen\manifests
artifact\data\confirmatory_v6_active_v5_runtime_r2\releases
artifact\data\confirmatory_v6_active_v5_runtime_r2\locks
artifact\data\confirmatory_v6_active_v5_runtime_r2\runlists
artifact\data\confirmatory_v6_active_v5_runtime_r2\archives
```

Kiểm tra:

```cmd
powershell -NoProfile -Command "(Get-ChildItem 'artifact\data\confirmatory_v6_frozen\manifests' -Filter '*.json').Count"
powershell -NoProfile -Command "(Get-ChildItem 'artifact\data\confirmatory_v6_active_v5_runtime_r2' -Recurse -File).Count"
certutil -hashfile "artifact\data\confirmatory_v6_frozen\freeze_lock.json" SHA256
```

Kết quả:

```text
3888 manifests
18 runtime files
freeze_lock SHA-256:
23c3ea3474c9e0c9533ed82a9308f89a67795ca8acdd7d7d8954e0e01f412c8f
```

## 4. Load Docker image

```cmd
docker load -i "artifact\data\exports\pact-multiagent-benchmark-highs-v2-f37aa8ed.tar"
docker image inspect pact-multiagent:benchmark-highs-v2 --format "{{.Id}}"
```

Docker config ID phải là:

```text
sha256:bea6037dd50db870a2d1ea2e5b1f05093112af38d1d39ba82a1bf5af6e13ea78
```

Execution identity dùng khi chạy vẫn là:

```text
sha256:f37aa8edab4925aed771264713b26a7f49bb35aeca19b907837c83ac7b55395e
```

## 5. Chọn shard

Nam:

```cmd
set "SHARD=02"
```

Hà:

```cmd
set "SHARD=03"
```

Khánh:

```cmd
set "SHARD=04"
```

Sau đó tất cả chạy:

```cmd
set "REPO=%CD%"
set "OUT=C:\pact-confirmatory\confirmatory_v6_active_v5_runtime_r2"
set "GATE=%CD%\artifact\data\exports\pilot-v9-gate-decision.json"
```

Nên có ít nhất **175-180 GB trống trên C**. Không đủ thì chưa chạy full shard.

## 6. Tạo output và bật NTFS compression

```cmd
mkdir "%OUT%"
compact /c /s:"%OUT%" /i /q
```

Không chạy lại `compact` khi Docker đang chạy.

## 7. Preflight shard

```cmd
docker run --rm --init --platform linux/amd64 --read-only --tmpfs /tmp:rw,noexec,nosuid,size=512m -e PACT_EXECUTION_IMAGE=sha256:f37aa8edab4925aed771264713b26a7f49bb35aeca19b907837c83ac7b55395e --mount "type=bind,source=%REPO%\artifact\data,target=/workspace/artifact/data,readonly" --mount "type=bind,source=%GATE%,target=/inputs/pilot-v9-gate-decision.json,readonly" pact-multiagent:benchmark-highs-v2 artifact/scripts/check_setup.py --release artifact/data/confirmatory_v6_active_v5_runtime_r2/releases/shard-%SHARD%/release.json --manifest-list artifact/data/confirmatory_v6_active_v5_runtime_r2/runlists/shard-%SHARD%.txt --parameters artifact/configs/parameters.yaml --pilot-gate-report /inputs/pilot-v9-gate-decision.json --require-solver > "%OUT%\preflight-shard-%SHARD%.json"
```

Kiểm tra:

```cmd
powershell -NoProfile -Command "$j=Get-Content '%OUT%\preflight-shard-%SHARD%.json' -Raw|ConvertFrom-Json; $j.errors; if($j.errors.Count -eq 0){'PASS: errors=[]'}else{exit 1}"
```

Chỉ chạy tiếp khi hiện:

```text
PASS: errors=[]
```

## 8. Chạy confirmatory shard

```cmd
docker run --rm --init --platform linux/amd64 --read-only --tmpfs /tmp:rw,noexec,nosuid,size=512m -e PACT_EXECUTION_IMAGE=sha256:f37aa8edab4925aed771264713b26a7f49bb35aeca19b907837c83ac7b55395e --mount "type=bind,source=%REPO%\artifact\data,target=/workspace/artifact/data,readonly" --mount "type=bind,source=%GATE%,target=/inputs/pilot-v9-gate-decision.json,readonly" --mount "type=bind,source=%OUT%,target=/outputs" pact-multiagent:benchmark-highs-v2 artifact/scripts/run_slice.py --release artifact/data/confirmatory_v6_active_v5_runtime_r2/releases/shard-%SHARD%/release.json --manifest-list artifact/data/confirmatory_v6_active_v5_runtime_r2/runlists/shard-%SHARD%.txt --methods primary --parameters artifact/configs/parameters.yaml --pilot-gate-report /inputs/pilot-v9-gate-decision.json --resume --run-id confirmatory-v6-active-v5-runtime-r2-shard-%SHARD%-primary --runs-root /outputs/raw --output /outputs/results/confirmatory-v6-active-v5-runtime-r2-shard-%SHARD%-primary.csv
```

Không thêm `--pilot-blinded`.

Nếu bị gián đoạn, chạy lại nguyên lệnh trên để `--resume`.

## 9. Theo dõi tiến độ

Mở CMD khác và đặt lại shard:

```cmd
set "SHARD=02"
```

Đổi thành `03` hoặc `04` tùy người, rồi chạy:

```cmd
powershell -NoProfile -Command "$p='C:\pact-confirmatory\confirmatory_v6_active_v5_runtime_r2\results\confirmatory-v6-active-v5-runtime-r2-shard-%SHARD%-primary.csv.journal.jsonl'; while($true){if(Test-Path -LiteralPath $p){$n=(Get-Content -LiteralPath $p|Measure-Object -Line).Lines}else{$n=0};$free=[math]::Round((Get-PSDrive C).Free/1GB,2);Write-Host ('{0} cells={1}/175932 free={2}GB' -f (Get-Date -Format 'HH:mm:ss'),$n,$free);Start-Sleep 30}"
```

Nếu ổ C còn dưới 30 GB, dừng bằng `Ctrl+C` và báo nhóm. Không xóa raw trace.

## 10. Khi hoàn tất

Phải thấy:

```text
completed cells : 175932
evidence        : ['confirmatory']
```

Tạo checksum:

```cmd
certutil -hashfile "%OUT%\results\confirmatory-v6-active-v5-runtime-r2-shard-%SHARD%-primary.csv" SHA256
certutil -hashfile "%OUT%\results\confirmatory-v6-active-v5-runtime-r2-shard-%SHARD%-primary.csv.journal.jsonl" SHA256
```

Gửi cho người tổng hợp:

- File CSV.
- File journal JSONL.
- Hai SHA-256.
- File preflight.
- Xác nhận `175932/175932`.
- Raw trace phải giữ nguyên cho đến khi custodian xác nhận đã nhận và kiểm tra xong.
