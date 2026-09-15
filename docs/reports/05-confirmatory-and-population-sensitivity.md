# Confirmatory overlap và population sensitivity

* Thời điểm chạy hoặc khoảng thời gian: Confirmatory/adaptive artifacts trong thư mục `overlap_feasibility_confirmatory`; population-129 audit chạy ngày 2026-09-08 UTC; resampling nằm trong population sensitivity artifact.
* Trạng thái: Hoàn tất.
* Phạm vi dữ liệu: Frozen64 và full usable population 129 repository; H structural witnesses cho N = 4/8/16/32/64; không có execution outcome.
* Định danh lần chạy, cấu hình hoặc phiên bản thiết kế nếu có: adaptive targets N=64 là `k/64`, k=52..60; N=32 là `k/32`, k=26..30; population-129 seed `20260912`, 4 workers, wall budget 1200 giây; screen `starts=4, swaps=2, frontier=128`, strong `starts=8, swaps=4, frontier=256`.

### A. Mục tiêu

Kiểm tra liệu các vùng overlap candidate có còn support khi search được mở rộng, khi chuyển từ frozen64 sang 129 repository usable, và khi re-sample frozen stratum 21/21/22. Mục tiêu là đánh giá độ bền của structural support, không xác nhận tác động thực nghiệm của overlap.

### B. Dữ liệu đầu vào và phương pháp

Một confirmatory run trước đó dừng runtime với `INCONCLUSIVE_RUNTIME_STOP`; các target cells đã công bố là 0. Adaptive run sau đó dùng checkpoint theo repository/N/target delta và hoàn tất các target grids nêu ở metadata. Population sensitivity thêm 65 repository vào frozen64; random resampling tạo 10.000 mẫu giữ 21 SMALL, 21 MEDIUM, 22 LARGE. Population-129 audit revalidate old witness IDs, thêm 9.472 valid candidates, loại random-null khỏi witness source và deduplicate theo episode identity.

Các count dưới đây được giữ theo đúng đơn vị: attempt log lines, witness rows trước/sau dedup, unique episodes, và repository support không được hoán đổi cho nhau.

### C. Kết quả

| Chỉ số | Giá trị | Đơn vị/phạm vi thống kê | Diễn giải |
|---|---:|---|---|
| Confirmatory run trước | `INCONCLUSIVE_RUNTIME_STOP` | N=32/64; target .8–.95 | Không có completed cells được publish; chưa phải kết quả “không support”. |
| Adaptive N=64 | 513 | completed target cells | Target `k/64`, k=52..60; 57/64 repository feasible ở N=64. |
| Adaptive N=32 | `n32_executed=true`; 5 target values | N=32 targets `0.8125, 0.84375, 0.875, 0.90625, 0.9375` | Summary không ghi riêng tổng số completed cells; không tự điền số cell. |
| Adaptive support `[0.80,0.85)` | 30/64 | repositories / frozen64; N=64 | Tăng từ 8 trong run trước lên 30 trong adaptive run. |
| Adaptive support `[0.85,0.90)` | 35/64 | repositories / frozen64; N=64 | Tăng từ 8 lên 35. |
| Adaptive support `[0.90,0.95)` | 44/64 | repositories / frozen64; N=64 | Tăng từ 17 lên 44. |
| Cùng các vùng adaptive tại N=32 | 44 / 47 / 52 | repositories / frozen64; ba vùng theo thứ tự trên | Support theo N khác N=64; không tạo common region cho mọi N. |
| Population-129 A `[0.45,0.55)` | 107/129, 96/129, 71/127, 47/120, 26/108 | repository support; N=4/8/16/32/64 | Mẫu số là số repository feasible ở từng N, không luôn là 129. |
| Frozen64 A tại N=64 | 13/57 = 22.8% | repository support / feasible frozen64 | So sánh cùng vùng A; không cộng với population-129 numerator. |
| Stratified resampling | 10.000 | resamples giữ 21/21/22 | Không có resample nào support A ở N=64 đạt `>=20`. |
| A tại N=64 trong resampling | median 13; p10=11; p90=15; p95=16; min–max 8–19 | repository support trên mỗi resample | Đây là phân phối support, không phải 10.000 episode hoặc task pool. |
| Population-129 search log | 15.296 | attempt records/lines; 4.944.747 bytes | Per-attempt log; không phải số episode duy nhất. |
| Population-129 verified witnesses | 14.856 → 11.949 | rows trước dedup → unique episode witnesses | 9.472 new valid + 5.384 old valid trước dedup; random-null không nhập. |

Bảng support theo tier của population-129 audit:

| N | Tier | Feasible repos | Có ≥1 verified witness | Có ≥6 verified witnesses | Không có verified witness |
|---:|---|---:|---:|---:|---:|
| 4 | LOW | 129 | 101/129 | 35/129 | 28/129 |
| 4 | MED | 129 | 107/129 | 18/129 | 22/129 |
| 4 | HIGH | 129 | 129/129 | 82/129 | 0/129 |
| 8 | LOW | 129 | 84/129 | 73/129 | 45/129 |
| 8 | MED | 129 | 101/129 | 80/129 | 28/129 |
| 8 | HIGH | 129 | 129/129 | 82/129 | 0/129 |
| 16 | LOW | 127 | 60/127 | 55/127 | 67/127 |
| 16 | MED | 127 | 84/127 | 73/127 | 43/127 |
| 16 | HIGH | 127 | 127/127 | 90/127 | 0/127 |
| 32 | LOW | 120 | 36/120 | 34/120 | 84/120 |
| 32 | MED | 120 | 60/120 | 55/120 | 60/120 |
| 32 | HIGH | 120 | 120/120 | 92/120 | 0/120 |
| 64 | LOW | 108 | 19/108 | 18/108 | 89/108 |
| 64 | MED | 108 | 34/108 | 32/108 | 74/108 |
| 64 | HIGH | 108 | 108/108 | 93/108 | 0/108 |

