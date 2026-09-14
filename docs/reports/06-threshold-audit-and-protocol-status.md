# Threshold audit và trạng thái overlap protocol

* Thời điểm chạy hoặc khoảng thời gian: Threshold audit và các overlap audit trong `artifact/interaction_graph_v1`; thời điểm từng method nằm trong `source_method_inventory.csv`. Population-129 protocol audit cập nhật 2026-09-08 UTC; candidate design mới nhất tạo 2026-09-09 UTC.
* Trạng thái: Hoàn tất một phần.
* Phạm vi dữ liệu: Frozen64 H, các guided witness artifacts, random-null summaries và resampling summaries; không có outcome execution.
* Định danh lần chạy, cấu hình hoặc phiên bản thiết kế nếu có: Threshold audit source version `ea6d7173829c7ec8fa16c22055699ff2e918809a7`; H `826.744` edges/`25.806` nodes; design candidate hiện tại `45b87c7246e848f671a390e5dfd7802eae86b6aa3dc91cca19d51169b673a4a4`.

### A. Mục tiêu

Kiểm tra cách các nhãn LOW/MEDIUM/HIGH được tạo từ overlap delta, đánh giá consistency theo N và population, rồi tách phần dữ liệu đã audit khỏi phần recommendation cần team/GVHD quyết định.

### B. Dữ liệu đầu vào và phương pháp

Threshold audit dùng H target-file graph và các episode/witness đã có. Với `m` là số task overlap theo định nghĩa của source audit, các nhãn cấu trúc được ghi là:

* LOW: `3m < N`;
* MEDIUM: `N <= 3m < 2N`;
* HIGH: `3m >= 2N`.

Đây là nhãn theo công thức structural, không phải nhãn risk được hiệu chuẩn bằng outcome. `delta(E)` và `rho(E)` vẫn được lưu riêng. Audit inventory tách initial constructability, feasibility extreme/intermediate, confirmatory, half-region, random-null, calibration, population-guided và resampling; các nguồn không được cộng chỉ vì cùng chứa từ “threshold”.

### C. Kết quả

| Chỉ số | Giá trị | Đơn vị/phạm vi thống kê | Diễn giải |
|---|---:|---|---|
| H used by threshold audit | 25.806 / 826.744 / 64 | nodes / edges / repositories | H target-file overlap; G không được dùng cho metric này. |
| Threshold audit source rows | 4.453 | raw source rows của threshold audit | Không phải số episode duy nhất; source audit dedup riêng. |
| Unique verified episodes | 3.614 | unique episodes trong threshold audit | Dedup theo source audit; không cộng với population-129 unique episodes. |
| Source rows removed by dedup | 839 | threshold-audit rows | `4.453 - 839 = 3.614` theo phạm vi audit này. |
| Invalid rows / mismatches | 0 / 0 | threshold-audit verification | Chỉ xác nhận tính hợp lệ của artifact, không xác nhận outcome. |
| Initial numeric thresholds | Không có | proposal/config của initial benchmark sampling | `LOW/MEDIUM/HIGH` numeric chưa được đặc tả trong design audit ban đầu. |
| Population-129 verdict | common thirds không uniformly supported | N=4/8/16/32/64; 129 usable repos | LOW/MED phụ thuộc N/population; HIGH rộng hơn trong structural audit. |
| Global absolute-delta design | `UNSUPPORTED` | three common LOW/MEDIUM/HIGH regions | Kết luận ở mức support/feasibility, không phải kết luận effect. |
| Quantile sensitivity | q1/q2 theo N | candidate design 45b87c; không thay manifest | Là sensitivity/candidate analysis, chưa phải protocol đã phê duyệt. |

### D. Vấn đề và giới hạn

