# Khảo sát metadata cho calibration/held-out 32/32

Ngày: 2026-09-13. Trạng thái: **EXPLORATORY_METADATA_ONLY_NOT_A_LOCKED_SPLIT**.

Quyết định mới từ người dùng: kích thước calibration/held-out là 32/32 repo. Quy tắc phân bổ, membership chính thức và tiêu chí cân bằng chưa khóa. Bản khảo sát này bổ sung thông tin mới; trạng thái split pending trong decision record cũ không có nghĩa tỷ lệ vẫn chưa được quyết định.

## Kết luận có thể rút ra ngay

Với candidate balanced hiện tại, tồn tại cách chia đúng 32/32, cân bằng repo-size stratum và đồng thời chia support của cả 15 cell gần một nửa nhất có thể về số học. Tuy nhiên, split tối ưu số đếm vẫn có khác biệt delta/rho và vùng giá trị thiếu đại diện ở calibration. Vì vậy, đã chứng minh được tính khả thi của cân bằng số lượng; chưa đủ cơ sở khóa membership này hoặc kết luận về power.

Không chạy benchmark, không đọc outcome, không tìm witness mới, không thay Frozen-64, không promote candidate, không khóa split chính thức. CSV membership đi kèm chỉ là phương án khảo sát có thể kiểm tra lại.

## Dữ liệu và phạm vi bằng chứng

Đọc hai Parquet được pin trong [decision_record.json](../decision_record.json): candidate balanced episode manifest và Frozen-64 selected repositories. SHA-256 của cả hai khớp record trước và sau khảo sát. Danh sách/hash đầy đủ trong [summary.json](summary.json).

- 64 repo, gồm 21 SMALL, 21 MEDIUM, 22 LARGE.
- 288 episode assignments; mỗi repo xuất hiện tối đa một lần trong một cell N × tier.
- 2.999 task khác nhau; 1.636 task được dùng trong nhiều episode, tối đa 13 lần/task.
- Số episode/repo từ 1 đến 14. Có 12 repo chỉ xuất hiện trong một episode.
- Không có task ID thuộc nhiều repository ID trong manifest này. Kiểm tra này không chứng minh các repo không có code chung hoặc quan hệ fork.

Support ở đây là **số repo có episode trong candidate hiện tại**, không phải toàn bộ khả năng tạo episode từ task population. Các cell có 20 repo không mặc nhiên có giới hạn khả thi là 20. Các chứng nhận shortfall cũ không được chạy lại trong khảo sát này.

## Cách khảo sát được ghi trước khi chạy

[study_config.json](study_config.json) ghi ngân sách và objective trước khi đánh giá các partition:

1. Sinh 4.096 partition bằng thứ tự SHA-256 theo namespace, trial index và repository ID; luân phiên quota calibration SMALL/MEDIUM/LARGE = 10/11/11 hoặc 11/10/11. Held-out nhận phần bù.
2. Xếp hạng theo thứ tự ưu tiên: chênh lệch support tương đối lớn nhất giữa hai phía trong một cell; tổng bình phương chênh lệch tương đối của 15 cell; tổng chênh lệch tuyệt đối tại các cell × stratum.
3. Từ 32 partition tốt nhất, thử hoán đổi repo cùng stratum; tối đa 64 bước/start. Mỗi bước xét toàn bộ cặp hoán đổi hợp lệ và chỉ nhận cải thiện nghiêm ngặt. Đồng hạng được xử lý bằng quy tắc deterministic đã ghi.
4. Chọn phương án tốt nhất theo objective, rồi hash membership. Sau đó mới báo delta, rho, largest-component fraction và max-degree fraction; các descriptor này chưa tham gia objective của khảo sát.

Đã đánh giá 48.763 phép hoán đổi. Toàn bộ membership ngẫu nhiên, score, neighborhood, bước được nhận và lý do dừng được giữ trong `random_trials.jsonl` và `local_neighborhoods.jsonl`. Đây là quá trình chọn split theo metadata; không phải 4.096 benchmark hay kết quả đánh giá mô hình. Các phân vị bên dưới chỉ mô tả tập thử hữu hạn này, không phải xác suất lý thuyết của mọi split.