### D. Vấn đề và giới hạn

* **Lỗi kỹ thuật:** Confirmatory run đầu tiên dừng runtime và có 0 completed cells; adaptive run sau đã complete. Hai run không được ghép thành một tổng hợp. Điểm chưa xác định: không có bằng chứng để diễn giải số 0 của run đầu là infeasible.
* **Giới hạn tài nguyên:** Population-129 search dùng bounded screen/strong search và wall budget 1200 giây. Không đạt witness trong bounded search chỉ là thiếu evidence trong phạm vi tìm kiếm, trừ khi artifact có certificate; không gọi là task invalid.
* **Vấn đề thiết kế nghiên cứu:** High tier có support rộng hơn Low/Med và support thay đổi mạnh theo N; điều này cho thấy tier absolute không đồng nhất giữa N. Kết quả không đo outcome nên không thể nói HIGH là “rủi ro cao”.
* **Vấn đề thiết kế nghiên cứu:** Resampling giữ đúng strata nhưng không tạo lại một population độc lập không trùng dữ liệu; summaries resampling không được cộng vào population witness hoặc task pool.
* **Vấn đề thiết kế nghiên cứu:** Population-129 audit ghi LOW/MED/HIGH theo structural tier labels; `G_used=false`, không có conflict/delay/failure/success outcome.

### E. Kết luận và bước tiếp theo

**Điều đã được dữ liệu xác nhận**

* Adaptive search làm tăng số frozen64 repository có witness trong các vùng [.80,.95), nhưng support vẫn phụ thuộc N.
* Population-129 audit xác nhận HIGH có support rộng hơn, trong khi LOW/MED thay đổi theo N và population; mẫu số đã được ghi theo số repository feasible.
* Frozen64 A tại N=64 gần population rate trong artifact và resampling không đạt support >=20 trong bất kỳ mẫu nào.

**Điều chưa đủ bằng chứng để kết luận**

* Chưa thể kết luận ba tier absolute là ba điều kiện thí nghiệm tương đương, càng không thể kết luận quan hệ với outcome hệ thống.
* Chưa thể coi các witness rows là 14.856 episode duy nhất; sau dedup source báo cáo 11.949 unique episode witnesses trong population-129 audit.

**Việc cần thực hiện hoặc cần xin ý kiến GVHD**

* Xác nhận có dừng tìm kiếm common absolute tiers và chuyển sang continuous `delta` + N-conditioned coverage hay không.
* Nếu dùng witness cho benchmark, chọn một run/scope, áp dụng quy tắc dedup đã chốt và ghi manifest episode-level; không trộn old run, adaptive run, random-null và resampling.
* Chỉ bắt đầu outcome comparison sau khi execution harness và final workload đã được freeze.

### F. Nguồn đối chiếu

* [`artifact/interaction_graph_v1/overlap_feasibility_confirmatory/confirmatory_manifest.json`](../../artifact/interaction_graph_v1/overlap_feasibility_confirmatory/confirmatory_manifest.json) — run bị dừng, target grid, completed-cell status.
* [`artifact/interaction_graph_v1/overlap_feasibility_confirmatory/adaptive_confirmatory_manifest.json`](../../artifact/interaction_graph_v1/overlap_feasibility_confirmatory/adaptive_confirmatory_manifest.json) — adaptive targets, search configuration và completion.
* [`artifact/interaction_graph_v1/overlap_feasibility_confirmatory/adaptive_confirmatory_summary.json`](../../artifact/interaction_graph_v1/overlap_feasibility_confirmatory/adaptive_confirmatory_summary.json) — support counts và gains theo N/region.
* [`artifact/interaction_graph_v1/overlap_feasibility_confirmatory/n32_surviving_bin_results.parquet`](../../artifact/interaction_graph_v1/overlap_feasibility_confirmatory/n32_surviving_bin_results.parquet) — N=32 surviving-bin output; tổng completed cells không được suy ra nếu summary không ghi.
* [`artifact/interaction_graph_v1/overlap_population_sensitivity/population_sensitivity_manifest.json`](../../artifact/interaction_graph_v1/overlap_population_sensitivity/population_sensitivity_manifest.json) — 129/64/65 populations, cells và resampling scope.
* [`artifact/interaction_graph_v1/overlap_population_sensitivity/stratified_resampling_64.parquet`](../../artifact/interaction_graph_v1/overlap_population_sensitivity/stratified_resampling_64.parquet) — resampling output; không có nghĩa là task pool.
* [`artifact/interaction_graph_v1/overlap_population129_audit/audit_report.md`](../../artifact/interaction_graph_v1/overlap_population129_audit/audit_report.md) — audit scope, support tables, provenance và outcome boundary.
* [`artifact/interaction_graph_v1/overlap_population129_audit/verification_summary.json`](../../artifact/interaction_graph_v1/overlap_population129_audit/verification_summary.json) — invalid rows, dedup counts, wall time và source verification.
* [`artifact/interaction_graph_v1/overlap_population129_audit/search_execution_log.jsonl`](../../artifact/interaction_graph_v1/overlap_population129_audit/search_execution_log.jsonl) — per-attempt fields `repo`, `N`, `tier`, `target_m`, `status`, `accepted`, `achieved_delta` và runtime.
