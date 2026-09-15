# Benchmark design và trạng thái freeze task

* Thời điểm chạy hoặc khoảng thời gian: Candidate design mới nhất có provenance manifest ngày 2026-09-09 07:27:13 UTC; `CURRENT` trỏ tới design `45b87c7246e848f671a390e5dfd7802eae86b6aa3dc91cca19d51169b673a4a4`.
* Trạng thái: Hoàn tất một phần.
* Phạm vi dữ liệu: Candidate workload trên 64 frozen repositories, N = 4/8/16/32/64, tier labels LOW/MED/HIGH; đây chưa phải final experiment workload.
* Định danh lần chạy, cấu hình hoặc phiên bản thiết kế nếu có: schema `pact.frozen64-shortfall-design/v1`; status `CANDIDATE`; seed root `20260912`; seed slots `6`; capacity factors `0.5, 1, 2`; target repositories `20`; task budget `3000` nhưng `TASK_BUDGET_UNRESOLVED`.

### A. Mục tiêu

Chuyển structural support đã audit thành một candidate assignment có thể dùng để ra quyết định về số repository/task cho benchmark, đồng thời phát hiện cell nào không đủ support hoặc vượt budget trước khi freeze workload.

### B. Dữ liệu đầu vào và phương pháp

Candidate design dùng frozen64 identity hash và H/source fingerprints đã kiểm tra. Design tạo repo/cell assignments, candidate task pool và episode manifest; verification gồm source fingerprint, structural coverage và witness validation. Các scenario/slot/episode được giữ riêng. `task_pool_candidate.parquet` là candidate artifact; `final_task_pool` vẫn `NOT_FROZEN`. Candidate chưa có registered harness inventory và chưa có upload parquet để so equivalence.

Primary analysis design ghi primary tier MEDIUM, confidence factor 1.0, unit repository, pairing keys `scenario_id`, `repo`, `base_commit`, `episode_id`, `execution_seed`; `SD_d` là `NOT_MEASURED`, population weights `NOT_COMPUTED`. Quantile analysis chỉ là sensitivity và không thay thế absolute/manifest.

### C. Kết quả

| N | Tier | Support repos | Selected repos | Shortfall | Phân tầng selected SMALL/MEDIUM/LARGE |
|---:|---|---:|---:|---:|---|
| 4 | LOW | 50 | 20 | 0 | 7/6/7 |
| 4 | MED | 52 | 20 | 0 | 7/6/7 |
| 4 | HIGH | 64 | 20 | 0 | 7/6/7 |
| 8 | LOW | 41 | 20 | 0 | 1/9/10 |
| 8 | MED | 50 | 20 | 0 | 7/6/7 |
| 8 | HIGH | 64 | 20 | 0 | 7/6/7 |
| 16 | LOW | 32 | 20 | 0 | 0/10/10 |
| 16 | MED | 41 | 20 | 0 | 7/6/7 |
| 16 | HIGH | 62 | 20 | 0 | 7/6/7 |
| 32 | LOW | 19 | 19 | 1 | 0/3/16 |
| 32 | MED | 32 | 20 | 0 | 7/6/7 |
| 32 | HIGH | 60 | 20 | 0 | 7/6/7 |
| 64 | LOW | 11 | 11 | 9 | 0/0/11 |
| 64 | MED | 18 | 18 | 2 | 0/3/15 |
| 64 | HIGH | 57 | 20 | 0 | 7/6/7 |

| Chỉ số | Giá trị | Đơn vị/phạm vi thống kê | Diễn giải |
|---|---:|---|---|
| Active repository registry | 64 | repositories | Frozen64; không phải 64 task. |
| Unique episodes | 288 | episode IDs trong candidate design | Không đồng nhất với workload slots hoặc scenarios. |
| Workload slots | 1.728 | slots | Sáu seed/workload slots theo thiết kế; không phải 1.728 episode duy nhất. |
| Scenarios | 5.184 | scenario rows | Không phải 5.184 task. |
| Unique tasks | 3.090 | unique task IDs trong candidate | Candidate count; không phải final 3.000-task pool. |
| Verification | PASS | active coverage, source fingerprint, structural, witness | Invalid witness rows = 0 trong verification summary. |
| Release status | `CANDIDATE_REQUIRES_BUDGET_DECISION` | design release | Shortfall và budget vẫn cần quyết định. |
| Final task pool | `NOT_FROZEN` | candidate design | Chưa được dùng như workload production. |

Quantile sensitivity trong cùng design ghi q1/q2 theo episode rows unique: N=4 `0.5/0.75`, N=8 `0.375/0.75`, N=16 `0.4375/0.75`, N=32 `0.65625/0.9375`, N=64 `0.734375/0.921875`. Đây là phân tích sensitivity của candidate, không phải threshold protocol đã được GVHD duyệt.

### D. Vấn đề và giới hạn