## Support thực tế của phương án tìm được

Calibration có 32 repo: 11 SMALL, 10 MEDIUM, 11 LARGE; held-out có 32 repo: 10 SMALL, 11 MEDIUM, 11 LARGE.

- N=4: LOW, MEDIUM, HIGH đều 10/10.
- N=8: LOW, MEDIUM, HIGH đều 10/10.
- N=16: LOW, MEDIUM, HIGH đều 10/10.
- N=32: LOW 9/10; MEDIUM và HIGH 10/10.
- N=64: LOW 5/6; MEDIUM 9/9; HIGH 10/10.

Thứ tự trong các cặp là calibration/held-out. Hai phía có 143/145 episode, 1.539/1.460 unique task và 3.304/3.400 task appearances. Không có task ID giao nhau giữa hai partition.

Cell có tổng support chẵn được chia bằng nhau; tổng lẻ lệch một repo. Vì tất cả cell cùng đạt giới hạn số học này, hai thành phần objective về tổng support đã đạt tối ưu toàn cục. Điều đó **không** chứng minh tối ưu toàn cục về cell × stratum hoặc descriptor: tổng chênh lệch cell × stratum đạt 28, trong khi cận dưới số học là 24; chưa chứng minh cận 24 đồng thời khả thi với các ràng buộc khác.

Trong 4.096 partition chỉ cân bằng stratum trước tối ưu, không partition nào đồng thời đạt giới hạn số học ở cả 15 cell. Trung vị của chênh lệch tương đối lớn nhất theo cell là 30%; phương án tìm được là 1/11 ≈ 9,09%, do tổng support lẻ tại N64–LOW. Support calibration của riêng N64–LOW dao động từ 1 đến 10 trong các trial: cân bằng stratum tổng thể có thể vẫn để cell hiếm rất lệch.

## Năm vấn đề cần giải quyết và ảnh hưởng

### 1. Quy tắc chọn split và độ cân bằng support

**Quan sát:** Có nghiệm cân bằng toàn bộ cell; không cần thay 32/32 hay lấp quota 20 mỗi phía để giải quyết mất cân đối số lượng. Một repo góp vào nhiều cell, nên các cell phải được xét đồng thời trong cùng partition.

**Ảnh hưởng:** Chọn split chỉ theo stratum hoặc một seed bất kỳ có thể dồn phần lớn cell hiếm về một phía. Split tốt về tổng số repo chưa chắc tốt cho calibration.

**Hướng giải quyết:** Giữ repository làm đơn vị chia, 32/32 và quota stratum lệch tối đa một repo làm ràng buộc cứng. Cân bằng support theo N × tier, rồi kiểm tra cell × stratum. Khóa objective, namespace/seed, ngân sách, quy tắc đồng hạng và input hashes trước khi chọn split chính thức. Giữ lịch sử khảo sát, kể cả những phương án kém cân bằng.

### 2. Giới hạn đại diện theo repo size tại N lớn

**Quan sát trên toàn candidate trước chia:**

- N64–LOW: 11 LARGE; không SMALL/MEDIUM.
- N64–MEDIUM: 15 LARGE + 3 MEDIUM; không SMALL.
- N32–LOW: 16 LARGE + 3 MEDIUM; không SMALL.
- N16–LOW và N32–MEDIUM: 10 LARGE + 10 MEDIUM; không SMALL.
- N8–LOW và N16–MEDIUM: mỗi cell chỉ có một SMALL, nên SMALL không thể xuất hiện ở cả hai phía của cùng cell.

**Ảnh hưởng:** Quan hệ overlap–outcome gộp có thể phản ánh cả khác biệt N và repo size. Riêng N64–LOW không cho phép đánh giá khả năng áp dụng cho SMALL/MEDIUM từ candidate này. Đây là giới hạn đại diện có sẵn trước split; đổi seed không tạo thêm support.

**Hướng giải quyết:** Báo support theo N × tier × stratum và phân biệt ô vắng trước chia với ô bị mất do phân bổ. Xác định phạm vi kết luận theo vùng có dữ liệu; cân nhắc điều chỉnh hoặc phân tầng theo N/size khi mô hình được chốt. Mô hình gộp/partial pooling có thể là phương án phân tích nhưng không tạo bằng chứng trực tiếp cho tổ hợp vắng dữ liệu. Các hạn chế này không tự động làm mất giá trị của so sánh paired PACT–baseline trên những episode thực sự có mặt.

