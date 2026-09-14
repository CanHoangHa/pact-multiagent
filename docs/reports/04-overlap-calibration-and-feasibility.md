# Calibration overlap và feasibility cấu trúc

* Thời điểm chạy hoặc khoảng thời gian: Calibration manifest ngày 2026-09-05; feasibility manifest ngày 2026-09-05; audit seed được ghi là `20260907` trong feasibility manifest.
* Trạng thái: Hoàn tất một phần.
* Phạm vi dữ liệu: Frozen64 repository, calibration pilot 12 repository, N = 4/8/16/32/64, target-file overlap H; gồm guided witnesses và random-null summaries tách biệt.
* Định danh lần chạy, cấu hình hoặc phiên bản thiết kế nếu có: calibration schema `pact.concurrent-swesmith-overlap-calibration/v1`; calibration seeds `20260905`, `20260906`; feasibility grid `[0, 0.25, 0.5, 0.75, 1]`; 4 search starts, 2 intermediate starts, 0 local swaps trong feasibility audit.

### A. Mục tiêu

Kiểm tra các giá trị `delta`/`rho` có thể xây dựng từ H và xác định vùng overlap có đủ repository support theo từng N. Giai đoạn này chỉ kiểm tra tính khả thi cấu trúc; không đo conflict, delay, failure, retry hay episode success.

### B. Dữ liệu đầu vào và phương pháp

Calibration pilot dùng 12 repository, chia 4 repository mỗi strata SMALL/MEDIUM/LARGE, với 300 dòng episode plan và 768 episode theo mỗi N trong phân phối calibration. Feasibility audit xử lý 64 repository, 500 random episodes cho mỗi feasible repository/N, cùng các search bắt đầu extreme/intermediate để tìm witness đạt target bin. Support dùng actual achieved bin; không nội suy. `repo_n_random_null.parquet` chỉ là null summaries, không có task IDs để nhập cùng guided task pool.

`delta(E)` là fraction task trong episode có chia sẻ target file với task khác; `rho(E)` là mật độ cạnh overlap trong induced H subgraph theo `2 * induced_overlap_edges / (N * (N - 1))`. Các distribution/saturation result không được gọi là calibration outcome.

### C. Kết quả

| Chỉ số | Giá trị | Đơn vị/phạm vi thống kê | Diễn giải |
|---|---:|---|---|
| Calibration pilot | 12 | repositories; 4/stratum | Pilot để quan sát structural distribution, không có outcome signal. |
| Calibration episode plan | 300 | plan rows | Kế hoạch calibration; không phải số episode duy nhất của toàn bộ benchmark. |
| Calibration `delta` median | 0.5 / 0.75 / 0.875 / 0.9375 / 0.984375 | N=4/8/16/32/64; 768 episodes/N | Median tăng theo N trong pilot; không phải ngưỡng risk. |
| Feasibility repositories | 64 / 64 | selected / processed | Phạm vi frozen64 của structural run. |
| Random-null attempts | 500 | random episodes cho mỗi feasible repo/N | Chỉ lưu summary theo repo/N; không có task IDs. |
| Estimated constructable `delta` median | 1.0 / 1.0 / 0.625 / 0.265625 / 0.09375 | N=4/8/16/32/64 | Saturation analysis; không phải observed outcome. |
| Median random-null `delta` IQR | 0.25 / 0.25 / 0.125 / 0.0625 / 0.015625 | N=4/8/16/32/64 | Null distribution trong structural audit. |
| Median `rho` range | 1 / 1 / 0.87917 / 0.89012 / 0.75347 | estimated constructable range; N=4/8/16/32/64 | `rho` là diagnostic phụ, không thay thế `delta`. |
| Focused region `[0.45,0.55)` support | 52 / 49 / 36 / 26 / 13 | repositories trên frozen64; N=4/8/16/32/64 | Không đạt reference khoảng 20 ở N=64 trong run này. |
| Initial region `[0.75,0.80)` support | 52 / 52 / 49 / 40 / 26 | repositories trên frozen64; N=4/8/16/32/64 | Có support theo run initial, nhưng không đủ để chứng minh ba vùng absolute chung. |

### D. Vấn đề và giới hạn

