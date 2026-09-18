# Đóng critical P0 trước pilot

* Thời điểm: 2026-09-17 đến 2026-09-18
* Nhánh: `fix/pre-pilot-p0`
* Base: `feature/fetch-data@98fbfb7cae8ef386d4481924a3a066d1f3ccb7de`
* Code HEAD đã kiểm tra: `012d4201b52e2d02be5e2b9e0af585a3cf802673`
* Trạng thái: **phần code trong phạm vi đã hoàn tất; chưa đạt formal code-ready, pilot-ready hoặc full-run-ready**
* Phạm vi thay đổi: 26 commit, 46 file, 4.406 dòng thêm và 402 dòng xóa

## 1. Kết luận điều hành

Năm workstream đã đóng các critical code gate được giao: runtime/ILP, môi trường và solver, package/preflight/Docker contract, reproduction, cùng statistical gate và complete-grid analysis. Mỗi workstream đều có review chéo; các finding P0/P1 được sửa và review lại trước khi tích hợp.

Candidate smoke N=4 đã chạy thực tế đủ 216/216 cell, gồm 6 primary methods × 6 seed slots × 6 repetitions. Trong đó ILP có 36 cell. Lần chạy `--resume` giữ nguyên byte của CSV và journal. Đây chỉ là engineering evidence trên candidate, không phải pilot result hay paper evidence.

Nhánh chưa được gọi là pilot-ready vì package operational hiện vẫn fail closed, Docker live preflight chưa chạy được, và full suite còn hai lỗi do artifact thuộc nhánh dữ liệu/manifest khác chưa có trong checkout. Không có dataset, frozen manifest, physical shard, runlist hoặc result artifact nào bị sửa để làm xanh gate.

## 2. Kết quả theo workstream

| Owner | Phần việc đã đóng | Commit tích hợp chính | Review cuối |
|---|---|---|---|
| Agent A — runtime | Truyền cell context khi dựng ILP; mang `method_registry_checksum` qua runtime, JSONL, evaluator CSV và resume; resume fail closed khi identity drift | `342e47e4`, `a91c8618`, `c29c95ec`, `e88598bf` | PASS sau khi bổ sung test production `run_slice --resume` |
| Agent B — package/preflight | Exact package closure; chống escape/symlink/duplicate; rehash toàn external index; recompute gate từ blinded summary; optional/required solver semantics; Docker contract hermetic Python 3.13 | `e4c1c728`, `07bc932a`, `e42dda21`, `2da7b71b`, `63e7a9f6`, `66753dae`, `756c7900`, `6b3809b7` | PASS; live Docker còn bị chặn bên ngoài |
| Agent C — reproduction | Pipeline CSV → summary → table → figures; gamma và input/output digest được ràng buộc; giữ blinded stop | `e2f0a07f` | PASS |
| Agent D — environment/solver | Pin data/solver dependencies và lockfile; HiGHS identity fail closed; process-group supervision; không báo cleanup success khi chưa chứng minh | `a675d278`, `b06a9e5a`, `0f7fe02b`, `53581414` | PASS trên Linux; Windows chỉ có contract/mock evidence |
| Agent E — protocol/gate/analysis | Freeze effective configs; tính power/MC từ blinded rows; provenance-bound gate; complete frozen grid; pilot/confirmatory không bypass runlist qua direct API | `9d564158`, `244ce1de`, `a531c449`, `b2642d55`, `0d11704a`, `012d4201` | PASS sau hai vòng E3, đóng toàn bộ 5 finding P1 |

Integration lead bổ sung plan/ruling và refresh non-result freeze-audit metadata ở `68856f4c`, `26d8e4be`, `79524e8d`. Không commit experiment output.

## 3. Các finding quan trọng đã được đóng

### Runtime và solver

