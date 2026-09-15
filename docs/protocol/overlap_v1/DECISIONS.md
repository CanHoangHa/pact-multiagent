# PACT — quyết định overlap v1 của nhóm

Ngày ghi nhận: 2026-09-13 (Asia/Saigon).
Protocol record ID: `pact-overlap-protocol-v1-20260913`.
Trạng thái: **TEAM_ACCEPTED_PRINCIPLES; SPLIT_PENDING; WORKLOAD_NOT_PROMOTED**.

## 1. Thẩm quyền và phạm vi

Nguồn phê duyệt là trao đổi với đại diện nhóm trong phiên làm việc này:

> Accept cả 2 quyết định trên. Không nhất thiết phải fill đủ các cell bất khả thi vì nó không phải mục tiêu chính của PACT

Hai quyết định được chấp thuận là quy trình calibration/confirmation cho overlap cutoff và chấp nhận workload không cân bằng ở các cell có giới hạn support đã chứng nhận. Nhóm tự quyết định; không tiếp tục đặt GVHD approval làm điều kiện chặn.

Đây là amendment bổ sung, không sửa proposal PDF, báo cáo lịch sử, freeze hoặc manifest. Những báo cáo cũ ghi amendment còn pending phản ánh trạng thái tại thời điểm đó. Tài liệu này chỉ cập nhật trạng thái hai quyết định trên và ghi lại các nguyên tắc đã thống nhất trong cuộc trao đổi; không phê duyệt mọi recommendation trong audit cũ.

## 2. Thiết kế và mục tiêu được giữ

- Mục tiêu chính: so sánh hiệu quả PACT với baseline trên cùng episode và execution condition. Quan hệ overlap–outcome là mục tiêu giải thích/calibration riêng, không thay thế mục tiêu chính.
- Bám thiết kế một task cho mỗi agent: `M = N`, với M là số task được giao và N là số agent của episode; `N in {4,8,16,32,64}`. Số agent thực sự hoạt động có thể thay đổi theo thời gian. Fixed-M/vary-N không thuộc phase này.
- Giữ Frozen-64, task population hợp lệ và full base commit đã pin. Không thay repo để tăng constructability.
- Giữ raw actual delta và thông tin cấu trúc để phân tích; không chỉ lưu nhãn tier. Dạng model, estimand tổng hợp và trọng số phân tích cụ thể chưa được phê duyệt ở đây.

## 3. Quyết định được chấp thuận: ngưỡng ban đầu và calibration

Với Fi là target-file footprint của task i tại nguồn đã pin, overlap nếu `Fi intersect Fj` khác rỗng. Gọi m là số task có ít nhất một hàng xóm overlap và M=N:

- `delta = m/N`;
- LOW: `3m < N`;
- MEDIUM: `N <= 3m < 2N`;
- HIGH: `3m >= 2N`.

Đây là **overlap breadth strata ban đầu**, không phải conflict severity đã validate. Absolute nghĩa là dùng chung giá trị số của ngưỡng, không phải tính đúng phổ quát.

Quy trình được chấp thuận:

1. Chọn và khóa calibration/held-out trước khi xem outcome dùng để hiệu chỉnh.
2. Chỉ dùng discovery/calibration để kiểm tra và, nếu có cơ sở, hiệu chỉnh cutoff theo outcome đã định nghĩa trước.
3. Khóa cutoff, tiêu chí phân tích và protocol được hiệu chỉnh trước held-out confirmation.
4. Không sửa tiếp dựa trên held-out rồi gọi kết quả trên cùng held-out là confirmation. Phân tích phát sinh sau đó phải ghi exploratory; một phiên bản hiệu chỉnh mới cần xác nhận mới.

Không tối ưu cutoff theo lợi thế PACT–baseline. Textual conflict, build failure, test failure và semantic conflict phải tách riêng. Không coi mọi build/test failure là conflict do tương tác nếu chưa có quy tắc attribution và kiểm tra nguyên nhân có trước.

Có thể kết luận không cần đổi cutoff hoặc dữ liệu không đủ để tìm ba nhóm outcome phân biệt. Không ép thực nghiệm phải sinh ra hai ngưỡng mới. Khi thiếu bằng chứng, giữ ý nghĩa structural strata. Nếu sau này có risk grouping, lưu bằng field/version riêng, không ghi đè nhãn ban đầu.