### 3. Cân bằng số đếm chưa bảo đảm cân bằng delta/rho

**Quan sát trong split thử:**

- N8–MEDIUM đạt 10/10, nhưng calibration có delta 0,5–0,625; held-out có 4/10 episode ở delta 0,375, nằm ngoài khoảng calibration của cell này.
- N32–MEDIUM đạt 10/10, nhưng calibration có delta 0,625–0,65625; held-out có 3/10 episode ở delta 0,34375. Toàn candidate của cell chỉ có ba giá trị delta, phân bố 3 repo ở 0,34375; 2 ở 0,625; 15 ở 0,65625.
- N64–LOW có 9 repo ở delta 0,328125, một ở 0,203125 và một ở 0. Hai giá trị đơn lẻ không thể cùng được đại diện tại cả hai partition. Trong split thử, delta 0 chỉ nằm ở held-out.
- Rho trung bình của N64–LOW là 0,06746 ở calibration và 0,04324 ở held-out; chênh lệch bằng khoảng 0,905 độ lệch chuẩn tính trên toàn cell. Đây là diagnostic mô tả, không phải kiểm định hay ngưỡng loại split đã được phê duyệt.
- N4–LOW chỉ có delta 0; N4–MEDIUM chỉ có delta 0,5. Các cell này không cung cấp biến thiên delta nội bộ để ước lượng slope trong riêng cell.

**Ảnh hưởng:** Cutoff có thể được học trên miền hẹp rồi phải đánh giá ở miền chưa được thấy trong cùng N/tier. Ngay cả khi min/max trùng nhau, tỷ trọng từng giá trị hoặc cấu trúc graph vẫn có thể khác. Khoảng min/max một biến chỉ là diagnostic; không chứng minh common support đa biến.

**Hướng giải quyết:** Trước lần chọn chính thức, thêm tiêu chí phụ có giới hạn cho coverage/phân bố delta và rho vào thiết kế; ghi rõ đây là chỉnh thiết kế sau khảo sát metadata, trước outcome. Ưu tiên phân bổ những vùng có nhiều repo sang cả hai phía; báo riêng các giá trị singleton không thể chia đôi. So sánh vài phương án tốt theo support về coverage, thay vì chấp nhận ngay phương án thắng theo số đếm. Giữ delta dạng số trong phân tích nhưng tôn trọng tính rời rạc và khoảng trống; không mặc định học được cutoff chính xác hoặc quan hệ trơn ở mọi N.

### 4. Đơn vị phân tích, task reuse và trọng số repo

**Quan sát:** 288 episode không phải 288 repo; 1.636 task lặp qua episode, và số episode/repo dao động 1–14. Split theo repo đã giữ task ID không giao nhau, nhưng phụ thuộc bên trong từng partition vẫn còn.

**Ảnh hưởng:** Gộp episode không trọng số khiến repo có 14 episode ảnh hưởng nhiều hơn repo có một episode. Tăng seed/scenario không tăng số repo độc lập. Cân bằng support giữa calibration và held-out cũng không phải phân bổ PACT và baseline vào hai tập: contrast PACT–baseline vẫn cần paired trên cùng episode/condition.

**Hướng giải quyết:** Chốt estimand: trung bình theo repo, theo episode hay theo cell có trọng số cố định. Khóa cách tổng hợp paired contrast và xử lý lặp theo repo/episode/seed. Kiểm tra task leakage, base commit và hash khi materialize split chính thức. Thiết kế suy luận và sensitivity phải tôn trọng clustering; không áp dụng một công thức tăng sample size bằng số seed.

### 5. Độ chính xác và power phải xét theo mục tiêu

**Quan sát:** N64–LOW còn 5/6 repo sau chia, N32–LOW còn 9/10, N64–MEDIUM còn 9/9. Điều này xác định số repo có thể đóng góp ở từng cell; không cho biết tỷ lệ conflict, phương sai paired difference, mức tương quan nội bộ, tỷ lệ chạy được hoặc effect size cần phát hiện.