- Production runner không còn dựng ILP thiếu protocol/cell context.
- HiGHS identity được ràng buộc với platform/distribution/module/binary contract và fail closed khi mismatch.
- Timeout/termination chỉ báo `process_gone=true` sau khi kiểm tra process tree.
- Resume hợp lệ không gọi lại solver; checksum registry drift bị từ chối.

### Package và launch preflight

- Package validator đối chiếu đúng inventory, byte count và SHA-256; từ chối file thừa/thiếu/sửa, duplicate, traversal và symlink.
- Confirmatory preflight không tin một JSON `PASS` có cấu trúc hợp lệ: nó đọc blinded-summary thật, kiểm checksum và chạy lại shared validator.
- Mọi row của external manifest index được containment-check và rehash, kể cả khi không truyền runlist.
- Optional solver không probe; `--require-solver` bắt buộc measured identity đúng contract.
- Docker context dùng allowlist, không copy payload lớn/generated data, dùng Python 3.13 và mặc định gọi `--require-solver`.

### Reproduction, analysis và gate

- Figure renderer chỉ dùng gamma đã nằm trong analysis summary; digest mismatch bị chặn.
- Decision-driving power và stochastic MC fraction được tính từ blinded evidence theo frozen config, không nhận float do operator nhập.
- Pilot/confirmatory analysis bắt buộc frozen runlist report và exact expected grid; thiếu/thừa cell, manifest, method, slot hoặc repetition đều fail.
- `allow_nonconfirmatory=True` chỉ còn tác dụng cho candidate/builder smoke; không bypass pilot/confirmatory.
- Pilot vẫn frozen ở 6 slot. Gate chỉ ghi recommendation 6/12 cho một confirmatory protocol freeze riêng sau pilot.

## 4. Bằng chứng kiểm tra cuối

| Kiểm tra | Kết quả | Diễn giải |
|---|---:|---|
| E3/gate/reproduction/coordination focused suite | 83 passed | Chạy trên HEAD sau cherry-pick E3 |
| Package/preflight/Docker focused suite | 27 passed, 1 skipped | Skip là Docker integration opt-in |
| Whole repository `make test` | 1.348 passed, 5 skipped, 2 failed | Hai lỗi đều là file ngoài nhánh bị thiếu, liệt kê ở mục 5 |
| `uv lock --check` | PASS | 44 package resolve thành công |
| `compileall` | PASS | `artifact/pact_artifact`, scripts và tests |
| `git diff --check` | PASS | Không có whitespace error |
| Docker Compose config | PASS | Cấu hình parse được với read-only mounts |
| Candidate N=4 primary smoke | 216/216 cell | 6 method × 6 slot × 6 repetition; 216 trace JSONL |
| Registry propagation trong smoke | PASS | 216 row, 0 checksum rỗng, đúng 1 registry checksum |
| Resume byte stability | PASS | CSV `8fa514c3...` và journal `a2ed3633...` không đổi sau resume |

Smoke output nằm ngoài repository tại `/tmp/pact-prepilot-smoke.2DFf5c`. Nó có `evidence_class=candidate` và không được dùng làm research result.

## 5. Blocker còn mở

### Bắt buộc trước khi formal code-ready

1. Thiếu `artifact/interaction_graph_v2/workload_revision_v2/episode_manifests_confirmatory_v3_20260916/confirmatory_freeze_report.json`. Đây là nguyên nhân failure của `test_protocol_freeze_audit.py`.
2. Thiếu `artifact/mergebench_v2/01_candidate_provenance/candidate_repository_index.parquet`. Đây là nguyên nhân failure của `test_selection.py`.

Hai file này thuộc phạm vi dataset/frozen-manifest bên ngoài nhánh; nhánh P0 không tạo fixture giả hoặc đổi test thành skip.

### Bắt buộc trước khi pilot-ready

1. Operational package vẫn bị validator từ chối vì bốn graph JSON mismatch:
   - `graph/cochange_graph_production_v3_dag_report.json`
   - `graph/g_release_manifest.json`
   - `graph/production/cochange_graph_production_report.json`
   - `graph/temporal_raw_dag/temporal_extraction_report.json`
