# Merge-Bench và trạng thái replay

* Thời điểm chạy hoặc khoảng thời gian: Official release/source audit và normalization trong `artifact/mergebench_v2`; smoke/pilot audit có các thư mục `smoke_001`, `smoke_001b`, `java_discovery_pilot_001`, `orchestration_forensic_001`.
* Trạng thái: Hoàn tất một phần.
* Phạm vi dữ liệu: Merge-Bench official release 12.331 cases, release partitions, candidate provenance attempt và smoke/pilot reproduction; coverage riêng cho frozen64.
* Định danh lần chạy, cấu hình hoặc phiên bản thiết kế nếu có: `release_id=271864749`; source `benedikt-schesch/Merge-Bench`; archive SHA `4f0b63409776c7d987b808dd85959c40a09160c6f155381b66a9ed8356ea6ff8`; parquet SHA `b870d5bf172b3a744a40b56a33b6fc02a1f02791f610902ea78d5597d97300d7`; semantic multiset SHA `aaeeb4b13e2ba34699a2a8f64193bf39549793af68319556a3acc63bb38f1ccf`; candidate builder commit `75efa749a7afb9612d0689dd4abe88a037de140d`.

### A. Mục tiêu

Xác nhận release Merge-Bench và đánh giá liệu các case official có thể nối ngược tới repository, merge commit, parent commit và file để replay hoặc gán vào frozen64 hay không.

### B. Dữ liệu đầu vào và phương pháp

Source audit kiểm tra archive/checksum, case ID và content hash trong official release. Normalization giữ release rows và đánh dấu replay eligibility dựa trên repository/file/merge provenance; không suy ra provenance từ repository-selection CSV. Candidate builder audit kiểm tra metadata bridge nhưng phát hiện provenance không được bảo toàn trong `build_dataset.py`.

Smoke runner/reproduction được báo cáo theo từng run. `smoke_001` bị lỗi hydration nên không được đọc như “no match”; `smoke_001b` là smoke pass nhưng chỉ trên 5 repository; Java pilot là discovery pilot 50 repository, không phải frozen64 coverage. Git replay batch `replay_batch_002` chạy bounded trên 4 repository được chọn từ release input scope, không phải case-level sample đã nối được với official rows. Coverage audit frozen64 chỉ đếm case có attribution provenance hợp lệ, không đếm official case thiếu provenance như case bằng 0.

### C. Kết quả

| Chỉ số | Giá trị | Đơn vị/phạm vi thống kê | Diễn giải |
|---|---:|---|---|
| Official Merge-Bench cases | 12.331 | cases; 84 files, 12 partitions | Release scope đã checksum-verified. |
| Language counts | C630, C++787, C#889, Go676, Java5087, JavaScript759, PHP574, Python761, Ruby653, Rust716, TypeScript799 | official cases theo language | Các count thuộc official release, không phải replay-eligible cases. |
| Normalization-eligible rows | 12.317 | release rows | 12.069 distinct content rows; 262 duplicate rows trong normalization. |
| Replay-eligible rows | 0 | cases có đủ provenance replay | Rule hiện tại loại khi thiếu repository/file/merge provenance. |
| Candidate provenance | 12.331 rejected / 0 metadata verified | source cases / verified candidates | Repository candidates 10.200 là metadata universe, không phải case-level mapping. |
| Release input scope | 11.200 / 11.180 / 980 / 20 | selected rows / unique repo candidates / difference / duplicate rows | Đây là scope của input CSV audit, không được thay cho official case count. |
| `smoke_001` | 250 inspected/reproduced; 0 blocks; 0 exact matches | 5 repositories; hydration failure | `STREAMING_SMOKE_FAIL`; không phải valid no-match. |
| `smoke_001b` | 250 inspected/reproduced; 42 blocks; 0 exact matches | 5 repositories; 30 conflict files | `STREAMING_SMOKE_PASS_NO_OFFICIAL_MATCH`; không có hydration failure. |
| Java pilot | 2.028 inspected; 1.699 reproduced; 384 blocks; 0 exact matches | 50 attempted, 44 discovery-complete repositories | Pilot no-match, không phải frozen64 coverage. |
| Git replay `replay_batch_002` | 75 merge inspected/replayed; 11 conflict blocks; 0 exact matches | `kennethreitz/requests`: 25/3; `gin-gonic/gin`: 25/4; `axios/axios`: 25/4; `ReactiveX/RxJava`: 0 merge | 3 repository `REPLAY_COMPLETE`; batch `REPLAY_PARTIAL` vì RxJava có `NO_MERGES_FOUND` trong lịch sử mặc định được khảo sát. |
| Git replay `replay_volume_pilot_003` | 25 merge inspected/replayed; 3 conflict blocks; 0 exact matches | `kennethreitz/requests`; clone và worktree trên volume `F:` | Volume pilot pass; worktree được dọn sau replay. |
| Git replay `replay_overnight_004` | 500 merge inspected; 497 replay hoàn chỉnh; 73 conflict blocks; 0 exact matches | 5 local full clone trên volume `F:`; 100 merge/repository | `BATCH_PARTIAL`: 3 repository `REPLAY_COMPLETE`, Flask/RxJava có tổng 3 merge không hoàn tất; không có batch error. |
| Frozen64 attributable coverage | 0 / 64 | repos with attributable official cases / frozen repos | 12.331 official cases đều thiếu bridge để gán case-level vào frozen64; không có nghĩa release có 0 case. |

