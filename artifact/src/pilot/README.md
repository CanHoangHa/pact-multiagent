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
| `adapters/interface.py` | Interface chung: mọi execution adapter phải có `execute(request) -> Observation`. |
| `adapters/local_git.py` | Tạo Git snapshot cô lập, gọi driver, kiểm tra write-footprint và chạy test. |
| `adapters/swe_smith.py` | Tái tạo SWE-smith instance trong Docker, gọi driver và chạy hai nhóm test độc lập. |
| `drivers/interface.py` | Interface chung: mọi model driver phải có `generate(input) -> DriverResponse`. |
| `drivers/protocol.py` | Validate JSON, tạo prompt và đổi search/replace plan thành full-file edits. |
| `drivers/ollama.py` | Implementation gọi Ollama local. |
| `drivers/codex.py` | Implementation gọi Codex CLI bằng ChatGPT login. |
| `common/validation.py` | Validation/error dùng chung cho các adapter. |
| `common/process_runner.py` | Chạy subprocess có timeout và dọn process tree. |
| `common/edits.py` | Kiểm tra, áp edit và tạo patch audit dùng chung. |
| `p0_types.py` | Type contract dùng chung giữa runner, adapter và driver. |
| `swe_smith.py` | Đọc export SWE-smith cục bộ, giữ metadata cần thiết và tạo P0 config không chứa patch tạo bug. |
| `DESIGN.md` | Tài liệu chi tiết về flow, dữ liệu đầu vào và cách diễn giải kết quả. |

Mọi lệnh và config trỏ thẳng vào `adapters/` hoặc `drivers/`. Codex không phụ
thuộc Ollama và SWE-smith không phụ thuộc local-Git; mỗi implementation chỉ dùng
interface, protocol và utility chung.

Config có thể tái lập được lưu riêng khỏi source code và data tải về:

```text
artifact/configs/pilot/
├── held_out_repositories.json
├── studies/
│   ├── heldout_codex_smoke_3repo_3task_3footprint_2seed.json
│   ├── iniconfig_codex_smoke_1task_3footprint_2seed.json
│   ├── stackprinter_codex_1task_3footprint_6seed.json
│   ├── stackprinter_codex_5task_3footprint_6seed.json
│   └── stackprinter_ollama_smoke.json
└── adapters/
    ├── heldout_swe_smith_codex.json
    ├── iniconfig_swe_smith_codex.json
    └── stackprinter_swe_smith_codex.json
```

`studies/` mô tả task, footprint, seed, model và budget. `adapters/` mô tả
dataset, Docker, read context, test command và driver. Dataset Parquet vẫn nằm
trong `data/`, còn output và artifact nằm trong `results/`; hai thư mục này
không được commit.

## Cài môi trường

Từ thư mục gốc dự án:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install pyarrow
```

`p0.py` và `adapters/local_git.py` chỉ dùng Python standard library. Importer và adapter
SWE-smith cần `pyarrow` để đọc Parquet; chạy thật còn cần Docker và một driver
model, hiện hỗ trợ Codex CLI hoặc Ollama.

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
.\.venv\Scripts\python.exe -m artifact.src.pilot.adapters.local_git sample --output adapter_config.json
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
    "A:/workspace/pact-multiagent/artifact/src/pilot/drivers/ollama.py",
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
python artifact/src/pilot/drivers/codex.py --login
python artifact/src/pilot/drivers/codex.py --check
```

Hai lệnh này tự tìm `codex.exe` trong `PATH` hoặc thư mục cài đặt có version của
Codex Desktop trên Windows.

Đặt `agent.model` thành `gpt-5.6-luna`, rồi trỏ `driver_command` đến driver:

```json
{
  "driver_command": [
    "python",
    "A:/workspace/pact-multiagent/artifact/src/pilot/drivers/codex.py",
    "--reasoning-effort", "medium",
    "--max-prompt-bytes", "100000"
  ]
}
```

Trong adapter config được commit, script driver có thể là path tương đối so với
thư mục chứa config. Adapter sẽ chuẩn hóa path này trước khi tạo run, ví dụ:

