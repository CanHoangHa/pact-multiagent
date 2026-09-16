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
- tối đa ba workload có `delta` khác nhau trong cùng `(repository,N)`, nhắm tới vị
  trí 20%/50%/80% của miền khả thi; support trùng chỉ giữ một lần;
- `rho` luôn được lưu làm structural diagnostic nhưng không dùng để tie-break;
- 20 repository và 6 seed ban đầu với bounded expansion rules;
- P1 `parameters.yaml` và capacity bằng replica count.

Đề xuất đã được hiện thực ở trạng thái candidate gồm hard cap search 4096 và audit
2048/4096; G v1 `cochange_jaccard` với lookback 365 ngày, loại commit trên 100 file,
rename similarity 50%; sensitivity 730 ngày và include-large; cùng pilot gate
20->40 repository và 6->12 seed. Trước khi đổi thành `FROZEN`, nhóm vẫn phải chạy
audit/pilot, xem báo cáo method-blinded và ghi nhận phê duyệt. Không sửa record sau
khi xem unblinded method outcomes; thay đổi phải tạo protocol version mới.