* **Lỗi kỹ thuật:** Các verification summary của threshold audit ghi `invalid rows=0`, `mismatches=0`; đây là kết quả kiểm tra artifact. Không có lỗi kỹ thuật được dùng để kết luận threshold tốt/xấu.
* **Giới hạn tài nguyên:** Một số search dùng bounded starts/swaps/frontier; “không tìm thấy” chỉ có nghĩa không có evidence trong giới hạn search nếu không có certificate. Calibration còn bị thiếu execution harness.
* **Vấn đề thiết kế nghiên cứu:** Nhãn LOW/MEDIUM/HIGH hiện là partition theo `m` và N, chưa có calibration của conflict/delay/failure/success. Việc gọi chúng là ba “mức rủi ro” sẽ vượt quá bằng chứng.
* **Vấn đề thiết kế nghiên cứu:** Delta absolute có giá trị rời rạc và phân phối thay đổi theo N. Population/resampling audit không ủng hộ một bộ ba absolute regions cùng đủ support trên mọi N; không được biến proposal amendment thành quyết định đã chốt.
* **Vấn đề thiết kế nghiên cứu:** Quantile analysis cho candidate design có thể đổi tier so với absolute labels; trong source có 157 unique episode transitions từ absolute HIGH sang quantile LOW. Đây là bằng chứng hai cách phân loại không đồng nhất, không phải lý do tự động chọn quantile.

### E. Kết luận và bước tiếp theo

**Điều đã được dữ liệu xác nhận**

* Công thức nhãn structural và phạm vi H của threshold audit đã được ghi rõ; verification artifact không có invalid row hoặc mismatch trong phạm vi audit.
* Support của absolute regions thay đổi theo N/population; global three-tier absolute-delta design được README/state table ghi là `UNSUPPORTED`.
* Recommendation hiện có là giữ raw `delta(E)` liên tục, dùng N-conditioned target cho coverage và giữ `rho(E)` như diagnostic phụ.

**Điều chưa đủ bằng chứng để kết luận**

* Chưa có bằng chứng để kết luận LOW/MEDIUM/HIGH tương ứng với mức conflict/delay hoặc causal effect.
* Chưa có quyết định cuối cùng rằng protocol sẽ dùng continuous delta, absolute target hay quantile tier.

**Việc cần thực hiện hoặc cần xin ý kiến GVHD**

* GVHD/team xác nhận amendment protocol và định nghĩa N-conditioned coverage.
* Nếu giữ tier labels, cần định nghĩa rõ chúng là structural design labels hay outcome-calibrated conditions; không dùng cùng tên cho hai nghĩa.
* Sau khi protocol được duyệt, mới freeze task pool và statistical analysis design; không sửa threshold ngược vào source audit cũ.

### F. Nguồn đối chiếu

* [`artifact/interaction_graph_v1/overlap_threshold_audit/verification_summary.json`](../../artifact/interaction_graph_v1/overlap_threshold_audit/verification_summary.json) — H definition, formulas, rows, dedup, validation và H/G distinction.
* [`artifact/interaction_graph_v1/overlap_threshold_audit/source_method_inventory.csv`](../../artifact/interaction_graph_v1/overlap_threshold_audit/source_method_inventory.csv) — scope từng method, rows, task IDs và random-null separation.
* [`artifact/interaction_graph_v1/overlap_threshold_audit/tier_m_distribution.csv`](../../artifact/interaction_graph_v1/overlap_threshold_audit/tier_m_distribution.csv) và [`tier_value_diagnostics.csv`](../../artifact/interaction_graph_v1/overlap_threshold_audit/tier_value_diagnostics.csv) — phân phối m/tier và diagnostics theo N.
* [`artifact/interaction_graph_v1/overlap_threshold_audit/N_tier_support.csv`](../../artifact/interaction_graph_v1/overlap_threshold_audit/N_tier_support.csv) và [`N_tier_intersection.csv`](../../artifact/interaction_graph_v1/overlap_threshold_audit/N_tier_intersection.csv) — support/intersection theo N/tier.
* [`artifact/interaction_graph_v1/overlap_population129_audit/audit_report.md`](../../artifact/interaction_graph_v1/overlap_population129_audit/audit_report.md) — population-129 interpretation boundary.
* [`artifact/interaction_graph_v1/benchmark_sampling/benchmark_sampling_design_audit.json`](../../artifact/interaction_graph_v1/benchmark_sampling/benchmark_sampling_design_audit.json) — initial threshold unspecified status.
* [`artifact/interaction_graph_v1/benchmark_design_v1/45b87c7246e848f671a390e5dfd7802eae86b6aa3dc91cca19d51169b673a4a4/quantile_analysis.md`](../../artifact/interaction_graph_v1/benchmark_design_v1/45b87c7246e848f671a390e5dfd7802eae86b6aa3dc91cca19d51169b673a4a4/quantile_analysis.md) — sensitivity/candidate transition analysis.
* [`artifact/README.md`](../../artifact/README.md) — recommendation and state table, including pending team/GVHD approval.