* **Lỗi kỹ thuật:** Verification summary ghi source fingerprint, structural và witness PASS; invalid witness rows bằng 0. Upload comparison và harness check chưa có, nên PASS này không chứng minh runnable end-to-end experiment.
* **Giới hạn tài nguyên:** Task budget được ghi `TASK_BUDGET_UNRESOLVED`; các cell N=32 LOW, N=64 LOW và N=64 MED có shortfall so với target 20. Ảnh hưởng: chưa thể phát hành candidate thành final workload mà không quyết định budget/coverage.
* **Vấn đề thiết kế nghiên cứu:** Candidate có 3.090 unique tasks, 288 unique episodes, 1.728 workload slots và 5.184 scenario rows; không được gọi tất cả là “số task”. Sáu slot là slots trong design, không mặc định là sáu episode độc lập.
* **Vấn đề thiết kế nghiên cứu:** `SD_d=NOT_MEASURED`, `population_weights=NOT_COMPUTED`, harness inventory chưa registered và primary analysis chưa có kết quả outcome. Candidate design là cấu hình/assignment proposal, không phải kết quả benchmark.
* **Vấn đề thiết kế nghiên cứu:** Quantile thresholds đổi cách phân tier và có transition giữa absolute/quantile; việc chọn quantile hay absolute cần quyết định riêng, không suy ra từ verification PASS.

### E. Kết luận và bước tiếp theo

**Điều đã được dữ liệu xác nhận**

* Design `45b87c...` có candidate assignments và verification structural/witness PASS trong phạm vi frozen64.
* Coverage shortfall được định lượng tại N=32 LOW, N=64 LOW và N=64 MED; các cell khác đạt selected target trong candidate report.
* Candidate chưa là final workload: release status yêu cầu budget decision và final task pool là `NOT_FROZEN`.

**Điều chưa đủ bằng chứng để kết luận**

* Chưa thể kết luận candidate có đủ power/coverage cho production vì `SD_d` chưa đo, population weights chưa tính và chưa có harness/outcome.
* Chưa thể gọi 3.090 tasks là 3.000-task final pool hoặc suy ra task uniqueness từ episode/slot/scenario count.

**Việc cần thực hiện hoặc cần xin ý kiến GVHD**

* Quyết định budget/shortfall policy cho từng cell, đặc biệt ba cell có shortfall.
* Chốt tier definition và primary analysis design; sau đó mới tạo/freeze final manifest 3.000 task nếu đó vẫn là target.
* Register harness, kiểm tra upload/local equivalence và đo các đại lượng còn `NOT_MEASURED`/`NOT_COMPUTED` trước production run.

### F. Nguồn đối chiếu

* [`artifact/interaction_graph_v1/benchmark_design_v1/CURRENT`](../../artifact/interaction_graph_v1/benchmark_design_v1/CURRENT) — design ID hiện hành.
* [`artifact/interaction_graph_v1/benchmark_design_v1/45b87c7246e848f671a390e5dfd7802eae86b6aa3dc91cca19d51169b673a4a4/sampling_report.md`](../../artifact/interaction_graph_v1/benchmark_design_v1/45b87c7246e848f671a390e5dfd7802eae86b6aa3dc91cca19d51169b673a4a4/sampling_report.md) — release status, cell support, shortfall, episodes/slots/scenarios/tasks.
* [`artifact/interaction_graph_v1/benchmark_design_v1/45b87c7246e848f671a390e5dfd7802eae86b6aa3dc91cca19d51169b673a4a4/cell_design.csv`](../../artifact/interaction_graph_v1/benchmark_design_v1/45b87c7246e848f671a390e5dfd7802eae86b6aa3dc91cca19d51169b673a4a4/cell_design.csv) — cell-level support, selected, shortfall và strata.
* [`artifact/interaction_graph_v1/benchmark_design_v1/45b87c7246e848f671a390e5dfd7802eae86b6aa3dc91cca19d51169b673a4a4/verification_summary.json`](../../artifact/interaction_graph_v1/benchmark_design_v1/45b87c7246e848f671a390e5dfd7802eae86b6aa3dc91cca19d51169b673a4a4/verification_summary.json) — PASS checks, invalid rows, final-pool/harness/upload status.
* [`artifact/interaction_graph_v1/benchmark_design_v1/45b87c7246e848f671a390e5dfd7802eae86b6aa3dc91cca19d51169b673a4a4/design_config.resolved.json`](../../artifact/interaction_graph_v1/benchmark_design_v1/45b87c7246e848f671a390e5dfd7802eae86b6aa3dc91cca19d51169b673a4a4/design_config.resolved.json) — schema, seeds, N/tier/capacity configuration.
* [`artifact/interaction_graph_v1/benchmark_design_v1/45b87c7246e848f671a390e5dfd7802eae86b6aa3dc91cca19d51169b673a4a4/analysis_design.json`](../../artifact/interaction_graph_v1/benchmark_design_v1/45b87c7246e848f671a390e5dfd7802eae86b6aa3dc91cca19d51169b673a4a4/analysis_design.json) — primary tier, pairing keys, `SD_d`, bootstrap, population weights.
* [`artifact/interaction_graph_v1/benchmark_design_v1/45b87c7246e848f671a390e5dfd7802eae86b6aa3dc91cca19d51169b673a4a4/quantile_thresholds.csv`](../../artifact/interaction_graph_v1/benchmark_design_v1/45b87c7246e848f671a390e5dfd7802eae86b6aa3dc91cca19d51169b673a4a4/quantile_thresholds.csv) và [`quantile_support.csv`](../../artifact/interaction_graph_v1/benchmark_design_v1/45b87c7246e848f671a390e5dfd7802eae86b6aa3dc91cca19d51169b673a4a4/quantile_support.csv) — sensitivity quantities, không phải protocol approval.

