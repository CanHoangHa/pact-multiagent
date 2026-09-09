# Pilot P0

Pilot P0 kiểm tra tính khả thi của các **write-footprint** trước khi chạy benchmark E1. Một run là:

```text
task × write-footprint × seed
```

P0 trả lời câu hỏi: với cùng task, commit, model, budget và seed, việc thay đổi danh sách file được phép ghi có làm task trở nên bất khả thi không?

P0 không đo PACT thắng baseline và không tự đưa ra kết luận pass/fail. Nó là bước kiểm tra dữ liệu/thực thi trước E1.

## File chính

| File | Dùng để làm gì |
|---|---|
| `p0.py` | Tạo kế hoạch run, gọi adapter, kiểm tra observation, ghi JSONL và tóm tắt. |
| `p0_adapter.py` | Tạo Git snapshot cô lập, gọi driver patch, kiểm tra write-footprint và chạy test. |
| `swe_smith_adapter.py` | Tái tạo SWE-smith instance trong Docker, gọi driver và chạy hai nhóm test độc lập. |
| `ollama_driver.py` | Gọi Ollama local và đổi structured output thành patch proposal chuẩn của adapter. |
| `codex_driver.py` | Gọi Codex CLI bằng ChatGPT login và đổi structured output thành patch proposal chuẩn. |
| `p0_types.py` | Type contract dùng chung giữa runner, adapter và driver. |
| `swe_smith.py` | Đọc export SWE-smith cục bộ, giữ metadata cần thiết và tạo P0 config không chứa patch tạo bug. |
| `DESIGN.md` | Tài liệu chi tiết về flow, dữ liệu đầu vào và cách diễn giải kết quả. |

## Cài môi trường

Từ thư mục gốc dự án:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install pyarrow
```

`p0.py` và `p0_adapter.py` chỉ dùng Python standard library. Importer và adapter
SWE-smith cần `pyarrow` để đọc Parquet; chạy thật còn cần Docker và Ollama.

## Chạy demo an toàn

```powershell
.\.venv\Scripts\python.exe -m artifact.src.pilot.p0 run --demo --mock --output p0_demo.jsonl
.\.venv\Scripts\python.exe -m artifact.src.pilot.p0 summarize --input p0_demo.jsonl
```

Demo không mở repository, không chạy test và không gọi agent. File kết quả demo là synthetic plumbing check, không được dùng làm số liệu nghiên cứu.

## Chuẩn bị một P0 thực: local Git

Người làm dữ liệu/task cần cung cấp cho mỗi task:

1. Repository held-out, `repo_path` tuyệt đối và `base_commit` là full Git SHA.
2. Prompt task.
3. `task_test_command`: test trực tiếp cho task. Nó phải fail ở `base_commit`.
4. `full_test_command`: regression suite.
5. `environment_id` để adapter tái tạo setup.
6. Tối thiểu hai footprint, mỗi footprint có `allowed_write_paths` và lý do chọn.

Tạo hai template:

```powershell
.\.venv\Scripts\python.exe -m artifact.src.pilot.p0 sample --output real_p0.json
.\.venv\Scripts\python.exe -m artifact.src.pilot.p0_adapter sample --output adapter_config.json
```

Chỉnh `real_p0.json` để thay placeholder bằng task thật. Chỉnh `adapter_config.json` để chỉ đến:

- `artifacts_root` nằm ngoài repository nguồn;
- `driver_command`, là chương trình driver của nhóm;
- setup, biến môi trường và `protected_paths` cho từng `environment_id`.

Driver nhận JSON qua stdin và phải trả đúng một JSON patch-only qua stdout:

```json
{
  "status": "completed",
  "edits": [{"path": "src/calc.py", "content": "..."}],
  "tokens_used": 500,
  "tool_calls": 3
}
```

Driver tự chọn model/prompt/seed và đo token usage. Chỉ adapter áp patch vào snapshot; driver không nhận đường dẫn source workspace.

### Dùng Ollama local

Cài model trước bằng `ollama pull qwen2.5-coder:7b`, sau đó đặt `driver_command` trong
`adapter_config.json` (dùng đường dẫn tuyệt đối trên máy chạy):

```json
{
  "driver_command": [
    "python",
    "A:/workspace/pact-multiagent/artifact/src/pilot/ollama_driver.py",
    "--temperature", "0.2",
    "--num-ctx", "32768"
  ]
}
```

Driver gọi `http://127.0.0.1:11434/api/generate` mặc định. Model lấy từ
`agent.model`, seed lấy từ từng run, và tổng `prompt_eval_count + eval_count`
được báo thành `tokens_used`. Driver gửi mọi file text do adapter cung cấp; adapter
phải giữ tập đó giống nhau giữa các footprint. `--max-prompt-bytes` từ chối prompt
quá lớn thay vì âm thầm cắt context. Ollama sinh search/replace hunk nhỏ; driver
kiểm tra hunk khớp duy nhất rồi materialize thành full-file edit cho adapter.
`tool_calls=0` vì driver thực hiện đúng một lượt sinh và không có vòng lặp tool-use.

