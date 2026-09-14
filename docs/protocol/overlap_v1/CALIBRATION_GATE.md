# Calibration/held-out — đề xuất để nhóm chốt

Trạng thái: **PROPOSED_NOT_EXECUTED**. Đây không phải split đã được phê duyệt.
Liên quan: [quyết định đã chấp thuận](DECISIONS.md).

## 1. Chọn đơn vị chia: đề xuất theo repository

Candidate balanced hiện có 64 repo (21 SMALL, 21 MEDIUM, 22 LARGE), 288 assignments, 2.999 task; 1.636 task xuất hiện ở nhiều episode, max reuse 13. Không task ID nào trong candidate thuộc nhiều repository_id. Đây là kiểm tra metadata nhỏ, không phải audit lại toàn bộ hoặc kiểm tra code clone giữa repo.

Đề xuất: toàn bộ task, episode, seed và execution condition của một repo thuộc cùng một partition. Điều này ngăn shared task IDs và same-repo information đi qua calibration/held-out; không bảo đảm các repo hoàn toàn độc lập về nguồn gốc code.

Không chia ngẫu nhiên seed slots hoặc scenarios: cùng episode/task sẽ xuất hiện hai phía. Chia episode theo component của quan hệ shared-task là phương án dự phòng nếu nhóm chủ đích chỉ muốn within-repository confirmation; đó là câu hỏi hẹp hơn, cần quyết định riêng.

Chi phí của repo split: confirmation dựa trên ít repo hơn toàn bộ Frozen-64; các cell hiếm càng ít support, và khác biệt repo có thể làm uncertainty lớn. Frozen-64 không đổi: partition là phân vai nghiên cứu, không phải loại repo khỏi freeze.

## 2. Chưa chọn một tỷ lệ tùy ý

N64–LOW chỉ có 11 repo trong candidate trước chia. Không đặt 20/80 hoặc 25/75 thành quyết định trước khi xem support từng phía và nhu cầu calibration.

Sau khi nhóm duyệt hướng chia theo repo, bước kỹ thuật nhỏ tiếp theo có thể chỉ dùng metadata:

1. Cố định manifest tham chiếu và hash; candidate vẫn mang trạng thái candidate.
2. Đề xuất một số kích thước calibration hữu hạn, công khai trước; không sử dụng outcome.
3. Tạo partition deterministic ở cấp repo, cân bằng repo-size stratum và kiểm tra coverage N/tier/actual delta. Không ép mọi partition đạt quota cũ và không tái chọn Frozen-64.
4. Báo support, common support và miền delta ở calibration/held-out; giữ toàn bộ các thử nghiệm split trong ledger, không chỉ giữ phương án đẹp nhất.
5. Nhóm chọn một partition và khóa seed, namespace, algorithm, budget, input hashes và rationale trước outcome. Structural balance không thay thế power analysis; chưa có outcome rates thì phải ghi uncertainty về power.

Chưa chạy các bước này; không có danh sách repo calibration hoặc held-out được tạo trong lượt ghi nhận quyết định.

## 3. Outcome contract cần chốt trước harness

Phân biệt hai mục tiêu:

- **PACT efficacy**: so sánh paired PACT–baseline trên cùng episode/condition; endpoint chính, denominator, thời hạn và aggregation theo repo/condition cần khóa riêng. Không được dùng contrast này làm mục tiêu tối ưu cutoff.
- **Overlap calibration**: đánh giá quan hệ delta/profile với outcome dưới một execution policy tham chiếu đã khóa. Cần định nghĩa concurrency, ordering, CI capacity, oracle/non-oracle footprint và attribution. Scheduler thay đổi khả năng các task gặp nhau, nên không coi outcome từ các policy khác nhau là risk nội tại giống nhau.

Nhóm cần chọn outcome calibration ưu tiên. Textual conflict có thể là endpoint đầu tiên nếu harness đo tin cậy, nhưng không đại diện cho build/test/semantic conflict và chưa được phê duyệt làm endpoint chính trong tài liệu này.

Mỗi outcome cần: đơn vị episode/pair/integration attempt; tập trường hợp được thử (denominator gồm cả có và không conflict); cách xác định có/không; thứ tự tích hợp; baseline failures; timeout/censoring; trạng thái unavailable. Phải giữ `NOT_RUN`, `UNSUPPORTED`, `BUILD_UNAVAILABLE` hoặc tương đương, không đổi thành zero outcome/coverage.

