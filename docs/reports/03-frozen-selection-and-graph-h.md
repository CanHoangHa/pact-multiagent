# Frozen selection và Task-Overlap Graph H

* Thời điểm chạy hoặc khoảng thời gian: Benchmark sampling audit ngày 2026-09-05; frozen64 selection audit ngày 2026-09-06, đối chiếu document hash ngày 2026-09-08.
* Trạng thái: Hoàn tất một phần.
* Phạm vi dữ liệu: 129 SWE-Smith repository usable sau historical snapshot audit; frozen evaluation set 64 repository; task nodes và overlap edges từ target files.
* Định danh lần chạy, cấu hình hoặc phiên bản thiết kế nếu có: selection seed `20260905`; version `concurrent-swesmith/v1`; source revision `ea6d7173829c7ec8fa16c22055699ff2e9188091`; frozen population hash `c02a80f461c40c7618af7173eb8144829053cf8c154f120c48497d67927d4112`; selected repository artifact SHA `717b70f3e3abe80f4d26927d83323cc96bea5b6433fd03d943bc75ae8024bae8`.

### A. Mục tiêu

Xây dựng quần thể repository và đồ thị overlap phục vụ thiết kế workload concurrent SWE. H là **Task-Overlap Graph**, trong đó cạnh biểu thị hai task có ít nhất một target file chung; H được dùng cho khả năng tạo episode có overlap, không phải đồ thị tài nguyên PACT G.

### B. Dữ liệu đầu vào và phương pháp

Selection bắt đầu từ 129 repository đã resolve unique sau khi loại `tobymao/sqlglot` và `vi3k6i5/flashtext` vì `COMMIT_NOT_FOUND`. 129 repository được xếp rank thành ba strata 43/43/43 theo `source_file_count_at_base_commit`; chọn 21/21/22 bằng largest-remainder allocation và `SHA256(seed:repo)` không replacement. H tạo node từ candidate task và nối hai node khi `target_files(i) ∩ target_files(j) != empty`.

Các chỉ số overlap cấu trúc gồm `delta(E)`, là fraction task trong một episode chia sẻ ít nhất một target file với task khác trong cùng episode, và `rho(E) = 2 * induced_overlap_edges / (N * (N - 1))`. Feasibility/repository support được báo cáo theo từng N, không coi một repository support ở N này là support ở N khác.

### C. Kết quả

| Chỉ số | Giá trị | Đơn vị/phạm vi thống kê | Diễn giải |
|---|---:|---|---|
| Repository population sau snapshot audit | 129 | usable repositories | Population dùng cho frozen selection/sensitivity; không phải số task. |
| Repository bị loại | 2 | `tobymao/sqlglot`, `vi3k6i5/flashtext` | Lý do được ghi là `COMMIT_NOT_FOUND`; không gọi là task invalid. |
| Frozen repository set | 64 / 64 | rows / unique repositories | Set identity khớp giữa selected, pre-task manifest, H nodes và population sensitivity. |
| Phân tầng frozen set | 21 / 21 / 22 | SMALL / MEDIUM / LARGE | Allocation theo rank strata của source-file count tại base commit. |
| H candidate task nodes | 25.806 | task nodes trên frozen64 | Node count; không phải số episode hoặc workload slot. |
| H overlap edges | 826.744 | task-pair edges trên frozen64 | Cạnh theo target-file intersection; không phải co-change edge của G. |
| Frozen64 feasible repositories | 64, 64, 62, 60, 57 | support count trên 64; N=4,8,16,32,64 | “Feasible” theo structural construction audit, không phải outcome pass. |
| Final 3.000-task pool | `NOT_FROZEN` | trạng thái artifact | Candidate tasks/manifest hiện có chưa là workload cuối. |

### D. Vấn đề và giới hạn

