# Static-allocation data protocol v1

`decision_record.json` là bản máy đọc được của đề xuất tại
`docs/DATA_FLOW_FINAL.md`. Trạng thái hiện tại là
`PROPOSED_FOR_TEAM_FREEZE`: code được phép tạo candidate split, workload và
resource projection, nhưng không được tự gắn nhãn confirmatory.

Những điểm đã kế thừa trực tiếp từ canonical `audit-v2` plan:

- static allocation và D1 bundle model;
- primary `N = {4, 8, 16, 32}`, `N=64` chỉ là extension;
- continuous `delta`, không có absolute LOW/MEDIUM/HIGH tier;
- Frozen64 làm sampling frame đã chọn trước outcome; population129 chỉ là
  structural representativeness sensitivity;
- nhiều candidate workload trong cùng `(repository,N)` để tạo within-repository
  density support; exact workload count chờ blinded audit;
- `rho` luôn được lưu làm structural diagnostic nhưng không dùng để tie-break;
- 20 repository và 6 seed ban đầu với bounded expansion rules;
- P1 `parameters.yaml` và capacity bằng replica count.

Điểm còn cần nhóm xác nhận trước khi đổi trạng thái thành `FROZEN` là exact
pilot/confirmatory membership, final search budget, workload count/support, và G v1
lookback/weight specification. Không sửa record sau khi xem unblinded method
outcomes; thay đổi phải tạo protocol version mới.