### D. Vấn đề và giới hạn

* **Lỗi kỹ thuật:** `smoke_001` fail vì `MISSING_GIT_OBJECT`; kết quả 0 match của run đó không hợp lệ để kết luận no-match. `smoke_001b` đã pass no-match trong scope 5 repository, nhưng không chứng minh coverage toàn release.
* **Giới hạn tài nguyên:** Java pilot chỉ hoàn tất discovery 44/50 repository và mất khoảng 5.945,76 giây; không có case complete/replay mapping. Đây là giới hạn pilot scope, không phải tuyên bố official case invalid.
* **Giới hạn phạm vi replay:** `replay_batch_002` chỉ inspect tối đa 25 merge cho mỗi repository và dùng candidate repository scope; 0 exact match không thể suy rộng thành 0 match của official release. `ReactiveX/RxJava` có `NO_MERGES_FOUND` trong phạm vi lịch sử mặc định đã khảo sát, không được diễn giải là repository không tồn tại hoặc toàn bộ lịch sử không có merge.
* **Lỗi kỹ thuật trong batch:** Flask có 1 merge `REPLAY_PARTIAL` vì conflict file `tests/flask_tests.py` không có trong merge tree (`TREE_ENTRY_ABSENT` qua hydration). RxJava có 2 merge không hoàn tất: 1 `REPLAY_PARTIAL` vì 2 file conflict không hydrate được và 1 `REPLAY_FAILED` với Git báo `refusing to merge unrelated histories`.
* **Chuẩn bị tài nguyên:** Volume pilot đặt clone/worktree trên `F:` và pass với 25 merge. Batch `replay_overnight_004` đã chạy xong bounded scope; 5 artifact repository được ghi atomic, 4 repository đã resume từ checkpoint sau lần dừng giữa chừng, và worktree tạm đã được dọn.
* **Vấn đề thiết kế nghiên cứu:** Official case count, normalized rows, repository candidate rows và replay-eligible rows là các đơn vị khác nhau. `0 replay-eligible` là kết quả của provenance rule, không phải `0 official cases`.
* **Vấn đề thiết kế nghiên cứu:** Forensic audit không xác định được exact orchestration vì pinned `build_all` chỉ bật C# trong khi archive có 12 partitions và không có execution transcript. Không được suy ra contributor/repository counts từ metadata selection.
* **Vấn đề thiết kế nghiên cứu:** Frozen64 coverage audit không dùng Merge-Bench provenance làm filter để thay thế 64 SWE-Smith repository; smoke/pilot no-match không được gán vào coverage frozen64.

### E. Kết luận và bước tiếp theo

**Điều đã được dữ liệu xác nhận**

* Official Merge-Bench release có 12.331 cases và source audit/checksum pass trong phạm vi release.
* Hai smoke/pilot no-match hợp lệ được ghi riêng theo scope; `smoke_001` được đánh dấu fail vì hydration.
* Git replay batch `replay_batch_002` đã tạo được provenance từ Git cho 11 conflict blocks trong 3 repository; các block này chưa được xác nhận là official Merge-Bench cases.
* `replay_volume_pilot_003` xác nhận runner hoạt động khi clone/worktree đặt trên volume `F:`; resource guard hiện `ALLOW` với khoảng 140 GB trống.
* Batch `replay_overnight_004` đã tạo provenance Git cho 73 conflict blocks từ 5 repository; các block này vẫn chưa được xác nhận là official Merge-Bench cases.
* Hiện chưa có case nào có provenance đủ để attributable vào frozen64; normalized replay eligibility bằng 0 theo rule hiện tại.

