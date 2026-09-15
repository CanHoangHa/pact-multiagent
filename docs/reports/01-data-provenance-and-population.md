# Nguồn dữ liệu và quần thể nghiên cứu

* Thời điểm chạy hoặc khoảng thời gian: Raw-data audit và normalization được tạo ngày 2026-09-01; Python curation ngày 2026-09-04; clone/size audit từ 2026-09-01 đến 2026-09-05.
* Trạng thái: Hoàn tất một phần.
* Phạm vi dữ liệu: SWE-Smith, Merge-Bench release, TravisTorrent và các repository Git được dùng để kiểm tra snapshot/quần thể.
* Định danh lần chạy, cấu hình hoặc phiên bản thiết kế nếu có: `pact.raw-data-audit/v1`; `pact.normalization/v1`; Python curation `pact.swesmith-python/v1`; SWE-Smith snapshot revision `ea6d7173829c7ec8fa16c22055699ff2e918809a7`; TravisTorrent `figshare:19314170`, `article-19314170-v1`; Merge-Bench `release_id=271864749`.

### A. Mục tiêu

Xác định dataset, snapshot, repository và quần thể quan sát thực tế trước khi lấy mẫu hoặc xây benchmark. Báo cáo tách riêng số bản ghi, số đối tượng duy nhất, số repository và số snapshot để không biến các count khác đơn vị thành một population chung.

### B. Dữ liệu đầu vào và phương pháp

Nguồn raw được kiểm tra checksum và manifest trước khi normalization. SWE-Smith có 11 shard Parquet; raw audit ghi nhận 59.136 rows và 222 repository/image identifiers. Python curation chọn task có `language == python` theo phần mở rộng của target files, giữ lại source lineage và tạo output 50.902 rows. Git clone audit kiểm tra full history, không shallow/blob filter; repository-size scan dùng `SOURCE_FILE_COUNT_AT_BASE_COMMIT` tại pinned base commit, nhưng chỉ hoàn tất 129/131 repository.

Merge-Bench được kiểm tra theo official release archive và 12 partition; không suy ra historical provenance từ metadata selection. TravisTorrent giữ raw job-level rows; build-level output là phép tổng hợp theo `tr_build_id`, còn project-level output là bảng dự án. Các proposal count được ghi riêng, không dùng để thay thế observed count.

### C. Kết quả

| Chỉ số | Giá trị | Đơn vị/phạm vi thống kê | Diễn giải |
|---|---:|---|---|
| SWE-Smith normalized rows | 59.136 | rows, 11 shards | Population normalized quan sát được; không phải 59.136 repository. |
| SWE-Smith raw repository/image identifiers | 222 | distinct identifiers trong raw audit | Khác với 131 repository sau clone/curation; chưa được tự động xem là cùng một khóa. |
| SWE-Smith Python curation | 50.902 / 131 / 131 | rows / repositories / commit identifiers | Phạm vi curation Python; không cộng với 59.136 normalized rows. |
| Original Git clone audit | 131 / 131 / 0 | requested / successful / failed | Full history và clone integrity đã pass cho 131 request. |
| Repository-size scan | 129 / 131 | complete / attempted | 2 repository lỗi `COMMIT_NOT_FOUND`; scan status `PARTIAL`. |
| Merge-Bench official release | 12.331 | official cases; 84 files, 12 partitions | Đây là số case của release, chưa phải số case có provenance replay. |
| TravisTorrent raw jobs | 3.881.992 | job rows; 948 project IDs | Raw file integrity pass; 3.209 rows thiếu duration theo raw audit. |
| TravisTorrent normalized builds | 925.400 | build rows trong normalization manifest | Được tạo bằng rule `max tr_duration` theo `tr_build_id`; không đồng nhất với proposal build count. |
| Required commits | 222 | rows trong `required_commits.parquet` | Foreign-key check trong normalization audit pass. |

### D. Vấn đề và giới hạn