* **Lỗi kỹ thuật:** Repository-size scan upstream chỉ complete 129/131; hai repository `COMMIT_NOT_FOUND` bị loại trước frozen selection. Ảnh hưởng: strata/frozen population không bao gồm hai repository này. Điểm chưa xác định: chưa có bằng chứng artifact nào cho phép khôi phục chúng ở base commit yêu cầu.
* **Giới hạn tài nguyên:** H và feasibility artifacts dùng candidate task pool hiện có; chưa có production execution harness. Ảnh hưởng: các kết quả chỉ mô tả khả năng cấu trúc. Không có thông tin trong nguồn về kết quả conflict, delay, retry hoặc build/test.
* **Vấn đề thiết kế nghiên cứu:** `benchmark_sampling_design_audit.json` ghi numeric LOW/MEDIUM/HIGH thresholds và repo-per-condition assignment là unspecified. Vì vậy support của H không được tự diễn giải thành ba mức rủi ro đã được xác nhận.
* **Vấn đề thiết kế nghiên cứu:** H dùng target-file overlap; G dùng resource/co-change evidence. G không được suy ra từ H và không được dùng thay thế cho production Interaction Graph.
* **Vấn đề thiết kế nghiên cứu:** Quyết định `KEEP_FROZEN64` trong selection audit là kết luận bảo toàn set của audit; nó không thay thế phê duyệt protocol/amendment của team hoặc GVHD.

### E. Kết luận và bước tiếp theo

**Điều đã được dữ liệu xác nhận**

* Frozen64 có 64 repository unique với strata 21/21/22; identity hash nhất quán giữa các artifact được audit.
* H có 25.806 nodes và 826.744 target-file-overlap edges trong phạm vi frozen64.
* Feasibility thay đổi theo N; số repository support ở N=64 là 57/64, không phải 64/64.

**Điều chưa đủ bằng chứng để kết luận**

* Không thể kết luận H support tương ứng với conflict/delay hay hiệu quả PACT nếu chưa chạy execution harness và outcome collection.
* Không thể kết luận frozen64 là final benchmark workload; task pool 3.000 và manifest cuối vẫn `NOT_FROZEN`.

**Việc cần thực hiện hoặc cần xin ý kiến GVHD**

* Chốt protocol overlap và N-conditioned coverage trước khi freeze 3.000 task.
* Freeze manifest có episode ID, repository, base commit, N, task IDs, actual `delta`, actual `rho`, target files, construction method và seed.
* Xây G riêng trên workload đã freeze; không tái sử dụng H edges làm G edges.

### F. Nguồn đối chiếu

* [`artifact/interaction_graph_v1/benchmark_sampling/benchmark_sampling_design_audit.json`](../../artifact/interaction_graph_v1/benchmark_sampling/benchmark_sampling_design_audit.json) — population, seed, strata, H nodes/edges, threshold status và final-pool status.
* [`artifact/interaction_graph_v1/frozen64_selection_audit.md`](../../artifact/interaction_graph_v1/frozen64_selection_audit.md) — selection procedure, population hash, set identity và sensitivity reconciliation.
* [`artifact/interaction_graph_v1/benchmark_sampling/task_overlap_nodes.parquet`](../../artifact/interaction_graph_v1/benchmark_sampling/task_overlap_nodes.parquet) và [`task_overlap_edges.parquet`](../../artifact/interaction_graph_v1/benchmark_sampling/task_overlap_edges.parquet) — H node/edge artifacts.
* [`artifact/interaction_graph_v1/benchmark_sampling/selected_repositories.parquet`](../../artifact/interaction_graph_v1/benchmark_sampling/selected_repositories.parquet) — 64-row selected repository table.
* [`artifact/interaction_graph_v1/overlap_feasibility/feasibility_manifest.json`](../../artifact/interaction_graph_v1/overlap_feasibility/feasibility_manifest.json) — N, support rule, target grid và structural-only status.
* [`artifact/README.md`](../../artifact/README.md) — định nghĩa H/G, công thức `delta`, `rho` và trạng thái final task pool/G.