## 4. Quy tắc hiệu chỉnh đề xuất

- Giữ delta liên tục khi kiểm tra association, trend và uncertainty; điều chỉnh/stratify theo N, repo/stratum và các descriptor cần thiết. Đây là association, không causal inference.
- Chọn tiêu chí phù hợp trước khi xem outcome: khả năng phân nhóm theo endpoint calibration, độ ổn định giữa repo/N và uncertainty; không tối ưu PACT win rate.
- Dùng nội bộ calibration để kiểm tra stability của cutoff. Nếu outcome hiếm, trend không rõ hoặc thresholds bất ổn, kết luận insufficient evidence và giữ structural labels, không buộc tìm hai ngưỡng mới.
- Lưu hai lớp nhãn: `initial_overlap_tier` không đổi; `calibrated_group` cùng threshold version/outcome/policy nếu có. Chỉ tạo lớp thứ hai sau khi đã có mô hình được định nghĩa.
- Khóa cutoff và analysis plan rồi mới mở held-out outcomes. Báo riêng kết quả calibration và confirmation. Không gộp hai tập để báo một performance confirmatory cho mô hình vừa học trên calibration.
- CI và resampling phải tôn trọng clustering repo và repeated episodes/seeds; seed/scenario không trở thành independent sample. Khi chỉ có ít repo trong cell, báo hạn chế thay vì ngụy tạo sample size.

## 5. Các điều kiện cần hoàn tất trước chạy

1. Nhóm duyệt đơn vị repo split và đánh đổi support; tỷ lệ/danh sách chỉ chốt sau metadata dry-run.
2. Manifest được phê duyệt riêng; không suy ra từ việc chấp nhận shortfall.
3. Khóa reference execution policy, endpoint calibration và endpoint efficacy, oracle contract, missingness/attribution rules.
4. Kiểm tra harness đủ đo outcome đã chọn; outcome validation của SWE-smith chưa được xác minh trong bước metadata này. Artifact delay/Merge-Bench ở workflow khác không tự lấp khoảng trống đó.
5. Lưu split/config/hashes và analysis plan trước evaluation. Bất kỳ đổi thiết kế nào sau calibration phải version hóa, không sửa source audit.

**Quyết định gần nhất cần nhóm chốt:** ưu tiên repo-held-out confirmation, hay chấp nhận within-repo confirmation để giữ nhiều repo cho calibration? Đề xuất hiện tại là repo-held-out; chưa tự áp dụng.

## 6. Tái lập kiểm tra metadata (chỉ đọc)

Chạy từ repository root bằng PowerShell, với Python/PyArrow hiện có. Không tạo split hoặc chạy optimizer:

```powershell
@'
from pathlib import Path
from collections import Counter, defaultdict
import hashlib, json
import pyarrow.parquet as pq
record = json.loads(Path('docs/protocol/overlap_v1/decision_record.json').read_text(encoding='utf-8'))
evidence = json.loads(Path(record['provenance']['prior_evidence_path']).read_text(encoding='utf-8'))
for item in evidence['input_hashes']:
    with Path(item['path']).open('rb') as stream:
        assert hashlib.file_digest(stream, 'sha256').hexdigest() == item['sha256'], item['path']
rows = pq.read_table(record['provenance']['balanced_manifest_path']).to_pylist()
reuse = Counter(t for row in rows for t in row['task_ids'])
repo_strata = {row['repository_id']: row['stratum'] for row in rows}
task_repos = defaultdict(set)
for row in rows:
    for task in row['task_ids']:
        task_repos[task].add(row['repository_id'])
assert len(rows) == 288 and len(repo_strata) == 64 and len(reuse) == 2999
assert Counter(repo_strata.values()) == {'SMALL': 21, 'MEDIUM': 21, 'LARGE': 22}
assert sum(v > 1 for v in reuse.values()) == 1636 and max(reuse.values()) == 13
assert all(len(repos) == 1 for repos in task_repos.values())
print('PASS: eight source hashes and candidate metadata; no split or promotion')
'@ | python -X utf8 -
```
