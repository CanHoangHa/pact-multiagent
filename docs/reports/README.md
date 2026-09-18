# Báo cáo chuẩn hóa PACT

Trang này tổng hợp các log, audit report, summary và artifact kết quả đang có trong repository. Các báo cáo được viết lại theo cùng một cấu trúc để GVHD có thể đối chiếu phạm vi, định danh lần chạy, số liệu và vấn đề còn mở.

Phạm vi rà soát này chỉ đọc và chuẩn hóa nguồn hiện có. Không pipeline đào dữ liệu, benchmark, calibration hoặc thí nghiệm PACT nào được chạy lại; log và artifact gốc trong `artifact/` được giữ nguyên.

## Báo cáo

| Báo cáo | Trạng thái tổng quát | Kết quả chính | Vấn đề cần theo dõi |
|---|---|---|---|
| [01. Nguồn dữ liệu và quần thể](01-data-provenance-and-population.md) | Hoàn tất một phần | Các bản ghi nguồn và quần thể SWE-Smith, Merge-Bench, TravisTorrent đã được kiểm kê | Mismatch giữa population trong proposal, normalized output và snapshot Git; size scan SWE-Smith thiếu 2 repository |
| [02. Chuẩn hóa và curation](02-normalization-and-curation.md) | Hoàn tất một phần | `normalization_audit` có `all_checks_pass=true`; Python curation có 50.902 rows | Merge-Bench không đủ provenance để replay; một số count là rows/build-jobs chứ không phải đối tượng duy nhất |
| [03. Frozen selection và đồ thị H](03-frozen-selection-and-graph-h.md) | Hoàn tất một phần | Frozen64 và H có 25.806 nodes, 826.744 edges | Task pool 3.000 chưa frozen; H không phải Interaction Graph G; numeric threshold chưa được đặc tả trong design ban đầu |
| [04. Calibration và feasibility overlap](04-overlap-calibration-and-feasibility.md) | Hoàn tất một phần | Structural feasibility và delta/rho audits đã có cho N = 4, 8, 16, 32, 64 | Calibration outcome bị chặn vì thiếu execution harness; các phân phối hiện có không phải evidence về conflict/delay |
| [05. Confirmatory và population sensitivity](05-confirmatory-and-population-sensitivity.md) | Hoàn tất | Adaptive search, population-129 audit và resampling đã có | Không có kết quả outcome; không được suy ra ngưỡng LOW/MED/HIGH chung từ structural support |
| [06. Threshold audit và trạng thái protocol](06-threshold-audit-and-protocol-status.md) | Hoàn tất một phần | Công thức LOW/MED/HIGH và các audit delta đã được ghi rõ | Global absolute-delta design bị unsupported; amendment còn chờ team/GVHD; quantile là sensitivity/candidate |
| [07. Benchmark design và task freeze](07-benchmark-design-and-task-freeze.md) | Hoàn tất một phần | Có candidate design mới nhất `45b87c...`; verification structural PASS | `CANDIDATE_REQUIRES_BUDGET_DECISION`; shortfall N=32 LOW và N=64 LOW/MED; final task pool chưa frozen |
| [08. Merge-Bench và replay](08-mergebench-and-replay-status.md) | Hoàn tất một phần / bị chặn ở provenance bridge | Official release 12.331 cases và smoke reproduction đã được kiểm tra | 0 case có provenance đủ để gán vào frozen64; replay eligibility normalized = 0 |
| [09. TravisTorrent và delay calibration](09-travistorrent-and-delay-calibration.md) | Hoàn tất một phần | Raw file integrity PASS; normalized jobs/builds/projects có manifest | Production delay calibration chưa hoàn tất; proposal count và observed count khác phạm vi |
| [10. Git-history và Interaction Graph G](10-git-history-and-interaction-graph-g.md) | Hoàn tất một phần | Frozen64 history extraction `complete`, conservation check `PASS` | Đây chưa phải production G cho workload cuối; IMPORT/CALL/COVERAGE và G gắn với 3.000 task chưa có |
| [11. Đóng critical P0 trước pilot](11-pre-pilot-p0-closure.md) | Hoàn tất phần code; chưa pilot-ready | 26 commit, candidate smoke 216/216 cell và resume byte-stable | Full suite còn 2 lỗi do artifact ngoài nhánh; package handoff và Docker live preflight chưa hoàn tất |

Template dùng cho các báo cáo tiếp theo: [TEMPLATE.md](TEMPLATE.md).

## Các điểm đã được xác nhận ở mức nguồn

* SWE-Smith normalized output có 59.136 rows; Python-curated output có 50.902 rows trên 131 repository và 131 commit identifiers theo curation artifact. Đây là các phạm vi khác nhau, không cộng lại.
* Frozen selection dùng 129 repository usable sau khi loại `tobymao/sqlglot` và `vi3k6i5/flashtext`; frozen set có 64 repository với phân tầng SMALL/MEDIUM/LARGE là 21/21/22.
* Đồ thị H được định nghĩa bởi `target_files(i) ∩ target_files(j) != empty`; nó phục vụ workload overlap. Interaction Graph G là đồ thị tài nguyên/co-change và phải được báo cáo riêng.
* `delta(E)` và `rho(E)` hiện có là chỉ số cấu trúc. Repository chưa có outcome đủ để kết luận về conflict, build/test failure, retry, completion delay hay episode success.
* Merge-Bench official release có 12.331 cases, nhưng artifact coverage frozen64 ghi nhận 0 case có thể gán provenance cho frozen64. Giá trị 0 này không có nghĩa official release không có case.

## Vấn đề cần GVHD xác nhận


## Nguồn chưa thể chuẩn hóa thành kết quả nghiên cứu

* Các proposal hoặc recommendation không có execution outcome chỉ được ghi như đề xuất, không phải quyết định đã chốt.
* Các `repo_n_random_null.parquet`, random-null summaries và resampling summaries không có cùng định danh episode/task với guided witnesses; không gộp vào task pool.
* Merge-Bench candidate provenance, orchestration forensic và smoke/pilot no-match là các bằng chứng khác scope; chưa tạo được mapping case-level chính thức.
* Các file Parquet lớn được dẫn bằng đường dẫn và trường/mục tương ứng; không chép nguyên dữ liệu vào báo cáo chính.
* TravisTorrent raw payload được `raw_data_audit.json` tham chiếu nhưng không có trong checkout hiện tại; báo cáo chỉ chuẩn hóa metadata/normalized evidence và ghi rõ giới hạn này.
