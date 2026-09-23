# Baseline Improving - Nam

## Đánh giá tổng quan

Bộ baseline hiện tại chưa đủ mạnh để làm nền so sánh chính cho một paper FSE 2027. Điểm yếu cốt lõi là các phương pháp greedy hiện chỉ thực hiện một lượt gán tiến, trong khi PACT có thể tiếp tục ra quyết định với ngân sách mặc định tới `64 × số task`. Vì vậy, nếu PACT tốt hơn, kết quả có thể bị reviewer diễn giải là lợi thế do được tìm kiếm nhiều vòng thay vì lợi thế của cơ chế pricing.

Project hiện đã chuyển sang thí nghiệm static allocation. Các primary method đang được đăng ký trong [runtime_protocol_v5.yaml](../artifact/configs/runtime_protocol_v5.yaml) là `independent_choice`, `fixed_order_greedy`, `conflict_aware_greedy`, `central_greedy`, `ilp` và `pact`. ILP chỉ nên giữ vai trò optimality reference và không được tính là baseline cải tiến.

## Phân tích baseline hiện tại

| Method | Hành vi hiện tại | Đánh giá |
| --- | --- | --- |
| `IndependentChoice` | Chọn placement rẻ nhất khi task chạy độc lập; tie được random độc lập theo manifest seed | Lower-bound control cần thiết nhưng quá yếu để làm đối thủ chính |
| `FixedOrderGreedy` | Gán task theo thứ tự cố định, tối thiểu hóa incremental congestion cost | Control tốt cho congestion nhưng không sửa các quyết định trước |
| `ConflictAwareGreedy` | Như trên nhưng thêm incremental conflict cost | Tách được conflict awareness, vẫn là heuristic myopic |
| `CentralGreedy` | Dùng conflict-aware greedy và sắp xếp task theo weighted interaction degree | Mạnh hơn về thứ tự, nhưng chưa phải centralized optimizer mạnh |

Ba greedy method dùng chung machinery trong [greedy_common.py](../artifact/pact_artifact/coordination/methods/greedy_common.py). `CentralGreedy` chủ yếu thay đổi thứ tự task trong [central_greedy.py](../artifact/pact_artifact/coordination/methods/central_greedy.py). Do đó, chúng là các controlled comparator hữu ích nhưng chưa đại diện cho các họ thuật toán đủ độc lập.

NoCoord/FIFO/ConflictSerialize thuộc real-agent harness cũ đã đóng băng. Các package STORM, CoAgent và Worktree hiện chỉ có marker/docstring, chưa phải implementation thực thi. Không nên gọi chúng là baseline đã reproduce nếu chưa có implementation trung thành và validation riêng.

Các khoảng trống chính:

1. Greedy không có relocation, swap, perturbation hoặc multi-start.
2. Chưa có đối thủ distributed optimization độc lập, dù PACT có claim decentralized.
3. `IndependentChoice` là primary reference; thắng một phương pháp bỏ qua externality chưa chứng minh PACT tốt hơn những phương pháp mạnh cũng xử lý externality.

## Phương án 1: Central-ILS với relocation và pair moves

Thêm một centralized iterated local-search baseline tối ưu đúng objective của evaluator:

\[
C(a)=\sum_r n_r d_r(n_r)+2\gamma\sum_{i<j}c_{ij}(a_i,a_j).
\]

Baseline này phải dùng cùng frozen candidates, manifest, seed và decision/evaluation budget với mọi method khác.

### Thuật toán đề xuất

1. Tạo allocation khởi tạo từ initial allocation chung hoặc một greedy construction đã freeze.
2. Tìm relocation một task: chuyển task sang candidate hợp lệ khác nếu tổng objective giảm.
3. Khi đạt local optimum theo một task, xét bounded two-task moves hoặc swaps.
4. Perturb một phần nhỏ của allocation để thoát local minimum, rồi chạy local search lại.
5. Giữ nghiệm tốt nhất và dừng khi hết shared budget.

