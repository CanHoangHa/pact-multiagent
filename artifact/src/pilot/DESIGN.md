# Pilot P0 đã hiện thực

## 1. P0 dùng để làm gì?

P0 là bước thử nghiệm nhỏ chạy **trước E1**. Mỗi lần chạy được xác định bởi bộ ba:

```text
task × write-footprint × seed
```

- **Task**: một lỗi hoặc yêu cầu sửa cụ thể trong một repository, tại đúng một commit.
- **Write-footprint**: danh sách chính xác các file agent được phép tạo, sửa hoặc xoá.
- **Seed**: hạt ngẫu nhiên/model seed để lặp lại cùng điều kiện nhiều lần.

Mục đích là kiểm tra giả định cần thiết cho benchmark: khi chỉ đổi vùng file được phép ghi, task có vẫn giải được với tỉ lệ thành công gần tương đương hay không. Nếu một footprint nhỏ làm task bất khả thi, các kết quả E1 so sánh nó với footprint lớn sẽ bị nhiễu bởi độ khó khác nhau, không còn chỉ đo phối hợp.

P0 **không** chứng minh PACT tốt hơn baseline, không tự đưa ra kết luận “pass/fail”, và không thay cho thí nghiệm E1.

## 2. Những file đã hiện thực

| File | Vai trò |
|---|---|
| `p0.py` | Lập kế hoạch các run, gọi adapter, kiểm tra observation, ghi JSONL và tóm tắt kết quả. Chỉ dùng Python standard library. |
| `adapters/interface.py` | Interface chung `ExecutionAdapter` cho các backend thực thi. |
| `adapters/local_git.py` | Implementation tạo snapshot Git cô lập, kiểm tra patch, chạy test và trả observation. |
| `adapters/swe_smith.py` | Implementation tái tạo và đánh giá task SWE-smith bằng Docker. |
| `drivers/interface.py` | Interface chung `Driver` cho các model provider. |
| `drivers/protocol.py` | JSON/patch protocol dùng chung, không phụ thuộc Codex hay Ollama. |
| `drivers/codex.py`, `drivers/ollama.py` | Hai implementation model provider độc lập. |
| `common/validation.py`, `common/process_runner.py`, `common/edits.py` | Validation, subprocess và edit policy dùng chung giữa adapter. |
| `p0_types.py` | Các `TypedDict` mô tả contract JSON: cấu hình, task, footprint, request, observation, record kết quả, cấu hình adapter và driver patch. |
| `artifact/tests/pilot/test_p0.py` | Kiểm tra schema, resume, assessment và luồng mock của `p0.py`. |
| `artifact/tests/pilot/test_p0_adapter.py` | Kiểm tra adapter với repository Git mẫu, allowlist và hai tầng test. |

`p0.py` là bộ điều phối và kiểm tra báo cáo. Nó không phải sandbox, không gọi LLM trực tiếp và không tự tạo agent. Adapter là lớp thực thi patch; driver thực tế được khai báo trong cấu hình adapter. Bốn file entry point cũ ở thư mục `pilot/` được giữ làm wrapper tương thích, còn code mới dùng trực tiếp các package `adapters/`, `drivers/` và `common/`.

### Type trong code được dùng như thế nào?

`p0_types.py` giúp reviewer thấy cấu trúc của từng object mà không cần dò toàn bộ code. Ví dụ `Task` chứa hai lệnh test và các `Footprint`; `Observation` luôn chứa status, path agent đã ghi, hai kết quả test, token/tool usage và artifact paths.

Tại ranh giới JSON (`config` đọc từ file, request qua stdin, response từ driver), hàm nhận `object` vì dữ liệu bên ngoài chưa đáng tin. Sau khi kiểm tra schema, hàm trả về `P0Config`, `RunRequest`, `Observation` hoặc `DriverResponse` có type cụ thể. Vì vậy `dict[str, Any]` không lan sang phần logic chính, còn schema JSON và CLI vẫn giữ nguyên.

## 3. Dữ liệu cần nhận từ các thành viên khác

Mỗi task cần đủ các thông tin sau.