2. Package còn có stale `pilot/pilot_report.json` byte-count mismatch. Không được rehash cho qua; data owner phải chỉ ra canonical bytes rồi integration lead mới build package mới dưới `/tmp`.
3. Docker live build/in-container preflight chưa có bằng chứng vì daemon trả `permission denied` ở `/var/run/docker.sock`; payload handoff cũng chưa hoàn tất. Static Docker tests và Compose config đã PASS.
4. Sau package handoff phải chạy lại clean `check_setup --require-solver`, whole suite và candidate smoke trong container.

### Bắt buộc trước khi full-run/confirmatory

1. Chạy registered pilot trên frozen pilot cohort.
2. Reproduce clean blinded outputs và tạo immutable pilot gate report.
3. Chỉ khi real pilot gate PASS mới freeze confirmatory choice 20/40 repositories và 6/12 seed slots.
4. Chạy confirmatory từ package/runlists đã freeze. Pilot/candidate/builder smoke không phải paper claim.

## 6. Readiness verdict

| Mức | Verdict | Lý do |
|---|---|---|
| Scoped P0 implementation | **PASS** | Năm workstream hoàn tất, review chéo PASS, focused suites và candidate smoke PASS |
| Formal code-ready theo Definition of Done | **BLOCKED** | Whole suite còn 2 failure do external artifact thiếu |
| Pilot-ready | **BLOCKED** | Package closure và live Docker preflight chưa PASS sau external handoff |
| Pilot gate passed | **NOT RUN** | Không có real frozen pilot evidence trong phạm vi nhánh |
| Full-run/confirmatory-ready | **BLOCKED** | Phụ thuộc real pilot gate PASS và confirmatory freeze mới |

## 7. Trình tự tiếp tục sau external handoff

1. Tích hợp đúng hai artifact đang thiếu và canonical graph/package sources, không relabel hoặc rehash mù.
2. Build một package mới dưới `/tmp`, chạy exact closure, rồi mới promote metadata cần thiết.
3. Chạy `uv sync --all-extras --locked`, `make test`, compileall và diff check.
4. Chạy Docker build không cache và integration preflight với payload read-only.
5. Chạy lại candidate 216-row smoke/resume trong clean container.
6. Nếu tất cả xanh, phát lệnh registered pilot; sau đó mới chạy reproduction → blinded gate → quyết định confirmatory.

## 8. Rulings đã áp dụng

- Dùng đúng năm Luna/high agents trong worktree tách biệt và review chéo theo vòng; không tạo reviewer agent thứ sáu.
- Chấp nhận baseline đỏ đã biết vì lỗi tương ứng trực tiếp với D1/D2, nhưng bắt buộc whole-suite verification sau tích hợp.
- Dùng thresholds đã đăng ký và conservative formulas trong plan; không phát sinh pilot evidence từ quyết định thiết kế.
- Sau quota reset, tiếp tục đúng năm agent cũ để giữ ownership và dùng fresh focused verification để chống stale context.
- Artifact-base containment là provenance boundary bắt buộc.
- Confirmatory setup phải recompute gate từ blinded-summary bytes thật; structural PASS report không đủ.

## 9. Nguồn đối chiếu

- `docs/plans/2026-09-17-pre-pilot-p0-closure.md` — scope, acceptance criteria và stop conditions.
- `artifact/configs/runtime_protocol.yaml` — frozen runtime identity và six-slot pilot contract.
- `artifact/configs/pilot_gate.yaml` — frozen gate formulas và thresholds.
- `artifact/tests/test_analysis_grid_contract.py` — exact-grid và direct-API bypass regressions.
- `artifact/tests/test_pilot_gate_contract.py` — provenance/gate/tamper regressions.
- `artifact/tests/test_package_highs_benchmark.py` — exact closure và known stale-package mismatches.
- `artifact/tests/test_run_slice_protocol.py` — production runtime/resume identity regressions.