Cấu trúc local search–perturbation–acceptance dựa trên họ Iterated Local Search của [Lourenço, Martin và Stützle](https://econ-papers.upf.edu/papers/513.pdf).

Một one-task coordinate-descent control vẫn đáng triển khai để kiểm tra potential alignment. Tuy nhiên, nó không nên là stronger baseline duy nhất, vì có thể bám rất sát best-response của PACT và không tạo ra phép thử độc lập cho claim decentralized. Pair moves và perturbation là cần thiết để Central-ILS trở thành centralized competitor có ý nghĩa.

### Vì sao phương án này mạnh hơn

Central-ILS trả lời trực tiếp câu hỏi: PACT có cạnh tranh được với một centralized search mạnh hơn không? Nếu PACT vẫn cạnh tranh dưới cùng budget, kết quả có ý nghĩa hơn so với chỉ thắng single-pass greedy. Nếu Central-ILS thắng, paper vẫn có kết luận khoa học rõ ràng về trade-off giữa chất lượng nghiệm và cơ chế coordination.

### Cần báo cáo

- modeled social cost và decomposition thành congestion/conflict;
- anytime curve theo budget;
- số relocation, pair-move và perturbation evaluation;
- initialization và tie-breaking policy;
- best-so-far trajectory và termination reason;
- candidate evaluations hoặc một thước đo computation cost tương đương.

Không nên so sánh một greedy pass rẻ với PACT hoặc ILS dùng budget lớn mà không báo cáo đường cong chất lượng theo budget.

## Phương án 2: Distributed DCOP baselines (MGM và DSA)

Thêm các đối thủ distributed constraint optimization tiêu chuẩn. Bài toán allocation hiện tại ánh xạ tự nhiên thành DCOP:

| Đối tượng trong PACT | Đối tượng trong DCOP |
| --- | --- |
| Task `i` | Variable `x_i` do một agent sở hữu |
| Candidate set `A_i` | Domain của `x_i` |
| Resource congestion | Unary/pairwise hoặc higher-order cost factor |
| Structural interaction | Pairwise conflict factor |
| Modeled social cost | Tổng của các factor |

[pyDCOP](https://github.com/Orange-OpenSource/pyDcop) có các implementation tham khảo của MGM, DSA, Max-Sum và các thuật toán liên quan. Tài liệu [computation graph](https://pydcop.readthedocs.io/en/latest/implementation/computation_graphs.html) cũng mô tả hypergraph cho constraint không nhị phân.

### MGM

Mỗi task-agent tính gain khi đổi placement, trao đổi gain với các agent lân cận và commit theo một conflict-resolution rule deterministic. MGM là comparator decentralized mạnh vì dùng local marginal improvement và communication thay vì central visit order.

### DSA

Mỗi task-agent đánh giá move cải thiện và chấp nhận theo stochastic rule đã freeze. DSA bổ sung một đối thủ stochastic độc lập với ablation `pact_log_linear`.

### Yêu cầu modeling

- DCOP objective phải giống common evaluator về mặt số học, bao gồm frozen `2γ` pair convention.
- Neighborhood phải bao gồm cả congestion coupling và structural-conflict edges.
- Ghi nhận message count, payload size, local evaluations và termination cycles.
- Chọn DSA parameters trên repository-level development split, sau đó freeze trước test.
- Adapter phải thực thi đúng MGM/DSA semantics; không được gọi `PactEngine` rồi đổi tên kết quả.
- Mọi method nhận cùng candidate mapping, graph, delays, seed và budget.

Với delay affine hiện tại, congestion có thể kiểm tra qua factorization unary/pairwise tương đương:

\[
n_r d_r(n_r)=\alpha_r n_r^2+\beta_r n_r
=(\alpha_r+\beta_r)n_r+2\alpha_r\binom{n_r}{2}.
\]

Cần verify identity này trên mọi parameter family đang active trước khi dùng pairwise DCOP encoding. Nếu delay model thay đổi sang nonlinear, encoding phải được cập nhật.

### Vì sao phương án này mạnh hơn

MGM và DSA trả lời câu hỏi reviewer có khả năng đặt ra:

> Tại sao cần potential-game pricing khi cùng bài toán allocation hữu hạn này có thể giải bằng các distributed constraint-optimization algorithm đã biết?

Ngay cả khi PACT không thắng cả hai trong mọi regime, kết quả vẫn cho thấy khi nào pricing, locality of information, convergence behavior và communication cost tạo ra khác biệt.

## Baseline matrix đề xuất

| Vai trò | Method |
| --- | --- |
| Lower bound không tính externality | IndependentChoice |
| Construction heuristic đơn giản | FixedOrderGreedy |
| Construction có conflict awareness | ConflictAwareGreedy |
| Centralized ordering heuristic | CentralGreedy |
| Strong centralized search | Central-ILS |
| Distributed optimization | MGM |
| Distributed stochastic optimization | DSA |
| Proposed method | PACT |
| Optimality reference | ILP, không phải baseline |

Các greedy hiện tại nên giữ làm component controls. Central-ILS và MGM/DSA nên được đưa vào main comparison vì chúng bổ sung hai chiều còn thiếu: centralized search mạnh và distributed coordination độc lập.

## Thay đổi protocol cần thiết

- Dùng cùng manifest, candidates, graph, parameters, seed và evaluator cho mọi method.
- Báo cáo quality curve theo common computational/decision budget.
- Register Central-ILS, MGM và DSA trước khi xem confirmatory outcomes.
- Đưa PACT–Central-ILS và PACT–MGM/DSA vào planned contrast family; áp dụng multiplicity correction đã khai báo.
- Giữ ILP ở optimality-reference analysis riêng.
- Giữ canonical JSONL trace và derive headline metrics từ common evaluator.
- Báo cáo rõ failure, timeout, unavailable-solver và non-convergence.

Static model hiện có một construct-validity limitation: nó đo interaction trong cùng workspace nhưng không mô hình hóa eventual cross-workspace merge cost. Một exploratory experiment liên hệ modeled conflict exposure với merge/rework thực tế sẽ củng cố empirical story, nhưng không nên trộn ngầm vào confirmatory endpoint.

## Khuyến nghị

Nếu chỉ triển khai được hai cải tiến, nên ưu tiên:

1. **Central-ILS với pair moves và perturbation**, để loại bỏ điểm yếu one-pass greedy.
2. **MGM và DSA**, để cung cấp distributed-optimization competitor tiêu chuẩn.

Hai bổ sung này tạo ra phép so sánh có thể bảo vệ trước reviewer: PACT được đối chiếu với một centralized heuristic mạnh và với các distributed algorithm độc lập, trong khi ILP vẫn giữ đúng vai trò optimality reference.

## Tài liệu tham khảo

- [FSE 2027 Research Papers evaluation criteria](https://conf.researchr.org/track/fse-2027/fse-2027-papers)
- [Lourenço, Martin, and Stützle, *Iterated Local Search*](https://econ-papers.upf.edu/papers/513.pdf)
- [Orange-OpenSource/pyDcop](https://github.com/Orange-OpenSource/pyDcop)
- [pyDCOP computation graph models](https://pydcop.readthedocs.io/en/latest/implementation/computation_graphs.html)