* **Lỗi kỹ thuật:** Repository-size scan không hoàn tất 2/131 repository vì `COMMIT_NOT_FOUND`. Ảnh hưởng: chưa có size metric đầy đủ cho toàn bộ 131 repository. Điểm chưa xác định: artifact không xác nhận hai repository này có thể phục hồi bằng thao tác nào.
* **Giới hạn tài nguyên:** `clone_original_manifest.json` ghi nhận khoảng 3.821.199.156 Git bytes, 3 workers và free-space floor 20 GiB; đây là cấu hình/giới hạn của clone audit, không phải kết quả thí nghiệm. Không có thông tin trong nguồn về một lần retry khác đã hoàn tất 2 repository lỗi.
* **Vấn đề thiết kế nghiên cứu:** Proposal SWE-Smith ghi 50k/128 trong khi observed normalized output là 59.136 rows với 222 repo/image identifiers và Python curation là 50.902/131. Travis proposal ghi expected population 2.640.825 builds, trong khi normalized output ghi 3.881.992 job rows và 925.400 build rows; validation finding lại ghi 925.897 distinct non-empty `tr_build_id`. Các nguồn khác phạm vi hoặc chưa được reconcile, nên không chọn một giá trị thay thế các giá trị còn lại.
* **Vấn đề thiết kế nghiên cứu:** “Repository”, “repository/image identifier”, “commit identifier”, “snapshot” và “row” đang là các đơn vị khác nhau. Chưa có bằng chứng cho phép quy đổi trực tiếp toàn bộ các đơn vị này.

### E. Kết luận và bước tiếp theo

**Điều đã được dữ liệu xác nhận**

* Raw files của các dataset chính đã qua integrity audit; SWE-Smith có 59.136 normalized rows, Merge-Bench có 12.331 official cases, và TravisTorrent có 3.881.992 raw job rows trong các phạm vi tương ứng.
* 131 repository SWE-Smith đã clone/verify full history; size metric tại base commit mới hoàn tất cho 129 repository.

**Điều chưa đủ bằng chứng để kết luận**

* Chưa thể kết luận population manuscript nên dùng 59.136, 50.902, 131, 129 hay một con số khác nếu chưa chốt định nghĩa sampling unit và reconciliation với snapshot/release.
* Chưa thể kết luận 925.400 và 925.897 là mâu thuẫn dữ liệu hay khác rule/filter, vì hai nguồn chỉ mô tả khác nhau về build identity.

**Việc cần thực hiện hoặc cần xin ý kiến GVHD**

* Chốt population identity, sampling unit và quy tắc loại trừ cho từng dataset; ghi riêng rows, unique objects, repositories và snapshots trong manuscript.
* Xác nhận cách xử lý 2 `COMMIT_NOT_FOUND` repository trước khi dùng `source_file_count_at_base_commit` như strata hoàn chỉnh.
* Reconcile các count proposal/observed trước khi khóa sample size hoặc benchmark population.

### F. Nguồn đối chiếu

* [`artifact/data/metadata/raw_data_audit.json`](../../artifact/data/metadata/raw_data_audit.json) — `generated_at`, các block dataset, `rows`, `distinct_projects`, `integrity`, `curation`, `labels`.
* [`artifact/data/metadata/normalization_audit.json`](../../artifact/data/metadata/normalization_audit.json) — `datasets`, `rows`, SHA-256, uniqueness và foreign-key checks.
* [`artifact/data/metadata/swe_smith_python_curation.json`](../../artifact/data/metadata/swe_smith_python_curation.json) — `observed_population`, `output`, `rule`.
* [`artifact/data/metadata/clone_original_manifest.json`](../../artifact/data/metadata/clone_original_manifest.json) và [`clone_audit.json`](../../artifact/data/metadata/clone_audit.json) — clone scope, full-history checks và failure counts.
* [`artifact/interaction_graph_v1/audits/swesmith_repository_size_scan_005/scan_manifest.json`](../../artifact/interaction_graph_v1/audits/swesmith_repository_size_scan_005/scan_manifest.json) — `attempted`, `complete`, `failed`, metric và status.
* [`artifact/data/metadata/validation_findings.json`](../../artifact/data/metadata/validation_findings.json) — các mismatch proposal/observed cần manuscript reconciliation.
* [`artifact/README.md`](../../artifact/README.md) — phần “Other datasets and overall state” và trạng thái tổng quát.