**Điều chưa đủ bằng chứng để kết luận**

* Không thể kết luận official release không thể replay nói chung; chỉ có thể nói bridge case-level hiện chưa được xác minh.
* Không thể dùng 0 attributable frozen64 để kết luận official release không chứa repository trùng frozen64 nếu không có provenance mapping.

**Việc cần thực hiện hoặc cần xin ý kiến GVHD**

* Quyết định Merge-Bench là arm deferred/secondary hay cần xây provenance bridge mới; bridge phải ghi case ID, repository, merge commit, parent và files với audit độc lập.
* Nếu không xây bridge, giữ Merge-Bench ở trạng thái deferred và không để nó thay đổi frozen64/SWE-Smith population.
* Khi báo cáo kết quả smoke/pilot, giữ rõ số repository attempted, discovery-complete, merge inspected, reproduced, blocks và exact matches.

### F. Nguồn đối chiếu

* [`artifact/mergebench_v2/00_source/source_manifest.json`](../../artifact/mergebench_v2/00_source/source_manifest.json) — release ID, checksums, official cases, splits và language counts.
* [`artifact/mergebench_v2/00_source/source_audit.json`](../../artifact/mergebench_v2/00_source/source_audit.json) — source integrity, case IDs/content hashes và `G0_SOURCE`.
* [`artifact/data/metadata/normalization_manifest.json`](../../artifact/data/metadata/normalization_manifest.json) — Merge-Bench normalization/replay eligibility và counts.
* [`artifact/mergebench_v2/01_candidate_provenance/candidate_audit.json`](../../artifact/mergebench_v2/01_candidate_provenance/candidate_audit.json) — rejected candidates, metadata verification và builder commit.
* [`artifact/mergebench_v2/audits/release_input_scope_001/scope_summary.json`](../../artifact/mergebench_v2/audits/release_input_scope_001/scope_summary.json) và [`build_recipe.json`](../../artifact/mergebench_v2/audits/release_input_scope_001/build_recipe.json) — input scope và orchestration ambiguity.
* [`artifact/mergebench_v2/audits/smoke_001/smoke_summary.json`](../../artifact/mergebench_v2/audits/smoke_001/smoke_summary.json) — failed smoke.
* [`artifact/mergebench_v2/audits/smoke_001b/smoke_summary.json`](../../artifact/mergebench_v2/audits/smoke_001b/smoke_summary.json) — valid five-repository no-match smoke.
* [`artifact/mergebench_v2/audits/java_discovery_pilot_001/smoke_summary.json`](../../artifact/mergebench_v2/audits/java_discovery_pilot_001/smoke_summary.json) — Java discovery pilot.
* [`artifact/mergebench_v2/audits/replay_batch_002/replay_result.json`](../../artifact/mergebench_v2/audits/replay_batch_002/replay_result.json) — bounded Git replay trên 4 repository; gồm merge/parent/file, conflict content, resolved content, fingerprint và mapping status.
* [`artifact/mergebench_v2/audits/replay_volume_pilot_003/replay_result.json`](../../artifact/mergebench_v2/audits/replay_volume_pilot_003/replay_result.json) — volume pilot trên `F:`.
* [`artifact/mergebench_v2/manifests/replay_overnight_004.json`](../../artifact/mergebench_v2/manifests/replay_overnight_004.json) và [`artifact/mergebench_v2/PIPELINE_DESIGN.md`](../../artifact/mergebench_v2/PIPELINE_DESIGN.md) — manifest/lệnh batch có resume và resource guard.
* [`artifact/mergebench_v2/audits/replay_overnight_004/batch_result.json`](../../artifact/mergebench_v2/audits/replay_overnight_004/batch_result.json) — batch summary và trạng thái resume.
* `artifact/mergebench_v2/audits/replay_overnight_004/repositories/*.json` — kết quả chi tiết từng repository; glob này được giữ ở dạng mô tả để không chép dài danh sách artifact.
* [`artifact/interaction_graph_v1/mergebench_frozen64_coverage/coverage_audit.md`](../../artifact/interaction_graph_v1/mergebench_frozen64_coverage/coverage_audit.md) — frozen64 attribution rule and 0 attributable cases.