* **Lỗi kỹ thuật:** Calibration manifest có trạng thái `CALIBRATION_EXECUTION_HARNESS_MISSING`; `threshold_candidate_analysis.json` ghi methods chưa áp dụng và N-dependent thresholds là `UNKNOWN`. Ảnh hưởng: chưa thể liên hệ delta với risk/outcome. Điểm chưa xác định: chưa có harness để chạy tín hiệu outcome trong artifact.
* **Giới hạn tài nguyên:** Feasibility search dùng bounded starts/swaps/frontier như manifest; failure to find witness trong bounded search không tự chứng minh impossibility. Ảnh hưởng: “không có support” phải đọc là không có witness hợp lệ trong phạm vi tìm kiếm, trừ khi artifact có certificate riêng.
* **Vấn đề thiết kế nghiên cứu:** Calibration pilot chỉ 12 repository và random-null chỉ là summary; không được cộng với guided witnesses hoặc suy ra workload task count. `delta` có giá trị rời rạc, đặc biệt ở N nhỏ, nên absolute range không tự tương đương giữa các N.
* **Vấn đề thiết kế nghiên cứu:** `rho` và H overlap là chỉ số cấu trúc. Không có bằng chứng trong run này cho conflict, completion delay, test failure hoặc PACT success.

### E. Kết luận và bước tiếp theo

**Điều đã được dữ liệu xác nhận**

* Có structural evidence về phân phối và khả năng đạt một số vùng `delta`/`rho` trên frozen64 ở các N đã nêu.
* Support phụ thuộc N; focused `[0.45,0.55)` giảm xuống 13/64 ở N=64 trong initial focused run.
* Calibration outcome chưa chạy vì execution harness thiếu.

**Điều chưa đủ bằng chứng để kết luận**

* Chưa thể kết luận vùng delta nào là LOW/MEDIUM/HIGH về mặt rủi ro hệ thống.
* Chưa thể gọi bounded search failure là infeasible tuyệt đối hoặc gọi random-null là baseline workload.

**Việc cần thực hiện hoặc cần xin ý kiến GVHD**

* Chốt có tiếp tục theo đuổi outcome calibration hay chuyển `delta` thành biến liên tục trong phân tích.
* Nếu tiếp tục, cần bổ sung execution harness và định nghĩa outcome/threshold trước khi gọi calibration là hoàn tất.
* Khi xây workload, ghi rõ N, target delta, actual achieved delta, construction method và seed trong manifest.

### F. Nguồn đối chiếu

* [`artifact/interaction_graph_v1/overlap_calibration/calibration_manifest.json`](../../artifact/interaction_graph_v1/overlap_calibration/calibration_manifest.json) — status, pilot, seeds, threshold flags và harness evidence.
* [`artifact/interaction_graph_v1/overlap_calibration/delta_distribution_by_N.json`](../../artifact/interaction_graph_v1/overlap_calibration/delta_distribution_by_N.json) — episode count, median và range theo N.
* [`artifact/interaction_graph_v1/overlap_calibration/threshold_candidate_analysis.json`](../../artifact/interaction_graph_v1/overlap_calibration/threshold_candidate_analysis.json) — execution-blocked status và unknown thresholds.
* [`artifact/interaction_graph_v1/overlap_feasibility/feasibility_manifest.json`](../../artifact/interaction_graph_v1/overlap_feasibility/feasibility_manifest.json) — grid, search configuration, support rule và `STRUCTURAL_ONLY`.
* [`artifact/interaction_graph_v1/overlap_feasibility/saturation_analysis.json`](../../artifact/interaction_graph_v1/overlap_feasibility/saturation_analysis.json) — delta/rho saturation summaries.
* [`artifact/interaction_graph_v1/overlap_feasibility/common_absolute_support.json`](../../artifact/interaction_graph_v1/overlap_feasibility/common_absolute_support.json) — support theo các absolute regions trong initial run.
* [`artifact/interaction_graph_v1/overlap_feasibility/repo_n_random_null.parquet`](../../artifact/interaction_graph_v1/overlap_feasibility/repo_n_random_null.parquet) — random-null summaries, tách khỏi guided evidence.

