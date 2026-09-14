# Chuẩn hóa dữ liệu và curation

* Thời điểm chạy hoặc khoảng thời gian: Normalization manifest/audit ngày 2026-09-01; Python curation ngày 2026-09-04.
* Trạng thái: Hoàn tất một phần.
* Phạm vi dữ liệu: Các output normalized của SWE-Smith, Merge-Bench và TravisTorrent; bảng `repositories` và `required_commits`.
* Định danh lần chạy, cấu hình hoặc phiên bản thiết kế nếu có: schema `pact.normalization-audit/v1`; version `pact.normalization/v1`; curation `pact.swesmith-python/v1`; runtime `pyarrow=25.0.1` theo normalization manifest.

### A. Mục tiêu

Đưa các nguồn khác nhau về schema và lineage nhất quán, đồng thời ghi rõ rule eligibility, exclusion và derivation để các bước lấy mẫu sau có thể đối chiếu ngược về source record.

### B. Dữ liệu đầu vào và phương pháp

Raw data được giữ read-only. Normalizer sinh Parquet Zstandard và giữ các trường định danh `dataset_id`, `source_version`, `source_record_id`, `derivation_version` theo labeling policy. SWE-Smith eligibility yêu cầu repository, short base commit, target files và `FAIL_TO_PASS`; target files lấy từ b-side paths trong diff header. Merge-Bench replay chỉ eligible nếu release có repository/file/merge provenance. TravisTorrent giữ job-level rows nếu có project và `tr_duration`; build duration là `max(tr_duration)` trên các eligible job rows có cùng `tr_build_id`; project size dùng tertiles của `max(gh_repo_num_commits)`.

Python curation chọn rows có target-file extension thuộc Python; source không cho phép suy ra nhãn thiếu thành nhãn hợp lệ. Merge-Bench normalization vẫn tạo normalized release rows nhưng không tạo historical replay-eligible rows.

### C. Kết quả

| Chỉ số | Giá trị | Đơn vị/phạm vi thống kê | Diễn giải |
|---|---:|---|---|
| Normalization audit | `all_checks_pass=true` | 7 output datasets | Uniqueness checks và `required_commits` foreign-key check pass theo audit. |
| SWE-Smith normalized | 59.136 | rows; SHA `d0bedea95a4253e4e24956990517b3d74bcd4fa2bd5c850515e46b40f7b225ef` | 59.136/59.136 rows eligible theo manifest. |
| SWE-Smith Python-curated | 50.902 | rows; output SHA `3642ac606fb56cb23fa41bd46431e85ecaa1797c156faec34fd71d96ca9d08c0` | Curation theo `language == python` từ target-file extensions; 131 repositories. |
| Merge-Bench normalized | 12.331 | release rows; 12.317 normalization-eligible | 12.069 distinct content rows; 262 duplicate rows trong release normalization. |
| Merge-Bench replay eligibility | 0 | rows/cases có provenance replay | Rule loại khi thiếu repository/file/merge provenance; không đồng nghĩa release không có case. |
| TravisTorrent jobs | 3.881.992 / 3.878.783 | total / eligible job rows | 3.209 rows bị loại theo rule missing project hoặc `tr_duration`. |
| TravisTorrent builds | 925.400 | derived build rows | Aggregation theo `tr_build_id`; job-level vẫn là nguồn lossless normalized. |
| TravisTorrent projects | 948 | project rows | Project-level summary sau normalization. |
| Required commits | 222 | rows, foreign-key pass | Bảng commit yêu cầu được kiểm tra liên kết trong normalization audit. |

### D. Vấn đề và giới hạn

* **Lỗi kỹ thuật:** Không có lỗi integrity/uniqueness nào được ghi trong `normalization_audit.json` (`all_checks_pass=true`). Tuy nhiên, Merge-Bench replay eligibility bằng 0 vì thiếu provenance trong input release; đây là giới hạn dữ liệu/provenance, không phải kết luận không có merge replay.
* **Giới hạn tài nguyên:** `swe_smith_restore_audit.json` ghi raw bytes 277.767.206 và 11 shards; nguồn không ghi một lần chạy pipeline mới trong phạm vi báo cáo này. Không có thông tin trong nguồn về chi phí đầy đủ của mọi bước downstream.
* **Vấn đề thiết kế nghiên cứu:** `travis_builds.parquet` là bảng derived với rule `max tr_duration`; không được trộn số build rows với job rows. `MergeBench` normalized release rows cũng không được gọi là replay cases có lịch sử khi provenance eligibility bằng 0.
* **Vấn đề thiết kế nghiên cứu:** Curation Python là một view subset của normalized SWE-Smith, không phải một dataset độc lập để cộng vào 59.136. Proposal approximation 50k/128 được ghi là matching Python population trong curation artifact, nhưng validation finding yêu cầu reconcile với observed pinned population.

### E. Kết luận và bước tiếp theo

**Điều đã được dữ liệu xác nhận**

* Normalization outputs có audit `all_checks_pass=true`; rules và checksums được ghi trong manifest/audit.
* Lineage policy yêu cầu giữ source fields và không tự biến unknown thành valid label.
* Merge-Bench normalized output có 0 replay-eligible rows theo rule hiện tại; TravisTorrent job-level là nguồn chi tiết còn build-level là derived summary.

**Điều chưa đủ bằng chứng để kết luận**

* Chưa đủ provenance để tái dựng Merge-Bench case về repository, merge commit, file và parent commit.
* Chưa đủ bằng chứng để chọn build population 925.400 hay 925.897 cho manuscript khi validation findings dùng khái niệm `distinct non-empty tr_build_id` khác output manifest.

**Việc cần thực hiện hoặc cần xin ý kiến GVHD**

* Giữ nguyên normalized outputs, nhưng chốt rõ sampling unit và tên trường dùng trong manuscript.
* Nếu cần historical Merge-Bench replay, phải có provenance bridge độc lập và audit lại; không suy ra từ CSV repository-selection.
* Khi dùng TravisTorrent, báo cáo riêng `travis_jobs.parquet` và `travis_builds.parquet`, cùng rule aggregation.

### F. Nguồn đối chiếu

* [`artifact/NORMALIZATION.md`](../../artifact/NORMALIZATION.md) — nguyên tắc deterministic normalization, output names và lineage.
* [`artifact/data/metadata/normalization_manifest.json`](../../artifact/data/metadata/normalization_manifest.json) — rules, paths, schemas, counts, exclusions và warnings.
* [`artifact/data/metadata/normalization_audit.json`](../../artifact/data/metadata/normalization_audit.json) — `all_checks_pass`, counts, checksums, uniqueness và foreign-key checks.
* [`artifact/data/metadata/labeling_policy.json`](../../artifact/data/metadata/labeling_policy.json) — raw immutability, unknown handling và source lineage fields.
* [`artifact/data/metadata/swe_smith_python_curation.json`](../../artifact/data/metadata/swe_smith_python_curation.json) — Python curation rule, rows và output checksum.
* [`artifact/data/metadata/swe_smith_restore_audit.json`](../../artifact/data/metadata/swe_smith_restore_audit.json) — restore/row/hash consistency.
* [`artifact/data/metadata/validation_findings.json`](../../artifact/data/metadata/validation_findings.json) — các điểm cần manuscript reconciliation.