**Ảnh hưởng:** Ước lượng riêng cell hiếm có nguy cơ nhạy với từng repo và CI rộng. Nếu chỉ minh họa bằng endpoint nhị phân một quan sát/repo với trọng số bằng nhau, một repo làm tỷ lệ mẫu thay đổi 20 điểm phần trăm khi n=5, hoặc 16,7 khi n=6; đây không phải endpoint đã chọn hay CI/power thực tế. Không thể suy từ đó rằng mọi mục tiêu của PACT đều không đủ mẫu.

**Hướng giải quyết theo mục tiêu:**

- **PACT efficacy tổng thể:** chốt endpoint, paired estimand, trọng số và mức cải thiện có ý nghĩa; đánh giá precision/power trên cấu trúc repo và episode thực tế. Số repo của cell hiếm không thay thế số repo đóng góp vào mục tiêu tổng thể.
- **Overlap calibration:** kiểm tra miền delta, số biến cố và độ ổn định khi để từng repo ra ngoài; giữ nhãn structural nếu chưa có bằng chứng cho cutoff ổn định.
- **Hiệu ứng riêng cell hoặc tương tác N × tier × size:** phân biệt mục tiêu confirmatory với exploratory; các tổ hợp ít/vắng repo cần phạm vi kết luận hẹp và phương án bất định phù hợp.

Sau khi định nghĩa mục tiêu, có thể làm sensitivity về precision/power bằng giả định công khai về effect size, variance/event rate, clustering và missingness; chưa cần benchmark cho bước đó. Khi calibration outcomes có sẵn, các ước lượng nuisance có thể được dùng theo quy tắc đã định trước. Không dùng held-out để thay cutoff hoặc lựa chọn lại mục tiêu rồi vẫn gọi cùng kết quả đó là confirmatory.

Về phương pháp, ưu tiên xác định tiêu chí cân bằng trước khi quan sát outcome phù hợp với nguyên tắc của [Morgan & Rubin (2012)](https://arxiv.org/abs/1207.5625). Các nghiên cứu về [power dưới dữ liệu có clustering](https://pmc.ncbi.nlm.nih.gov/articles/PMC1190183/) cho thấy cần xét effect size và tương quan nội bộ cùng số cluster. Đây là cơ sở phương pháp tham khảo; không chuyển trực tiếp công thức hay ngưỡng của cluster randomized trials sang thiết kế paired PACT.

## Bước tiếp theo đề xuất

Hoàn thiện một **split specification trước outcome** từ bằng chứng này: giữ 32/32 và cân bằng stratum; giữ mức cân bằng support đã chứng minh khả thi; quy định thêm coverage delta/rho và cách xử lý các vùng singleton; so sánh các phương án theo specification; rồi mới khóa membership/hash. Song song, chốt endpoint/estimand và precision mục tiêu để đánh giá cell hiếm theo đúng câu hỏi nghiên cứu.

Năm nhóm vấn đề ở trên là phạm vi của khảo sát split/support này; không phải toàn bộ các gate còn mở của protocol. Candidate approval, execution policy, oracle contract, outcome attribution và harness readiness vẫn là các gate riêng trước chạy.

## Tái lập và kiểm tra

Từ repository root:

```powershell
python -X utf8 docs/protocol/overlap_v1/metadata_split_study_20260913/analyze.py
```

Script chỉ đọc hai Parquet đầu vào và ghi artifact trong thư mục khảo sát này; chạy lại sẽ thay các output khảo sát cùng tên. Dùng Python với NumPy/PyArrow đã có trong môi trường. Kiểm tra trong script gồm source hashes, Frozen-64 membership/stratum/base commit, tier theo m/N, duy nhất repo–cell, 32/32, task ID không giao nhau và source hashes không đổi sau chạy. Không chạy test suite hay harness benchmark vì không thay code sản phẩm.

- [Support đầy đủ](support.csv)
- [Membership khảo sát — chưa khóa](exploratory_membership.csv)
- [Metrics, descriptor và provenance](summary.json)
- [Thời gian, phiên bản NumPy và hash output](run_metadata.json)
- [Script khảo sát](analyze.py)