```json
{
  "driver_command": [
    "python",
    "../../../src/pilot/drivers/codex.py",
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
.\.venv\Scripts\python.exe -m artifact.src.pilot.p0 run --config real_p0.json --adapter artifact\src\pilot\adapters\local_git.py --output results\p0.jsonl
.\.venv\Scripts\python.exe -m artifact.src.pilot.p0 summarize --input results\p0.jsonl --output results\p0_summary.json
```

Các lệnh trên dùng `adapters/local_git.py`, nên chỉ áp dụng cho task `local_git` có `repo_path`, `base_commit` và hai test command.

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

`adapters/local_git.py` từ chối manifest SWE-smith; dùng `adapters/swe_smith.py` cho loại
task này. Tạo config adapter mẫu:

```powershell
.\.venv\Scripts\python.exe -m artifact.src.pilot.adapters.swe_smith sample `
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
- `driver_command` trỏ đến `drivers/ollama.py` hoặc `drivers/codex.py` cùng tham số provider cố định.
- `max_repair_attempts` là số lần model được đề xuất patch trong một run. Attempt
  sau nhận source đã sửa và phần đuôi output FAIL_TO_PASS của attempt trước.
  Study Stackprinter được khóa ở `1`; smoke study ba repository được khóa ở `2`.
  Thay đổi giá trị này tạo ra một protocol khác và phải dùng output mới.

## Chạy lại study Stackprinter có sẵn

Study mở rộng dùng năm SWE-smith task trong cùng repository, ba footprint cho
mỗi task và sáu seed, tổng cộng 90 run. Config một task/18 run vẫn được giữ để
tái lập kết quả thử trước. Từ thư mục gốc repository, đặt dataset đúng vị trí:

```text
data/swe-smith-py/train-00000-of-00011.parquet
```

Nếu chưa có file, tải đúng shard bằng PowerShell:

```powershell
New-Item -ItemType Directory -Force .\data\swe-smith-py | Out-Null
curl.exe -L "https://huggingface.co/datasets/SWE-bench/SWE-smith-py/resolve/main/data/train-00000-of-00011.parquet?download=true" `
  -o .\data\swe-smith-py\train-00000-of-00011.parquet
```

File phải có SHA-256:

```text
302a383bb9229c42063ff2364b2ea637e9e7a20d82e0d566614d3aba9234833d
```

Kiểm tra checksum bằng PowerShell:

```powershell
(Get-FileHash .\data\swe-smith-py\train-00000-of-00011.parquet -Algorithm SHA256).Hash.ToLower()
```

Chuẩn bị Docker image và kiểm tra đăng nhập Codex:

```powershell
docker pull swebench/swesmith.x86_64.cknd_1776_stackprinter.219fcc52
.\.venv\Scripts\python.exe artifact\src\pilot\drivers\codex.py --check
```

Validate để xác nhận config tạo đúng 90 run:

```powershell
.\.venv\Scripts\python.exe -m artifact.src.pilot.p0 validate `
  --config artifact\configs\pilot\studies\stackprinter_codex_5task_3footprint_6seed.json
```

Chạy bằng PowerShell:

```powershell
$env:P0_ADAPTER_CONFIG = (Resolve-Path `
  .\artifact\configs\pilot\adapters\stackprinter_swe_smith_codex.json)

.\.venv\Scripts\python.exe -m artifact.src.pilot.p0 run `
  --config artifact\configs\pilot\studies\stackprinter_codex_5task_3footprint_6seed.json `
  --adapter artifact\src\pilot\adapters\swe_smith.py `
  --adapter-timeout 1200 `
  --output results\stackprinter_codex_5task_one_attempt.jsonl
```

Chạy bằng `cmd.exe`:

```bat
set P0_ADAPTER_CONFIG=%CD%\artifact\configs\pilot\adapters\stackprinter_swe_smith_codex.json

python -m artifact.src.pilot.p0 run ^
  --config artifact\configs\pilot\studies\stackprinter_codex_5task_3footprint_6seed.json ^
  --adapter artifact\src\pilot\adapters\swe_smith.py ^
  --adapter-timeout 1200 ^
  --output results\stackprinter_codex_5task_one_attempt.jsonl