### Dùng Codex CLI với quota ChatGPT

Đăng nhập bằng ChatGPT, không dùng API key:

```powershell
python artifact/src/pilot/codex_driver.py --login
python artifact/src/pilot/codex_driver.py --check
```

Hai lệnh này tự tìm `codex.exe` trong `PATH` hoặc thư mục cài đặt có version của
Codex Desktop trên Windows.

Đặt `agent.model` thành `gpt-5.6-luna`, rồi trỏ `driver_command` đến driver:

```json
{
  "driver_command": [
    "python",
    "A:/workspace/pact-multiagent/artifact/src/pilot/codex_driver.py",
    "--reasoning-effort", "medium",
    "--max-prompt-bytes", "100000"
  ]
}
```

Driver yêu cầu `codex login status` xác nhận đăng nhập bằng ChatGPT và loại
`OPENAI_API_KEY` khỏi tiến trình con. Vì vậy lượt chạy dùng hạn mức/credit của
gói ChatGPT, không âm thầm chuyển sang hóa đơn API. Nó chạy `codex exec` ở chế
độ read-only, ephemeral và schema-constrained; adapter vẫn là thành phần duy
nhất áp patch và chạy test trong Docker.

Codex CLI hiện không có tham số sampling seed. Driver đưa seed P0 vào prompt như
một nhãn ghép cặp ổn định, nhưng provider không đảm bảo tái lập bit-for-bit.
Token được lấy từ event `turn.completed`; nếu tổng input + output vượt
`budget.max_tokens`, driver trả `budget_exceeded` và bỏ patch.

## Validate và chạy thật

```powershell
.\.venv\Scripts\python.exe -m artifact.src.pilot.p0 validate --config real_p0.json
$env:P0_ADAPTER_CONFIG = (Resolve-Path .\adapter_config.json)
.\.venv\Scripts\python.exe -m artifact.src.pilot.p0 run --config real_p0.json --adapter artifact\src\pilot\p0_adapter.py --output results\p0.jsonl
.\.venv\Scripts\python.exe -m artifact.src.pilot.p0 summarize --input results\p0.jsonl --output results\p0_summary.json
```

Các lệnh trên dùng `p0_adapter.py`, nên chỉ áp dụng cho task `local_git` có `repo_path`, `base_commit` và hai test command.

## Chuẩn bị manifest từ SWE-smith

Tải hoặc export dataset về máy trước. Importer không tải dataset, không chạy container và không gọi agent.

```powershell
.\.venv\Scripts\python.exe -m artifact.src.pilot.swe_smith inspect `
  --input SWE-smith.parquet --dataset-revision <revision> --split train

.\.venv\Scripts\python.exe -m artifact.src.pilot.swe_smith build-config `
  --input SWE-smith.parquet --footprints footprints.json --template study.json `
  --dataset-revision <revision> --split train --output p0_swe_smith.json
```

`study.json` chứa các field P0 chung: `schema_version`, `study_id`, `data_kind`, `agent`, `budget`, `seeds`. `footprints.json` là map từ `instance_id` sang `reference_footprint_id` và ít nhất hai candidate footprint. Importer chỉ ghi `bug_patch_paths`, không ghi nội dung patch tạo bug.

`p0_adapter.py` từ chối manifest SWE-smith; dùng `swe_smith_adapter.py` cho loại
task này. Tạo config adapter mẫu:

```powershell
.\.venv\Scripts\python.exe -m artifact.src.pilot.swe_smith_adapter sample `
  --output swe_smith_adapter_config.json
```

Trong config adapter:

- `dataset_path` trỏ đến đúng shard Parquet;
- `dataset_sha256` là SHA-256 chữ thường của file; cùng digest phải được dùng làm
  `dataset_revision` trong manifest;
- `repositories[repo].test_command` trỏ đến test runner trong image;
- `repositories[repo].test_failure_exit_codes` liệt kê các exit code do test
  runner trả về sau khi thực sự chạy; với pytest dùng `1..5` để collection hoặc
  syntax error do candidate patch vẫn được tính là task failure;
- `context_paths[instance_id]` là read context đăng ký trước và phải chứa hợp của
  mọi `allowed_write_paths` trong ladder;
- `driver_command` trỏ đến `ollama_driver.py` hoặc `codex_driver.py` cùng tham số provider cố định.
- `max_repair_attempts` giới hạn số lần adapter gọi lại driver khi
  `FAIL_TO_PASS` còn fail. Token và thời gian của mọi attempt dùng chung budget
  của run.

Chạy SWE-smith P0:

