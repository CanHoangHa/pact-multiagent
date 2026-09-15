# TravisTorrent và delay calibration

* Thời điểm chạy hoặc khoảng thời gian: Raw-data audit/normalization ngày 2026-09-01; source version `article-19314170-v1`, file modified 2022-03-06T18:16:45Z theo source manifest.
* Trạng thái: Hoàn tất một phần.
* Phạm vi dữ liệu: TravisTorrent raw CI build-job CSV, normalized jobs/builds/projects; role được ghi là `ci_delay_calibration`.
* Định danh lần chạy, cấu hình hoặc phiên bản thiết kế nếu có: `dataset_id=figshare:19314170`; DOI `10.6084/m9.figshare.19314170.v1`; raw file SHA `d04ad99ddfb2220ca8d7e7fdae63820a853d2b4a022705d46550691471fee0dc`; calibration targets `alpha_r`, `beta_r`, `C_max`, `SD_d`.

### A. Mục tiêu

Chuẩn bị nguồn dữ liệu CI để hiệu chuẩn completion delay/capacity theo repository. README ghi một mô hình dự kiến dạng `d_r(k) = a_r*k + b_r`; đây là vai trò/proposal của dataset, không phải hệ số đã được fit trong artifact hiện có.

### B. Dữ liệu đầu vào và phương pháp

Raw source là `final-2017-01-25.csv.gz`. Raw audit ghi `tr_duration`, project IDs và job-level fields; loại rows thiếu project hoặc duration trong normalized job eligibility. Build-level table gom các eligible job rows cùng `tr_build_id` và dùng `max(tr_duration)` làm duration; job-level normalized output vẫn là nguồn chi tiết/lossless. Era được chia `early<=2014`, `middle=2015`, `late>=2016`; project size dùng tertiles của `max(gh_repo_num_commits)`, với thresholds `[642,2249]` trong normalization manifest.

Raw curation proposal ghi stratified sample theo project size và era, planned sample size 50.000, expected population builds 2.640.825 và target fields `alpha_r`, `beta_r`, `C_max`, `SD_d`. Các giá trị này không được đổi thành kết quả calibration nếu chưa có fit/output tương ứng.

### C. Kết quả

| Chỉ số | Giá trị | Đơn vị/phạm vi thống kê | Diễn giải |
|---|---:|---|---|
| Raw TravisTorrent rows | 3.881.992 | job rows trong `final-2017-01-25.csv.gz` | Đơn vị là job row, không phải build duy nhất. |
| Eligible normalized job rows | 3.878.783 | job rows | Rule: non-missing project và `tr_duration`. |
| Excluded rows | 3.209 / 3.881.992 | rows / raw rows | Raw audit ghi missing duration fraction `0.0008266374582946075`; không tự gọi là task invalid. |
| Distinct projects | 948 | project IDs | Project-level normalized output có 948 rows. |
| Normalized build rows | 925.400 | build rows | Derived bằng `max tr_duration` theo `tr_build_id`. |
| Validation distinct non-empty `tr_build_id` | 925.897 | distinct IDs trong validation finding | Khác phạm vi/logic count với normalized build output; chưa được tự chọn một giá trị. |
| Proposal expected population | 2.640.825 | expected builds trong raw curation proposal | Proposal value; không phải observed normalized count. |
| Planned sample size | 50.000 | proposal rows/builds | Kế hoạch curation, chưa phải sample đã chạy trong report này. |
| Era rule | early / middle / late | `<=2014` / `2015` / `>=2016` | Configuration trong normalization manifest. |
| Project-size thresholds | `[642,2249]` | tertiles của max `gh_repo_num_commits` | Strata rule; không phải delay estimate. |
| Production delay coefficients | Không có thông tin trong nguồn | `a_r`, `b_r`, `C_max`, `SD_d` | Không tìm thấy artifact fit/calibration output trong giới hạn rà soát. |

### D. Vấn đề và giới hạn

* **Lỗi kỹ thuật:** Raw file và source checksum pass, malformed rows bằng 0 theo raw audit. Không có lỗi integrity được ghi. Tuy nhiên, validation finding ghi 925.897 distinct non-empty `tr_build_id`, trong khi normalization manifest ghi 925.400 build rows; nguyên nhân chưa được xác minh.
* **Giới hạn tài nguyên:** Nguồn hiện có raw/normalized tables và metadata; chưa có output fit coefficients hoặc production execution log. Ảnh hưởng: chưa thể đánh giá delay model, capacity hay SD của delay.
* **Vấn đề thiết kế nghiên cứu:** 3.881.992 job rows, 925.400 normalized build rows, 925.897 distinct IDs và 2.640.825 proposal expected builds không cùng sampling unit. Tỷ lệ/so sánh giữa chúng chỉ hợp lệ sau khi chốt định nghĩa và filter.
* **Vấn đề thiết kế nghiên cứu:** `d_r(k) = a_r*k + b_r` là mô hình ví dụ/proposal được README nêu; chưa có bằng chứng coefficients đã được ước lượng hoặc được phê duyệt dùng trong benchmark.
* **Vấn đề tìm kiếm:** Trong phạm vi `artifact` đã rà soát, chưa tìm thấy file result riêng cho delay fit/calibration. Điều này chỉ có nghĩa “không tìm thấy trong giới hạn tìm kiếm”, không phải khẳng định không tồn tại ở mọi branch hoặc ngoài repository.

### E. Kết luận và bước tiếp theo

**Điều đã được dữ liệu xác nhận**

* TravisTorrent raw file có integrity pass; normalized job/build/project outputs và aggregation rule đã được ghi.
* Dataset được gắn role `ci_delay_calibration`, nhưng artifact README/state table ghi production delay calibration `NOT COMPLETE`.

**Điều chưa đủ bằng chứng để kết luận**

* Chưa thể kết luận hệ số `a_r`, `b_r`, `C_max`, `SD_d` hoặc delay distribution đã được calibration.
* Chưa thể chọn 925.400, 925.897 hay 2.640.825 làm build population duy nhất khi chưa reconcile scope.

**Việc cần thực hiện hoặc cần xin ý kiến GVHD**

* Chốt sampling unit (job/build/project), filter duration và quy tắc aggregate trước khi fit.
* Xác nhận stratification theo era/project size và planned sample 50.000 có còn thuộc thiết kế được duyệt hay chỉ là proposal.
* Chạy/ghi một calibration artifact riêng sau khi protocol/harness được phê duyệt; lưu coefficients, mẫu số, fit scope và uncertainty, không sửa raw/normalized source.

### F. Nguồn đối chiếu

* [`artifact/data/metadata/raw_data_audit.json`](../../artifact/data/metadata/raw_data_audit.json) — TravisTorrent raw rows, missing duration, project count, integrity, proposal targets và DOI.
* [`artifact/data/metadata/normalization_manifest.json`](../../artifact/data/metadata/normalization_manifest.json) — paths, normalized rows, job/build/project rules, era, project-size thresholds và warnings.
* [`artifact/data/metadata/normalization_audit.json`](../../artifact/data/metadata/normalization_audit.json) — output checksums và audit status.
* [`artifact/data/metadata/raw_data_audit.json`](../../artifact/data/metadata/raw_data_audit.json) — source file path, checksum and manifest reference. Raw TravisTorrent payload itself is not present in the current checkout; see Section D.
* [`artifact/data/metadata/validation_findings.json`](../../artifact/data/metadata/validation_findings.json) — mismatch giữa proposal và observed Travis counts.
* [`artifact/README.md`](../../artifact/README.md) — delay-calibration role, example model và state `NOT COMPLETE`.