| Trường | Ai nên cung cấp | Ý nghĩa |
|---|---|---|
| `task_id`, `repo_id` | thành viên làm dữ liệu | Mã định danh ổn định của task và repository. |
| `repo_path`, `base_commit` | thành viên làm dữ liệu | Đường dẫn repository nguồn và commit Git bất biến để mọi run bắt đầu cùng trạng thái. |
| `environment_id` | thành viên làm dữ liệu/hạ tầng | Môi trường chạy, ví dụ phiên bản Python và lệnh setup đã chốt. |
| `prompt` | người thiết kế task | Đề bài agent nhận được. |
| `task_test_command` | người thiết kế task | Test trực tiếp kiểm tra yêu cầu của task. Test này phải thất bại ở `base_commit` trước khi agent sửa. |
| `full_test_command` | người thiết kế task | Full regression suite, chạy độc lập sau task test. |
| các `footprints` | thành viên thiết kế task + thành viên phối hợp | Ít nhất hai danh sách file được ghi và lý do chọn chúng. |
| model, prompt version, seed, budget | nhóm thực nghiệm | Điều kiện chạy phải giữ nhất quán giữa các footprint. |

Repository dùng cho P0 thực phải là **held-out repository**. Không dùng repository đã được dùng để thiết kế thuật toán hoặc tinh chỉnh prompt.

## 4. Cấu hình P0

Lệnh sau tạo mẫu đúng schema:

```powershell
.\.venv\Scripts\python.exe -m artifact.src.pilot.p0 sample --output p0_config.json
```

Cấu hình gồm một `agent`, một `budget`, danh sách `seeds` và danh sách `tasks`. Ví dụ rút gọn:

```json
{
  "schema_version": 1,
  "study_id": "p0_real_v1",
  "data_kind": "real",
  "agent": {"name": "chosen-agent", "model": "model-id", "prompt_version": "v1"},
  "budget": {"timeout_seconds": 600, "max_tokens": 8000},
  "seeds": [11, 22, 33, 44, 55, 66],
  "tasks": [{
    "task_id": "T01",
    "repo_id": "heldout_repo_a",
    "repo_path": "D:/data/heldout_repo_a",
    "base_commit": "<git-commit-sha>",
    "environment_id": "python-3.10",
    "prompt": "Sửa hành vi ...",
    "task_test_command": ["python", "-m", "pytest", "tests/test_task.py"],
    "full_test_command": ["python", "-m", "pytest", "tests"],
    "reference_footprint_id": "F2",
    "footprints": [
      {"footprint_id": "F1", "allowed_write_paths": ["src/calc.py"], "rationale": "phạm vi hẹp"},
      {"footprint_id": "F2", "allowed_write_paths": ["src/calc.py", "src/helpers.py"], "rationale": "phạm vi tham chiếu"}
    ]
  }]
}
```

`allowed_write_paths` là allowlist tuyệt đối. Adapter từ chối patch sửa file ngoài danh sách, file test/evaluation được bảo vệ, đường dẫn `..`, symlink, Git metadata và các path không an toàn trên Windows.

## 5. Luồng một run thực

```mermaid
flowchart LR
  A[Config: task × footprint × seed] --> B[p0.py tạo request JSON]
  B --> C[ExecutionAdapter]
  C --> D[Git snapshot mới tại base_commit]
  D --> E[Baseline task test: phải fail]
  E --> F[Driver agent đề xuất patch]
  F --> G[Adapter kiểm tra allowlist và áp patch]
  G --> H[Task test ở bản copy 1]
  G --> I[Full suite ở bản copy 2]
  H --> J[Observation JSON]
  I --> J
  J --> K[p0.py assessment và JSONL]
```

Chi tiết thực thi:

1. `p0.py` tạo một request gồm `run_id`, `seed`, `task`, `footprint`, `agent`, `budget`, `data_kind`.
2. Adapter tạo snapshot Git mới đúng tại `base_commit`; repository nguồn không bị reset hay sửa.
3. Adapter chạy task test ở baseline. Baseline phải fail để xác nhận task thực sự chưa được giải ở commit đó. Cần mở report để chắc đây là fail assertion của task, không phải thiếu dependency/import.
4. Adapter gửi driver agent nội dung task, seed, budget, allowlist và nội dung mã nguồn. Driver trả về một JSON patch-only gồm các `edits`.
5. Adapter kiểm tra mọi edit và chỉ áp các edit hợp lệ. Nó theo dõi các path thực sự thay đổi, bao gồm tạo/sửa/xoá file.
6. Adapter tạo **hai bản copy độc lập**: một bản chạy task test, bản còn lại chạy full suite. Vì vậy full suite vẫn chạy ngay cả khi task test fail.
7. Adapter trả về đúng một observation JSON; log, patch và test report được lưu trong thư mục artifacts.
8. `p0.py` đánh giá observation, rồi append một record vào file kết quả JSONL.

Driver phải tự chọn model/prompt/seed và tự đo tổng token đã dùng. Adapter giới hạn wall-clock time, kiểm tra token được báo cáo không vượt ngân sách, và dọn các process con khi timeout; nó không thể tự biết chi phí token thật của API provider.

## 6. Observation và cách P0 phân loại run

Adapter trả về dạng sau:

```json
{
  "status": "completed",
  "actual_write_paths": ["src/calc.py"],
  "task_test_passed": true,
  "full_suite_passed": true,
  "tokens_used": 500,
  "tool_calls": 3,
  "artifacts": {
    "patch_path": "...",
    "log_path": "...",
    "test_report_path": "..."
  },
  "error": null
}
```

| Tình huống | P0 xử lý |
|---|---|
| `completed`, cả task test và full suite pass, patch đúng footprint | `success` hợp lệ. |
| `completed`, một trong hai test fail, patch đúng footprint | task failure hợp lệ. |
| Model trả edit plan không áp dụng được | chạy như no-op và tính task failure hợp lệ. |
| Candidate patch làm pytest collection/syntax fail | task failure hợp lệ nếu exit code đã đăng ký. |
| `timeout`, footprint đã biết là hợp lệ | task failure hợp lệ. |
| Sửa ngoài footprint, vượt token, observation sai schema | invalid run, loại khỏi tỉ lệ và đếm riêng. |
| Lỗi snapshot/setup/test launch hoặc hết `--adapter-timeout` | infrastructure/invalid run, loại khỏi tỉ lệ và đếm riêng. |

Tách invalid run ra khỏi task failure là cần thiết: nếu máy lỗi hoặc adapter không khởi động được, không thể kết luận agent thất bại giải task.

## 7. Cách chạy

### Kiểm tra luồng dữ liệu bằng demo

```powershell
.\.venv\Scripts\python.exe -m artifact.src.pilot.p0 run --demo --mock --output p0_demo.jsonl
.\.venv\Scripts\python.exe -m artifact.src.pilot.p0 summarize --input p0_demo.jsonl
```

Demo chỉ tạo observation tổng hợp. Nó không mở repository, không chạy test và không gọi agent. Kết quả demo chỉ xác minh plumbing, không phải số liệu nghiên cứu.

### Kiểm tra cấu hình trước khi chạy thật

```powershell
.\.venv\Scripts\python.exe -m artifact.src.pilot.p0 validate --config real_p0.json
.\.venv\Scripts\python.exe -m artifact.src.pilot.adapters.local_git sample --output adapter_config.json
```

`adapter_config.json` khai báo `artifacts_root`, `driver_command`, Git command và mapping của từng `environment_id` sang setup command, environment variables và `protected_paths`.

Repository có sẵn `drivers/ollama.py` cho Ollama local. Driver nhận model và seed từ request P0, gọi API generate một lần với structured JSON, rồi trả danh sách edit đầy đủ cho adapter. Nó không phải agent tool-loop: model không tự mở file, chạy test hay sửa workspace; adapter vẫn là thành phần duy nhất áp patch và chạy evaluation. Vì vậy driver này phù hợp với P0 local nhỏ, còn thí nghiệm bằng SWE-agent/OpenHands cần driver hoặc native adapter tương ứng.