```

Mỗi study mới nên dùng một output mới. Nếu tiến trình bị ngắt và code/config
không đổi, thêm `--resume` vào lệnh `run`. Sau khi đủ 90 run, tạo summary:

```powershell
.\.venv\Scripts\python.exe -m artifact.src.pilot.p0 summarize `
  --input results\stackprinter_codex_5task_one_attempt.jsonl `
  --output results\stackprinter_codex_5task_one_attempt_summary.json
```

## Chạy smoke study trên ba repository held-out

Study này khóa ba task thuộc Tenacity, PDFMiner và OAuthlib, ba footprint lồng
nhau, hai seed và hai repair attempt tối đa, tổng cộng 18 run. Danh sách repository đã đăng ký nằm trong
`artifact/configs/pilot/held_out_repositories.json`; không dùng ba repository
này để tinh chỉnh prompt hoặc footprint sau khi đã có kết quả hợp lệ.

Chuẩn bị ba image:

```bat
docker pull swebench/swesmith.x86_64.jd_1776_tenacity.0d40e76f
docker pull swebench/swesmith.x86_64.pdfminer_1776_pdfminer.six.1a8bd2f7
docker pull swebench/swesmith.x86_64.oauthlib_1776_oauthlib.1fd52536
```

Validate và chạy từ `cmd.exe`:

```bat
python -m artifact.src.pilot.p0 validate ^
  --config artifact\configs\pilot\studies\heldout_codex_smoke_3repo_3task_3footprint_2seed.json

set P0_ADAPTER_CONFIG=%CD%\artifact\configs\pilot\adapters\heldout_swe_smith_codex.json

python -m artifact.src.pilot.p0 run ^
  --config artifact\configs\pilot\studies\heldout_codex_smoke_3repo_3task_3footprint_2seed.json ^
  --adapter artifact\src\pilot\adapters\swe_smith.py ^
  --adapter-timeout 1800 ^
  --output results\heldout_3repo_smoke_two_attempt_v3.jsonl
```

Không resume các file `heldout_3repo_smoke_one_attempt*.jsonl`: chúng thuộc
protocol một attempt hoặc chứa run lỗi của task cũ. Khi đủ 18 run, tạo summary mới:

```bat
python -m artifact.src.pilot.p0 summarize ^
  --input results\heldout_3repo_smoke_two_attempt_v3.jsonl ^
  --output results\heldout_3repo_smoke_two_attempt_v3_summary.json
```

### Sequence diagram của một lượt chạy Pilot P0

```mermaid
sequenceDiagram
    participant U as Người chạy
    participant P as p0.py
    participant A as SWE-smith adapter
    participant D as Docker
    participant C as Codex/Ollama driver
    participant J as JSONL results

    U->>P: Chạy p0 run
    P->>P: Validate config và tạo run plan
    loop Mỗi task × footprint × seed
        P->>A: RunRequest JSON qua stdin
        A->>A: Kiểm tra adapter config, dataset row và checksum
        A->>D: Snapshot commit Bug Patch
        D-->>A: Source files trong context đã đăng ký
        A->>D: Chạy baseline FAIL_TO_PASS và PASS_TO_PASS
        D-->>A: Xác nhận bug tái hiện và regression ban đầu pass
        A->>C: DriverInput gồm task, context, footprint và budget
        C-->>A: DriverResponse gồm structured file edits
        A->>A: Kiểm tra write-footprint, protected paths và budget
        A->>D: Áp patch trong container sạch và chạy FAIL_TO_PASS
        A->>D: Chạy PASS_TO_PASS độc lập
        A-->>P: Observation JSON qua stdout
        P->>P: Assess success, failure hoặc invalid
        P->>J: Append một ResultRecord và fsync
    end
    U->>P: Chạy p0 summarize
    P->>J: Đọc và validate các record
    P-->>U: Success rate và paired footprint comparison
```

Mỗi SWE-smith run xác minh checksum/row, tạo container không mạng, checkout
commit `Bug Patch`, xác nhận FAIL_TO_PASS đang fail và PASS_TO_PASS đang pass,
rồi gọi driver đúng một lần theo config đã đăng ký. Adapter công khai tên hai
nhóm test trong prompt nhưng giữ stdout/stderr chi tiết ở artifact cục bộ. Sau
khi đánh giá FAIL_TO_PASS, adapter chạy PASS_TO_PASS độc lập.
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
