
## Kết luận nhanh

Giả sử experiment đã hoàn tất và kết quả đủ mạnh, bản paper hiện tại vẫn ở mức **Major Revision / borderline reject**, chủ yếu vì cách kể chuyện và positioning—not vì kỹ thuật.

Theo tiêu chí chính thức của FSE 2027, bài được đánh giá trên originality, significance, soundness, evaluation, presentation và comparison với related work. Paper đang khá tốt ở soundness, nhưng chưa thuyết phục ở significance, related work và presentation. [FSE 2027 Research Track](https://conf.researchr.org/track/fse-2027/fse-2027-papers)

### Điểm mạnh

- Scope được giới hạn rất cẩn thận: static allocation, không đánh tráo thành throughput hay patch correctness.
- Ký hiệu và logic theory tương đối nhất quán.
- Assumptions, theorem boundary và threats được trình bày trung thực.
- Cấu trúc tổng thể đúng dáng research paper: motivation → formulation → mechanism → theory → RQs → methodology → results → threats.
- Bản PDF 15 trang hiện render ổn, không có lỗi chồng chữ nghiêm trọng (`manuscript/build/main.pdf`).

## Những điểm reviewer sẽ phê bình mạnh nhất

### 1. Bài viết quá “phòng thủ”

Các câu như “no time axis”, “not throughput”, “not patch correctness”, “not an end-to-end benchmark” được lặp ở Introduction, Methodology, Threats và Conclusion. Một lần ở Introduction và một lần ở Threats là đủ.

Hiện tại paper đọc giống một protocol/audit report hơn là một bài nghiên cứu muốn thuyết phục người đọc. Nên cắt khoảng 30–40% các câu phủ định và dành chỗ giải thích:

- Vấn đề này quan trọng ở đâu?
- Ai sẽ sử dụng allocation layer này?
- Tại sao co-change exposure là một tín hiệu hợp lý?
- PACT mang lại insight gì ngoài việc tối ưu đúng objective đã được thiết kế?

### 2. Contributions chưa đủ sắc

Danh sách bốn contribution hiện đưa “JSONL pipeline” và “confirmatory design” lên ngang hàng với đóng góp khoa học tại `manuscript/sections/final_framing.tex:61`. Reviewer có thể xem đây là engineering hygiene chứ không phải research contribution.

Nên thu về ba contribution:

1. Một formulation mới cho static placement của software tasks.
2. Cơ chế two-price và kết quả lý thuyết về potential alignment.
3. Bằng chứng thực nghiệm về hiệu quả, boundary conditions và khoảng cách với optimum.

Reproducibility pipeline nên là strength hỗ trợ, không phải contribution chính.

### 3. Related work quá mỏng

Toàn PDF hiện chỉ cite bảy nguồn. ChatDev không đủ để đại diện cho multi-agent software engineering; TravisTorrent cũng không đủ để bảo vệ cách xây dựng interaction graph.

Cần mở rộng ít nhất bốn nhóm:

- Concurrent/parallel software changes và merge-conflict prediction.
- Multi-agent coding và coordination mechanisms.
- Repository-aware task scheduling, workspace isolation và CI-resource allocation.
- Congestion games, marginal-cost pricing và graph-partitioning/resource-allocation methods.

Quan trọng nhất là phải có bảng hoặc đoạn so sánh rõ: prior work giải bài toán gì, có time axis hay không, quyết định gì, objective gì, và PACT khác ở đâu.

### 4. Theory đúng nhưng hơi dài và giá trị mới chưa rõ

Exact-potential alignment là phần chắc nhất. Tuy nhiên price of stability bằng một gần như là hệ quả trực tiếp khi potential được thiết kế bằng social cost. Reviewer theory có thể hỏi: “Đâu là phần khó hoặc bất ngờ?”

Nên:

- Giữ formulation, pricing proposition và proof sketch.
- Rút ngắn phần necessity, convergence và log-linear.
- Đưa chi tiết fallback/CAS và theorem-to-code map sang appendix hoặc artifact.
- Làm nổi bật boundary hoặc insight không hiển nhiên, thay vì số lượng theorem.

### 5. Không nên để tên file và chi tiết code trong thân bài

Bảng theorem-to-implementation hiện chứa `game/cost.py`, `PactEngine.run`, tên hàm và test tại `manuscript/sections/draft_theory.tex:403`. Đây là chi tiết artifact, không phải nội dung paper.

Nên đưa vào paper:

- Pseudocode ngắn cho một PACT activation.
- Candidate construction invariant.
- Tie-breaking và stopping rule nếu chúng ảnh hưởng kết quả.
- ILP objective và các constraint chính.
- Complexity.
- Baseline semantics.

Không nên đưa vào phần chính:

- Python filenames/classes.
- JSONL field inventory.
- Checksum names.
- CAS retry implementation.
- Internal registry IDs.
- CLI flags và test counts.

Các chi tiết đó nên nằm trong replication package hoặc appendix.

### 6. Methodology quá giống specification

Các cụm như `evidence_class`, `reportable`, protocol version, registry checksum và freeze blocker xuất hiện quá nhiều. Chúng hữu ích cho artifact audit nhưng làm đứt mạch khoa học.

Trong paper chỉ cần nói ngắn gọn:

> All results are generated from preregistered confirmatory traces; pilot and diagnostic executions are excluded.

Phần còn lại chuyển sang artifact documentation.

### 7. Results cần được viết thành findings, không phải data dump

Khi có kết quả, mỗi RQ nên theo cấu trúc:

> **Finding 1.** PACT reduced modeled social cost by X% relative to IndependentChoice (95% CI [...]), with the largest gains under high interaction density.

Sau đó mới giải thích figure, mechanism và exception. Không đi tuần tự kiểu “Table 2 shows…, Figure 3 shows…”.

Mỗi RQ cần:

- Một finding headline.
- Effect size và uncertainty.
- So sánh với baseline mạnh nhất.
- Một giải thích mechanism.
- Một boundary/null/negative result.

### 8. Title và framing hơi gây hiểu nhầm

“Concurrent Software Tasks” dễ khiến người đọc kỳ vọng execution, scheduling hoặc agents chạy thật. Nhưng paper chỉ nghiên cứu static placement.

Tên chính xác hơn:

> **PACT: Potential-Game Coordination for Static Placement of Concurrent Software Tasks**

hoặc:

> **PACT: Pricing Congestion and Conflict in Repository-Aware Task Placement**

## Nhận xét về hình thức

- `acmsmall, screen, review, anonymous` đúng hướng theo FSE.
- PDF hiện còn footer giả “Vol. 1, No. 1, Article …”, thiếu CCS concepts và dùng `acmart` cũ; phải làm sạch trước submission.
- Bảng theory-to-implementation quá dày và chữ nhỏ.
- Paper hiện 15 trang nhưng chưa có kết quả thật và related work đầy đủ. Khi thêm chúng, rất dễ vượt giới hạn 18 trang nội dung. Cách tiết kiệm tốt nhất là bỏ chi tiết code, rút prose phòng thủ và chuyển implementation audit sang appendix/artifact.

## Verdict giả lập của reviewer

- Originality: 2.5/5
- Technical soundness: 4/5
- Empirical evaluation: giả sử tốt, 4/5
- Significance: 2.5/5
- Presentation: 3/5
- Related work: 2/5
- Overall: **Major Revision; chưa nên submit nguyên trạng**

Paper có nền móng tốt và hiếm khi overclaim. Vấn đề chính là nó đang dành quá nhiều câu để nói mình *không làm gì*, thay vì cho reviewer thấy tại sao static allocation là một abstraction quan trọng và PACT tạo ra insight mới nào.

- Rewrite abstract
- Restructure paper
- Edit manuscript