`drivers/codex.py` cung cấp cùng patch protocol qua `codex exec` và bắt buộc
ChatGPT authentication để tránh API-key billing. Driver chạy read-only,
ephemeral, dùng JSON Schema và lấy token usage từ JSONL event stream. Codex CLI
không cung cấp sampling seed, nên seed chỉ được đưa vào prompt như nhãn blocking;
đây là giới hạn tái lập phải ghi cùng kết quả P0.

Với SWE-smith, `max_repair_attempts` là một tham số protocol phải được đăng ký
trước và giữ cố định giữa mọi footprint. Study Stackprinter chính thức đặt giá
trị này bằng `1`: mỗi task-footprint-seed chỉ gọi driver và sinh patch một lần.
Adapter vẫn hỗ trợ giá trị lớn hơn cho một ablation riêng; kết quả đó không được
trộn với one-shot P0. Patch luôn phải qua kiểm tra footprint, FAIL_TO_PASS và
PASS_TO_PASS độc lập.

### Chạy thật

```powershell
$env:P0_ADAPTER_CONFIG = (Resolve-Path .\adapter_config.json)
.\.venv\Scripts\python.exe -m artifact.src.pilot.p0 run --config real_p0.json --adapter artifact\src\pilot\adapters\local_git.py --output results\p0.jsonl
.\.venv\Scripts\python.exe -m artifact.src.pilot.p0 summarize --input results\p0.jsonl --output results\p0_summary.json
```

Thêm `--resume` chỉ khi muốn tiếp tục journal cũ. P0 chỉ bỏ qua run đã tồn tại nếu fingerprint của config, code `p0.py`, adapter và cấu hình adapter khớp với record cũ.

`budget.timeout_seconds` giới hạn thời gian agent của run. `--adapter-timeout` là
deadline hạ tầng rộng hơn, gồm snapshot, baseline, lần chạy FAIL_TO_PASS và
PASS_TO_PASS cuối; cần đặt lớn hơn tổng deadline của các bước đó.

## 8. Đọc kết quả và quyết định sau P0

`summarize` báo số run hợp lệ/invalid theo task và footprint, tỉ lệ thành công, timeout/failure, số file được cấp quyền sửa và số file thực tế agent sửa. Footprint của từng task phải tạo thành ladder lồng nhau theo kích thước; nếu không, khác biệt giữa hai điều kiện bị lẫn với khác biệt về loại file. So sánh chỉ ghép các run có cùng `task_id` và `seed`, rồi báo số seed chỉ thành công ở scope lớn, số seed chỉ thành công ở scope nhỏ và chênh lệch paired. Nếu scope lớn thường xuyên tạo thêm success, đó là bằng chứng chống lại Assumption 3.1 và cần `rescope` trước E1.

P0 scaffold hiện không tính p-value, power, equivalence và không tự gắn nhãn pass/fail. Nhóm cần đọc summary cùng patch/log/test report rồi ghi một quyết định review:

- `supported`: những footprint dự kiến đưa vào E1 đủ khả thi trong phạm vi P0 đã kiểm tra.
- `rescoped`: bỏ, nới hoặc thiết kế lại footprint/task không khả thi; sau đó chạy P0 lại cho phạm vi mới.

Chỉ sau khi quyết định này được ghi lại mới chạy benchmark E1 bằng `run_all_cells.py`. P0 không thay thế phân tích thống kê của E1; các metric E1 được xử lý trong `stats.py`.

## 9. Giới hạn cần biết khi chạy production

- `adapters/local_git.py` là patch-only bridge, không phải sandbox hệ điều hành. Agent/repository không tin cậy phải được chạy trong container hoặc VM bên ngoài với network và quyền phù hợp.
- Không có LLM driver hay credential được nhúng trong repository này. Nhóm phải cung cấp driver thật và giữ driver đó nhất quán giữa các footprint.
- Thử nghiệm thật phải dùng held-out repository, commit bất biến, cùng policy đọc/tool, cùng model/prompt/budget và cùng seed set giữa các footprint.
- Artifact được giữ lại để audit; code không tự xoá recursive các thư mục artifact.