Quantile không được promote thành primary tier theo quyết định này. Profile task không được đưa vào công thức cost hoặc scheduling policy chỉ vì amendment này được chấp thuận.

## 4. Quyết định được chấp thuận: không ép đầy cell bất khả thi

Target 20 repo/cell được giữ như mốc thiết kế ban đầu để báo shortfall, nhưng **không còn là hard release gate cho các cell đã chứng minh không thể đạt 20** dưới constraints hiện tại. Không tự ý hạ các cell khác và không điền lặp repo để giả tạo support.

- N32–LOW: tìm được 19, trần chứng nhận 19.
- N64–LOW: tìm được 11, trần chứng nhận 11.
- N64–MEDIUM: tìm được 18, trần không quá 19. Chưa biết tối đa là 18 hay 19; đã đủ bằng chứng không thể đạt 20. Không cần tiếp tục search chỉ để giải quyết quota.

Phạm vi certificate: mọi N-subset không lặp task của eligible population tại từng Frozen-64 full base commit, binary shared target-file overlap, ngưỡng thirds hiện tại. Không suy rộng sang mọi absolute cutoff, mọi task population hay mọi overlap definition. Chứng minh loại trừ không cần giả định budget 3.000 task.

Thiết kế không cân bằng phải báo support thực tế, uncertainty và khác biệt thành phần repo. Hồi quy không tạo bằng chứng cho miền không có support. So sánh giữa N cần kiểm tra common support, actual delta, rho và repo/stratum; không coi mean degree và rho là các nguồn thông tin độc lập khi đã biết N.

## 5. Profile overlap được thống nhất trong trao đổi

- Tier: metadata của episode, suy ra từ delta.
- `d_i = number of other tasks sharing at least one target file`: số hàng xóm task; có thể báo thêm `d_i/(N-1)`.
- `C_i = max over f in Fi of number of other tasks touching f / d_i`, khi `d_i > 0`; nếu không, `N/A`. Đây là mức tập trung các hàng xóm trên một file, không phải conflict probability.

Đây là annotation mô tả, không cộng thành score. Giữ task–resource incidence B để bảo toàn danh tính resource; H là task graph, G là resource graph. Footprint lấy từ ground-truth patch không mặc nhiên là thông tin scheduler được thấy; nếu cung cấp thì phải đặt tên điều kiện oracle.

## 6. Trạng thái manifest và execution

Candidate balanced `4f9482ecf9b0fa545b30fa645d9fdb1eb68bf86c8b7416985c61c030df284ae9` vẫn chưa được promote. Kiểm tra metadata ngày ghi nhận xác nhận 288 assignments, 64 repo và 2.999 unique tasks. Những con số 1.728 seed slots và 5.184 scenarios là cấu trúc workload dự kiến từ audit trước, không phải outcome đã chạy, không phải số workload độc lập.

Amendment này không phê duyệt manifest, split repo cụ thể, tỷ lệ chia, outcome calibration chính, harness, scheduler input contract, model thống kê hay power. Không benchmark hoặc đào dữ liệu mới trong bước ghi nhận này.

## 7. Evidence và bước tiếp theo

- [Evidence kiểm tra phương pháp trước đó](../../../artifact/reports/workload_methodology_v1/evidence_checks.json): hashes nguồn, phạm vi certificate, candidate và cutoff probes. Trạng thái approval trong file này là lịch sử, không được sửa ngược.
- [Entrypoint audit workload](../../../artifact/interaction_graph_v1/workload_revision_v1/README.md): nguồn manifest, search và optimizer.
- [Báo cáo phương pháp](../../../artifact/reports/workload_methodology_v1/METHODS_DECISION.md): evidence proposal và giới hạn suy luận; các recommendation khác vẫn cần quyết định riêng.
- [Decision record máy đọc được](decision_record.json).
- [Calibration gate đề xuất, chưa được phê duyệt chi tiết](CALIBRATION_GATE.md).

Bước kế tiếp là phê duyệt thiết kế calibration/held-out cụ thể trước khi tạo split và trước outcome. Việc chấp thuận shortfall không chứng minh sample size đủ cho power hoặc threshold confirmation.
