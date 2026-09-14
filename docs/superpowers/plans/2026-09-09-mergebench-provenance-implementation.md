# Merge-Bench Provenance Pipeline Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Hiện thực lớp điều phối an toàn cho provenance Merge-Bench theo source release 12.331 case, có accounting đúng một lần, giới hạn tài nguyên phù hợp máy RAM 16 GB và safety floor disk 25 GB.

**Architecture:** Giữ pipeline replay/enrichment theo repository và bổ sung một control plane độc lập: resource profile cố định, guard RAM/disk, source ledger/checkpoint có thể tiếp tục, CLI tạo execution plan, và Git replay runner có preflight kiểm tra object/hydration. Runner chỉ xử lý repository đã được hydrate và không thay đổi thuật toán provenance, threshold hay benchmark.

**Tech Stack:** Python 3, dataclasses, pathlib, PyArrow Parquet, unittest hiện có của artifact.

**Spec:** `artifact/mergebench_v2/PIPELINE_DESIGN.md`

## Global Constraints

- Authoritative source là đúng 12.331 case của official `merges.tar.gz`.
- Accounting phải chứng minh `12,331 = COMPLETE + mọi terminal status tường minh`.
- Không cộng các lần chạy, không fuzzy-match và không coi repository candidate là case provenance.
- Profile chạy provenance: 4 logical workers, 2 repository đồng thời, 2 Git/network, 2 CPU extraction, 1 heavy filesystem, 0 build/test.
- RAM soft limit 12 GiB, hard limit 14 GiB; DuckDB/Parquet budget 1 GiB.
- Cache ceiling 60 GiB, disk safety floor 25 GiB.
- Mọi thay đổi phải bảo toàn artifact nguồn và không thực thi production pipeline trong quá trình hiện thực.

### Task 1: Resource profile and guards

**Files:**
- Create: `artifact/src/data/mergebench_v2/resource_guard.py`
- Modify: `artifact/src/data/mergebench_v2/supervisor.py`
- Modify: `artifact/src/data/mergebench_v2/git_cache.py`
- Test: `artifact/tests/test_mergebench_provenance_plan.py`

**Interfaces:**
- `SupervisorConfig.provenance_pass(...) -> SupervisorConfig`
- `ResourceGuard.check() -> GuardResult`
- `ResourceGuard.assert_can_schedule() -> GuardResult`

- [x] Viết test profile và các ngưỡng inclusive cho RAM/disk.
- [x] Chạy test mới để xác nhận fail vì module/interface chưa tồn tại.
- [x] Implement profile và guard với reader có thể inject để test deterministic.
- [x] Chạy lại test mới; full suite còn phụ thuộc `pyarrow` trong môi trường chạy hiện tại.

### Task 2: Exact source ledger and resumable accounting

**Files:**
- Create: `artifact/src/data/mergebench_v2/provenance_pipeline.py`
- Modify: `artifact/src/data/mergebench_v2/worker.py`
- Test: `artifact/tests/test_mergebench_provenance_plan.py`

**Interfaces:**
- `SourceLedger.from_rows(rows, expected_count=12331) -> SourceLedger`
- `SourceLedger.record(case_id, status, ...) -> None`
- `SourceLedger.assert_complete() -> dict`
- `SourceLedger.write_status_parquet(path) -> None`
- `CheckpointStore.save/load(...)`

- [x] Viết test reject duplicate case, unknown case, incomplete ledger và pass exact accounting.
- [x] Chạy test để xác nhận fail.
- [x] Implement ledger, terminal status taxonomy và atomic checkpoint JSON/Parquet.
- [x] Chạy test control-plane; kiểm tra Parquet cần môi trường có `pyarrow`.

### Task 3: Non-executing plan CLI

**Files:**
- Modify: `artifact/src/data/mergebench_v2/cli.py`
- Test: `artifact/tests/test_mergebench_provenance_plan.py`

**Interfaces:**
- `build_provenance_plan(...) -> dict`
- CLI command `python -m src.data.mergebench_v2.cli plan ...`

- [x] Viết test plan tổng hợp đúng 12 partition và không gọi handler/replay.
- [x] Chạy test đỏ.
- [x] Implement command ghi JSON atomically và trả về configuration/resource evidence.
- [x] Chạy unit test và CLI help; CLI plan cần `pyarrow` để nạp partition engine.
- [x] Từ chối input CSV placeholder/mất cột `repository` thay vì biến thành zero candidates.

### Task 4: Documentation and verification

**Files:**
- Modify: `artifact/mergebench_v2/PIPELINE_DESIGN.md`
- Modify: `artifact/README.md`

- [x] Ghi rõ profile 16 GB/25 GB, các guard và ý nghĩa `plan` command.
- [x] Chạy compile/syntax check.
- [x] Chạy toàn bộ test Merge-Bench trong virtualenv có `pyarrow` tương thích: 85 tests pass.
- [x] Kiểm tra phạm vi thay đổi; không chạy full data pipeline.

### Task 5: Git replay runner

**Files:**
- Create: `artifact/src/data/mergebench_v2/replay_runner.py`
- Modify: `artifact/src/data/mergebench_v2/cli.py`
- Test: `artifact/tests/test_git_replay.py`

**Interfaces:**
- `ensure_replay_objects(...) -> dict`
- `replay_repository(...) -> dict`
- CLI command `python -m src.data.mergebench_v2.cli replay ...`

- [x] Viết test fixture cho clean merge, conflict merge, missing Git object và official-match ambiguity.
- [x] Thực hiện preflight để phân biệt object thiếu trong partial clone với lỗi replay.
- [x] Replay thử nghiệm trên full clone `mitsuhiko/flask`, giới hạn 50 merge.
- [x] Ghi artifact audit: 50 merge được inspect/replay, 2 conflict block, 0 official case match.
- [x] Bảo đảm worktree tạm được dọn sau mỗi merge và output JSON được ghi atomic.

### Task 6: Resumable overnight batch preparation

**Files:**
- Create: `artifact/src/data/mergebench_v2/replay_batch.py`
- Create: `artifact/mergebench_v2/manifests/replay_overnight_004.json`
- Modify: `artifact/src/data/mergebench_v2/cli.py`
- Test: `artifact/tests/test_replay_batch.py`

- [x] Thêm manifest validation, per-repository atomic result và batch summary atomic.
- [x] Thêm resume theo per-repository result, không lặp lại repository đã hoàn tất.
- [x] Dừng trước repository kế tiếp khi RAM/disk guard không cho phép schedule.
- [x] Kiểm tra volume pilot trên `F:`: 25 merge của `kennethreitz/requests` pass và worktree được dọn.
- [x] Chạy batch bounded 5 repository, tối đa 500 merge: 497 replay hoàn chỉnh, 73 conflict blocks, 0 exact official match.
- [x] Resume sau lần dừng giữa chừng; xác nhận 4 repository được đọc lại từ checkpoint và worktree tạm được dọn.
- [x] Ghi nhận 3 merge không hoàn tất theo failure evidence, không chuyển chúng thành official case.