```powershell
$env:P0_ADAPTER_CONFIG = (Resolve-Path .\swe_smith_adapter_config.json)
.\.venv\Scripts\python.exe -m artifact.src.pilot.p0 run `
  --config p0_swe_smith.json `
  --adapter artifact\src\pilot\swe_smith_adapter.py `
  --adapter-timeout 1800 `
  --output results\p0_swe_smith.jsonl
```

Mỗi SWE-smith run xác minh checksum/row, tạo container không mạng, checkout
commit `Bug Patch`, xác nhận FAIL_TO_PASS đang fail và PASS_TO_PASS đang pass,
rồi gọi driver. Adapter công khai tên hai nhóm test trong prompt. Nếu
`FAIL_TO_PASS` còn fail, adapter có thể gọi driver lại trên trạng thái file sau
lần sửa trước; chỉ tên test và trạng thái fail được gửi, còn stdout/stderr chi
tiết vẫn nằm cục bộ trong artifact. Cuối cùng adapter chạy PASS_TO_PASS độc lập.
`full_suite_passed` trong observation SWE-smith biểu diễn nhóm regression
`PASS_TO_PASS`.

Nếu Ollama trả về một edit plan hoàn chỉnh nhưng hunk không áp dụng được, driver
chuyển nó thành no-op có ghi chẩn đoán. Adapter vẫn chạy test trên checkout không
đổi và ghi một task failure hợp lệ. Lỗi kết nối Ollama, Docker, timeout hạ tầng và
test process không khởi động được vẫn là invalid/infrastructure run.

Runner mặc định dừng ngay sau observation invalid đầu tiên, chẳng hạn Docker
daemon tắt hoặc driver chưa đăng nhập. Điều này tránh lặp cùng lỗi cho toàn bộ
ma trận. Sau khi sửa nguyên nhân, dùng một output mới. Chỉ thêm
`--continue-on-invalid` khi chủ động cần thu thập mọi invalid run để chẩn đoán.

Mỗi local-Git run sẽ:

1. Tạo Git snapshot mới tại `base_commit`.
2. Chạy baseline task test để xác nhận task chưa được giải.
3. Gọi driver để nhận patch proposal.
4. Từ chối patch ngoài allowlist hoặc sửa test/evaluation file.
5. Chạy task test và full suite trong hai bản copy độc lập.
6. Ghi result JSONL cùng patch, log và test report vào artifact directory.

## Đọc kết quả

Một observation có `status`, `actual_write_paths`, hai kết quả test, token/tool usage và đường dẫn artifact. `p0.py` đánh giá thành:

| Trạng thái | Ý nghĩa |
|---|---|
| `success` hợp lệ | Patch nằm trong footprint và cả task test/full suite đều pass. |
| Task failure hợp lệ | Patch đúng footprint nhưng test fail, hoặc agent timeout sau khi footprint compliance đã biết. |
| Invalid/infrastructure | Lỗi setup, test launch, output adapter sai, vượt budget hoặc footprint violation. Các run này bị loại khỏi success rate và được đếm riêng. |

`summarize` chỉ ghép so sánh các run cùng `task_id` và `seed`. Mỗi task phải dùng một ladder write-footprint lồng nhau, ví dụ `F1 ⊂ F2 ⊂ F3`; như vậy thay đổi giữa các điều kiện là độ rộng write scope, không phải một tập file khác. Summary báo cả `allocated_file_count` (số file được phép sửa) và `realized_file_count_*` (số file agent thực sự sửa trong các run hợp lệ). Với từng cặp scope nhỏ/lớn, nó báo số seed chỉ thành công ở scope lớn và chênh lệch success paired. Đây là bằng chứng để review Assumption 3.1: nếu scope lớn thường xuyên tạo thêm success, phải `rescope` trước E1. Code không tự gắn nhãn pass/fail.

## Type contract

Không dùng `Any` cho logic P0. Dữ liệu JSON ở ranh giới nhận dưới dạng `object`, được validate, rồi chuyển sang `TypedDict` trong `p0_types.py`, ví dụ `Task`, `Footprint`, `RunRequest`, `Observation`, `AdapterConfig` và `DriverResponse`.

Điều này giữ JSON protocol không đổi nhưng giúp IDE và reviewer thấy chính xác field bắt buộc của từng object.

## Kiểm tra

```powershell
.\.venv\Scripts\python.exe -B -m unittest discover -s artifact\tests -v
```

## Giới hạn an toàn và khoa học

- Adapter là patch-only bridge, không phải OS sandbox. Driver, setup command và test repository phải đáng tin; source/agent không đáng tin phải chạy trong container hoặc VM bên ngoài.
- Giữ model, prompt version, budget, read/tool policy và seed set như nhau giữa các footprint.
- `--resume` chỉ dùng khi giữ nguyên config, runner, adapter và adapter config đã fingerprint.
- P0 không tự tính significance, power hay equivalence; nó chỉ cung cấp bằng chứng mô tả để quyết định phạm vi E1.

Xem [DESIGN.md](DESIGN.md) để biết contract và luồng đầy đủ.
