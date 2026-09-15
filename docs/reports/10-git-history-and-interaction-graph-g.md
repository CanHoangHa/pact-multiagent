# Git-history extraction và trạng thái Interaction Graph G

* Thời điểm chạy hoặc khoảng thời gian: Frozen64 cache report và Git-history extraction hiện có trong `artifact/interaction_graph_v1`; extraction report không ghi một ngày chạy trong nội dung report.
* Trạng thái: Hoàn tất một phần.
* Phạm vi dữ liệu: Đúng 64 repository frozen64 theo population hash; full-history cache và preliminary COCHANGE/Git-history artifacts.
* Định danh lần chạy, cấu hình hoặc phiên bản thiết kế nếu có: population hash `c02a80f461c40c7618af7173eb8144829053cf8c154f120c48497d67927d4112`; extraction dùng 2 workers, `pair_buffer_events=250000`, 256 validation partitions, DuckDB memory limit `1GB`, duplicate validation `partitioned_exact`.

### A. Mục tiêu

Kiểm tra khả năng truy xuất lịch sử Git của frozen64 và tạo các tín hiệu lịch sử/co-change làm đầu vào cho Interaction Graph G. Báo cáo tách preliminary Git-history artifact khỏi production G gắn với final workload, vì H overlap và G resource graph trả lời hai câu hỏi khác nhau.

### B. Dữ liệu đầu vào và phương pháp

Cache stage dùng 64 repository trong `selected_repositories.parquet`, full-history mirror, không shallow, không dùng Merge-Bench provenance filter. Health checks gồm Git directory, `HEAD^{commit}`, `git log -1` và bounded history traversal; tất cả 64 manifest rows pass.

Git-history extraction quét commit/file history và tạo co-change pair events; duplicate validation chọn physical partitions bằng hash rồi kiểm tra equality trên pair keys gốc, không sampling/filter/approximation theo extraction report. Artifact hiện có `cochange_edges.parquet`, `file_stats.parquet`, `large_commit_diagnostics.parquet` và manifest/report. Đây là tín hiệu lịch sử preliminary; production G còn cần gắn với workload đã freeze và các loại evidence được README yêu cầu.

### C. Kết quả

| Chỉ số | Giá trị | Đơn vị/phạm vi thống kê | Diễn giải |
|---|---:|---|---|
| Frozen repositories in cache | 64/64 | manifest rows / unique repositories | Population hash khớp frozen64 selection. |
| Cache verification failures | 0/64 | failed / verified repositories | Full-history cache health checks pass. |
| Cache mirrors | 61 + 3 | newly created + reused | Không phải 64 lần clone độc lập trong cùng run. |
| Git-history extraction status | `complete` | frozen64 extraction | `repositories_success=64`, `repositories_failed=0`, remaining=0. |
| Reused/completed extraction | 63 + 1 | existing complete + newly completed | Không cộng thành số repository mới. |
| Commits scanned | 3.084 | frozen64 extraction scope | 2.509 ordinary + 575 merge commits. |
| Unique files | 67.260 | extracted history scope | Không phải H task nodes. |
| Pair events generated | 140.116.070 | co-change pair events | `summed_joint_counts` cùng giá trị; conservation check `PASS`. |
| Unique co-change pairs | 78.960.410 | pair keys sau aggregation | Đây là co-change signal, không phải H overlap edges. |
| Validation | 256 partitions; 57,8957 giây | exact duplicate validation | Partitioned exact validation; không interpolation/approximation. |
| Production G evidence | `NOT COMPLETE` | artifact README state | Preliminary COCHANGE/Git-history không đồng nghĩa production G cuối. |

### D. Vấn đề và giới hạn

* **Lỗi kỹ thuật:** Extraction report ghi `repositories_failed=0` và `conservation_check=PASS`; cache report ghi mọi manifest row pass. Không có lỗi kỹ thuật được ghi trong hai report này.
* **Giới hạn tài nguyên:** Cache dùng khoảng 4.280.148.737 bytes (3,9862 GiB), storage guard 20 GiB và tối đa 100 GiB; extraction dùng 2 workers/1GB DuckDB limit. Đây là resource/configuration evidence, không phải benchmark outcome.
* **Vấn đề thiết kế nghiên cứu:** `unique_cochange_pairs=78.960.410` và `pair_events=140.116.070` không thể dùng thay `H edges=826.744`; H nối task theo target files, còn G biểu diễn resource/co-change evidence.
* **Vấn đề thiết kế nghiên cứu:** README yêu cầu build G trên workload cuối, rồi extract IMPORT/CALL/COCHANGE/COVERAGE. Artifact hiện có Git-history/co-change nhưng final 3.000-task pool chưa frozen và production G state là `NOT COMPLETE`.
* **Vấn đề thiết kế nghiên cứu:** `git_history_fullrefs_non_authoritative_20260906` được đặt tên non-authoritative; không dùng nó thay extraction authoritative hiện tại nếu chưa có reconciliation riêng.

### E. Kết luận và bước tiếp theo

**Điều đã được dữ liệu xác nhận**

* Frozen64 cache và exact Git-history extraction hiện có đều complete/pass trong phạm vi 64 repository và population hash đã nêu.
* Preliminary co-change extraction có 3.084 commits scanned, 140.116.070 pair events và 78.960.410 unique co-change pairs với conservation check pass.

**Điều chưa đủ bằng chứng để kết luận**

* Chưa thể kết luận đây là Interaction Graph G production của PACT, vì workload cuối và các evidence types khác chưa hoàn tất.
* Chưa thể suy ra quan hệ giữa co-change pair counts và overlap delta/conflict/delay nếu chưa có episode-level join và outcome harness.

**Việc cần thực hiện hoặc cần xin ý kiến GVHD**

* Sau khi freeze workload, xác định rõ node/edge schema và rerun/extract G đúng trên workload đó theo protocol được duyệt.
* Bổ sung hoặc xác nhận các nguồn IMPORT/CALL/COCHANGE/COVERAGE; ghi provenance, snapshot và aggregation rule cho từng loại.
* Không dùng co-change artifact hiện tại để thay thế H hoặc gọi là production G trong manuscript khi state vẫn `NOT COMPLETE`.

### F. Nguồn đối chiếu

* [`artifact/interaction_graph_v1/repo_cache/cache_report.md`](../../artifact/interaction_graph_v1/repo_cache/cache_report.md) — cache scope, health checks, bytes, workers, storage guards và failure counts.
* [`artifact/interaction_graph_v1/repo_cache/cache_summary.json`](../../artifact/interaction_graph_v1/repo_cache/cache_summary.json) — machine-readable cache counts và population hash.
* [`artifact/interaction_graph_v1/git_history/extraction_report.md`](../../artifact/interaction_graph_v1/git_history/extraction_report.md) — extraction status, commits, pair events, validation và conservation check.
* [`artifact/interaction_graph_v1/git_history/extraction_summary.json`](../../artifact/interaction_graph_v1/git_history/extraction_summary.json) — machine-readable extraction summary.
* [`artifact/interaction_graph_v1/git_history/extraction_manifest.parquet`](../../artifact/interaction_graph_v1/git_history/extraction_manifest.parquet) — repository-level extraction manifest/status.
* [`artifact/interaction_graph_v1/git_history/cochange_edges.parquet`](../../artifact/interaction_graph_v1/git_history/cochange_edges.parquet) và [`file_stats.parquet`](../../artifact/interaction_graph_v1/git_history/file_stats.parquet) — preliminary Git-history/co-change artifacts.
* [`artifact/README.md`](../../artifact/README.md) — phân biệt H/G và trạng thái production G.

