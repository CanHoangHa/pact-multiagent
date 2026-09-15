# Lựa chọn thiết kế nghiên cứu workload SWE-smith cho PACT

## 1. Quyết định thực sự cần giải quyết

Không cần tìm một scalar mô tả đồng thời breadth, density, connectivity, hotspot và conflict cost. Cần chốt ba quyết định khác nhau: đại lượng đo overlap; cách lấy mẫu/đặt tên các nhóm; và mô hình chi phí mà scheduler sử dụng. Quyết định thứ ba không được suy ra chỉ từ việc quyết định thứ nhất và thứ hai đã khả thi.

**Khuyến nghị:** giữ actual δ như đại lượng breadth có nghĩa absolute; dùng nó để phân tích sự thay đổi của hiệu quả PACT so với baseline trên miền có support. Giữ absolute tiers hiện tại cho mô tả/sensitivity nơi phù hợp; không mặc định chấp nhận thiếu mẫu. Trình amendment về sampling trước khi freeze. Dùng một profile nhỏ δ, ρ, LCC/N, η_file, giữ incidence task–resource, và phân biệt task count với active-agent capacity. Calibration conflict là nghiên cứu thực nghiệm tiếp theo, không phải việc đổi tên tier.

Ba phát hiện ảnh hưởng trực tiếp đến quyết định:

1. Proposal có định nghĩa bằng lời gần với δ, nhưng không tìm thấy cutoffs workload 1/3 và 2/3 trong main/supplement; đây là quy ước triển khai hiện hành, chưa xác minh là cam kết đã được GVHD phê duyệt.
2. Bất khả thi được chứng nhận cho cutoffs hiện tại, không cho mọi absolute cutoffs. Chỉ phân loại lại 8.769 witness đã có với cutoffs 3/4 và 7/8 cho support tối thiểu 23 repo/cell, kể cả common support của cả 15 cell. Đây không phải đề xuất promote hai ngưỡng ấy, cũng chưa bảo đảm budget 3.000 cho manifest mới.
3. Proposal dùng N cho số agent đang hoạt động; manifest dùng N cho số task. Thử nghiệm tăng task count với agent capacity cố định không tự kiểm định giả thuyết scalability theo số agent của proposal.

Phân loại bằng chứng trong báo cáo: **[P]** nguyên văn proposal/code/artifact PACT; **[M]** suy luận toán học; **[L]** kết quả tài liệu; **[D]** đề xuất chưa được validate/phê duyệt.

## 2. Proposal yêu cầu gì và trạng thái phê duyệt

Nguồn gốc trực tiếp: [main.pdf](../../../Proposal/main.pdf), [supplement.pdf](../../../Proposal/supplement.pdf), [PLAN.md](../../../Proposal/PLAN.md). Main có 21 trang; các số trang dưới đây là trang PDF. Hash của phiên bản đọc nằm trong [evidence_checks.json](evidence_checks.json).

| Câu hỏi | Nguyên văn hoặc vị trí chính xác | Kết luận có thể bảo vệ |
|---|---|---|
| Proposal định nghĩa δ không? | Main §5.1, tr.13: “the fraction of an episode’s agents whose targets intersect” | Có định nghĩa bằng lời về breadth; không thấy công thức ký hiệu δ(E) ở phần workload. “density” ở đây không phải graph density ρ. Diễn giải thành task có ít nhất một shared target file là operationalization của code. |
| Bắt buộc 1/3, 2/3? | Main §5.4, tr.14: “overlap density (low/medium/high)”; scan main/supplement không thấy cutoffs workload. Supplement có 1/3 trong chứng minh smoothness, không phải tier. Builder ban đầu ghi thresholds UNSPECIFIED. | Chưa có bằng chứng hai cutoffs là cam kết proposal; không được suy từ sự vắng mặt rằng đã có quyền đổi. |
| 20 repo/cell, 64 repo, 3.000 task? | Main §5.1: “3,000 instances over 64 repositories, 5 agent-count levels × 3 overlap tiers × 20 repositories × 6 seeds = 1,800 episodes per condition.” | Có kế hoạch định lượng. Cụm “episodes per condition” và đơn vị episode/seed slot cần làm rõ, không được đổi cách đếm để che shortfall. |
| Giá trị N? | Main §5.4: N ∈ {4,8,16,32,64}; §3.1 tr.6: “concurrently active coding agents”. | N nguyên bản là agent count. N trong validator manifest là len(task_ids). Hai nghĩa đang bị chồng ký hiệu. |
| Tier phải là conflict severity? | §5.1/§5.4 nói overlap; §5.3 đo conflicting edits, throughput, latency riêng. | Không tìm thấy yêu cầu hoặc chứng minh tier tương ứng ba mức severity thực tế. Không thể tự gọi đã validate contention. |
| G và w? | Main §3.1 tr.6: “A weighted undirected G=(R,E,w) over resources”, w_rs ≥ 0, từ import/call, co-change, coverage, ước lượng conflict propensity. | G giữa resource, không phải H giữa task. Propensity là ý nghĩa dự kiến, chưa là mô hình xác suất đã hiệu chỉnh. |
| Shared resource? | §3.1: h(r,r)=κ_r, h(r,s)=w_rs trên E, 0 otherwise; Eq.1 tổng h trên hai bundle. | Việc tách κ khỏi w và công thức tổng không phải sáng tạo mới của báo cáo này; đã nằm trong proposal. |
| Resource load/delay? | §3.1: n_r(a)=|{i:r∈a_i}|; d_r không giảm, không âm; chi phí per-user khi n_r agent giữ r. Ví dụ queueing CI, expected rebuild của file bị tranh chấp. | Cần đo/định nghĩa thời điểm giữ resource và đơn vị chi phí; task footprint toàn episode chưa cho load đang hoạt động. |
| Scheduler biết footprint nào? | §3.2 tr.7: upstream localization cung cấp K footprint được đánh dấu sufficient, gồm target files, coverage closure, CI/tool choices. §3.3 tr.8: quyết toán ex post theo footprint thực chạm trong VCS/CI logs. | Proposal không nói scheduler đương nhiên được xem reference patch. Phải xác định information boundary; oracle là điều kiện riêng. |
| Primary analysis hiện tại? | §5.4: mặc định medium overlap, 1× CI, thay đổi N; method/log N fixed effects, repo random intercept; resampling repo. | Chuyển sang miền δ thực là amendment phân tích, không chỉ đổi tên cột. |
| Mẫu độc lập? | §6.2 tr.16: “effective sample size per condition n=20, not the 120 episodes.” | Proposal đã nhấn mạnh repo-level generalization; 6 seeds không thay 20 repo. |

**Trạng thái [P]:** Frozen-64 được giữ và là ràng buộc hiện tại. Balanced vẫn candidate; continuous δ, quantile primary, hạ số repo/cell đều chưa có bằng chứng được phê duyệt. `docs/reports/03-frozen-selection-and-graph-h.md` nói KEEP_FROZEN64 không thay thế approval protocol. `docs/reports/06-threshold-audit-and-protocol-status.md` vẫn ghi amendment pending. Integration map tham chiếu `docs/protocol/frozen64_shortfall_amendment.md`, nhưng file này không có ở checkout đang đọc. Không có nguyên văn amendment đã ký để xác nhận nội dung khác.

Có bất đồng phạm vi cần giải quyết: PLAN.md §6 giới hạn first full run ở scheduling simulation, real-agent harness là tương lai; main §5.3 yêu cầu oracle task **và** full repository suite pass ở cuối episode. Không được báo simulation cost như verified throughput thực tế. Chưa có bằng chứng PLAN.md chính thức thay thế yêu cầu đó.

**Điều chặn xây G:** chưa chốt resource granularity, nguồn footprint trước chạy, feasible candidate bundles, cách chuyển evidence thành h, đơn vị γ/delay và missingness. Chưa chốt tier không chặn trích xuất resource relations/B ở pinned snapshot. Nhưng harness/cost contract còn thiếu chặn diễn giải G như mô hình conflict cost được validate và chặn kết luận thực nghiệm hiệu quả PACT.

## 3. Các phương án bám proposal

### 3.1. Giữ δ và hai cutoffs hiện tại

Các khoảng [0,1/3), [1/3,2/3), [2/3,1] là quy ước breadth có thể dùng hợp lệ: nó cho định nghĩa tái lập, không cần một chuyển pha tự nhiên. Cách diễn đạt là “overlap strata được định nghĩa trước”. Tính hợp lệ của một quy ước không đồng nghĩa với bằng chứng phân biệt severity hoặc đủ support.

64 clique-cover certificates được kiểm tra lại trên 25.806 task; mỗi task/base khớp Frozen-64 và tất cả base là hash đầy đủ 40 ký tự. Proof scope: mọi N-subset không lặp task trong eligible population hiện tại của từng repo/base; H là binary shared-target-file graph; m là số đỉnh có degree>0; cutoffs dùng chính xác 3m<N, N≤3m<2N, 3m≥2N.

Nếu full repo graph có cover bằng C clique thì α(H)≤C. Episode có m>0 đỉnh overlap chứa independent set gồm N−m đỉnh cô lập và một đỉnh overlap, nên α(H)≥N−m+1. Với m=0 cần α(H)≥N. Trường hợp m=1 không thể xảy ra trong graph vô hướng đơn. Đây là điều kiện cần cho mọi subset, không chỉ những subset đã search.

| Cell | Independent-set bound cần thiết | Repo đã có witness | Repo bị loại bằng proof | Support tối đa |
|---|---:|---:|---:|---:|
| N32–LOW | α≥23, vì m≤10 | 19 | 45 | 19, chính xác |
| N64–LOW | α≥44, vì m≤21 | 11 | 53 | 11, chính xác |
| N64–MEDIUM | α≥23, vì 22≤m≤42 | 18 | 45 | Từ 18 đến 19 |

Các repo ít hơn N eligible tasks cũng bị loại bằng cardinality. N64–MEDIUM còn `mozillazg/python-pinyin`, base `e42dede51abbc40e225da9a8ec8e5bd0043eed21`, bounded search 2.457 candidates, best δ=43/64: chưa biết có witness MEDIUM hay không. Dù repo này thành công, tổng tối đa vẫn 19: **đã đủ bằng chứng không thể đạt 20**, nhưng **chưa đủ bằng chứng tối đa chính xác là 18**.

Certificate không cần ràng buộc global 3.000 task, reuse hay giữ manifest hiện tại để loại các repo: ngay cả bỏ các ràng buộc đó, trần vẫn đúng. Nó không áp dụng nếu thay population, base, footprint/overlap definition hoặc thresholds. Frozen-64 không được tái chọn.

### 3.2. Giữ ngưỡng absolute chung nhưng thay cutoffs

Đây là phương án thật, không bị certificate cũ bác bỏ. Kiểm tra thăm dò chỉ phân loại lại witness, không search và không dùng outcome:

| N | Hiện tại 1/3,2/3: LOW/MEDIUM/HIGH | Thăm dò 3/4,7/8: LOW/MEDIUM/HIGH |
|---:|---:|---:|
| 4 | 50 / 52 / 64 | 52 / 52 / 64 |
| 8 | 41 / 50 / 64 | 50 / 52 / 64 |
| 16 | 32 / 41 / 62 | 44 / 50 / 62 |
| 32 | 19 / 32 / 60 | 34 / 44 / 60 |
| 64 | 11 / 18 / 57 | 23 / 32 / 57 |

Đơn vị là repo có ít nhất một validated witness/cell, không phải số assignment đã chọn. Pool có 8.769 episode, không coi tần suất targeted search là population probability. Common repo support của cả 15 cell với cặp thăm dò là 23. Điều này chứng minh đủ support riêng từng cell và common repo support trong pool; chưa kiểm tra joint manifest selection, 3.000 unique tasks, reuse, stratum quotas hoặc power của thiết kế mới.

Trade-off semantics rất lớn: LOW mới cho phép 47/64≈73,4% task overlap. Có thể diễn giải cutoffs mới là tỷ lệ cô lập: LOW còn hơn 1/4 task cô lập, MEDIUM còn trên 1/8 đến 1/4, HIGH còn không quá 1/8. Đó là diễn giải sau khi thăm dò support, không phải lý thuyết chứng minh các tỷ lệ ấy quan trọng với scheduling.

Ở N=4, δ chỉ có {0,1/2,3/4,1}; MEDIUM mới chỉ là 3/4, HIGH chỉ là 1. Ở N=64, MEDIUM mới có m=48,…,55. Hai tier kề nhau có thể chỉ cách 1/64; độ rộng numerical interval không bảo đảm khoảng cách có ý nghĩa hoặc tách outcome. Cần predeclare minimum matched contrast Δδ hoặc contrast endpoints nếu mục tiêu là so sánh mức khác nhau rõ, rồi kiểm tra support cho ràng buộc đó. Không tự tối ưu Δδ theo lợi thế PACT.

Không khuyến nghị cặp 3/4,7/8 làm primary ở thời điểm này: lý do tìm ra nó là constructability, chưa phải construct validity. Nếu GVHD bắt buộc ba nhóm chung đủ 20 repo và cho sửa cutoff, nó là candidate minh chứng để thảo luận, tốt hơn phát biểu sai rằng mọi common threshold đều không thể làm được.

### 3.3. Amendment phạm vi với ngưỡng cũ

| Amendment để lựa chọn, chưa áp dụng | Giữ được | Chi phí/câu hỏi thay đổi |
|---|---|---|
| Đủ ba tier ở N=4,8,16 | 20 repo/cell có support và semantics cũ | RQ breadth contrast không còn bao phủ N32/64 đầy đủ; không được suy kết quả nhỏ sang lớn. |
| N lớn là scalability arm riêng | Đánh giá tải lớn trong vùng overlap thực sự có support | Không còn factorial 5N×3tier đầy đủ; phải chỉ rõ scalability theo A hay task count, và composition matching. |
| Unbalanced design trên Frozen-64 | Giữ mọi vùng đã quan sát, không đổi population | Chấp nhận 19/11/18 không phải yêu cầu đã được duyệt; precision/power khác cell, khó so sánh khi repo mix thay đổi. |
| Common-support contrasts | Giảm confounding do khác repo trong đúng contrast | Đổi population suy rộng sang repo constructible; pool cũ chỉ có 11 repo common tất cả 15 cell, manifest hiện tại có 0; không thể gọi n=20. |

Không chọn lại Frozen-64 theo constructability. Lấy subset common support cho một sensitivity analysis khác với tái freeze population, nhưng vẫn phải khai báo selection và giới hạn suy rộng.

## 4. Các phương án sửa thiết kế

| Hướng | Ý nghĩa | Mức sửa proposal | Dữ liệu/chi phí thêm | Support và so sánh giữa N | Giới hạn suy luận |
|---|---|---|---|---|---|
| Actual δ trong primary analysis | Breadth absolute; moderator của method effect | Sửa sampling/analysis medium-tier mặc định | Ít chi phí dữ liệu trước chạy; cần coverage plan | Giữ cùng đơn vị giữa N; chỉ so miền chung có data | Bỏ cell không tạo observation; hồi quy không sửa positivity bằng ngoại suy |
| Quantile theo N | Vị trí tương đối trong reference từng N | Sửa nghĩa tier | Khóa sampling reference, ties, repo weights | Support pool hiện có tốt hơn; cùng LOW không cùng δ | Không suy cùng absolute contention |
| Quantile từ reference chung, khóa cutoffs | Khoảng giá trị chung từ một reference | Sửa cutoffs, pin reference | Định nghĩa trọng số N/repo và cơ chế sampling | Cùng numeric cutoff; không bảo đảm support từng N | Thay reference có thể thay ngưỡng, không phải universal natural boundary |
| Quantile theo repo | Vị trí tương đối trong repo, và N nếu conditioning | Sửa thêm cấp population | Nhiều reference nhỏ, discrete/ties | Hữu ích within-repo; mất scale absolute giữa repo | Không thể gọi hai repo cùng tier có cùng overlap |
| Profile δ,ρ,LCC/N,η_file | Bốn khía cạnh cấu trúc có nghĩa riêng | Sửa/đặc tả sampling và descriptors | Tính rẻ từ footprint hiện có | Match hoặc bao phủ profile trong miền khả thi | Không full factorial mọi metric; descriptors vẫn có tương quan/ràng buộc |
| Random-null trong repo×N | Overlap bất thường so với sampling nền | Thêm sensitivity/reference estimand | Có audit null; khi cần thêm phải budget trước | So deviation/percentile tương đối, không absolute intensity | Null là giả định cơ chế lấy mẫu, không workload tự nhiên mặc định |
| Batch exposure theo A | Số overlap pairs kỳ vọng trong random batch | Làm rõ execution factor, thêm diagnostic | Không cần outcome để tính | Liên kết trực tiếp với A; matched A so sánh được | Không là risk probability, không là scheduler PACT thực tế |
| Risk/cost calibration từ outcome | Xác suất từng outcome hoặc expected observed cost | Bổ sung calibration study/model | Cao; harness, labels, positives/negatives, held-out | Cần kiểm tra transport/calibration theo N,A,repo-size | Không causal; không tối ưu trọng số/threshold theo evaluation advantage |

Quantile ba nhóm bằng nhau thường là tertiles, p=1/3 và 2/3; Q1/Q3 tạo dự kiến 25%/50%/25%, không ba nhóm bằng nhau. Quantile theo N trong audit dùng linear empirical tertiles với quy tắc δ≤q1, q1<δ≤q2, δ>q2; tại N64 q1=47/64, q2=59/64. Vì thế 47/64 được gọi LOW. 157 episode chuyển từ absolute HIGH sang quantile LOW; đó không phải sai arithmetic mà là thay semantics.

Ties có thể làm cell rỗng hoặc số nhóm không cân bằng. Giữ tất cả giá trị bằng nhau cùng tier thì mất quota; tie-break bằng task ID có thể giữ quota nhưng phân hai episode cùng δ vào hai tier, khi đó đó là sampling ranks, không numerical overlap strata. Audit có ví dụ weighted-source q2 ở N4=1 làm HIGH rỗng. Không dùng source witness multiplicity làm tần suất workload. Nếu muốn reference repo-balanced, phải định nghĩa hai bước lấy repo và episode conditional trong repo; không chỉ gán đều cho witness và gọi đó là random distribution.

Random-null nên chỉ rõ uniform N-subset không hoàn lại từ eligible tasks của cùng repo/base, hoặc một cơ chế task arrival khác được định nghĩa trước. Có thể dùng δ−E0δ và percentile; chỉ dùng z-score nếu variance null dương. Nếu null suy biến, ghi DEGENERATE_NULL; không chia cho zero hoặc gọi episode “bình thường” chỉ từ điểm z=0 giả tạo. Targeted witnesses không phải null sample.

## 5. Metric nào đo điều gì?

Đặt V là N task của một episode, F_i là tập target files, H=(V,E_H), degree d_i, LCC là largest connected component. Mọi metric bên dưới trừ repo size/quantile là episode-level; các tỷ lệ vô thứ nguyên.

| Metric | Công thức | Construct và điều không suy ra | N/phụ thuộc khác | Vai trò phù hợp |
|---|---|---|---|---|
| δ | N⁻¹ Σ_i 1[d_i>0] | Breadth: bao nhiêu task có ít nhất một đối tác overlap; không số đối tác, resource hay severity | Bội 1/N; m=1 không thể; distribution thay theo N | Primary overlap predictor/moderator; sampling coverage |
| ρ | 2|E_H|/[N(N−1)] | Tỷ lệ cặp task overlap; không hotspot identity, duration hay outcome | Mean degree=(N−1)ρ chính xác; uniform-subset Eρ bằng density full repo, nhưng distribution vẫn đổi | Structural descriptor/secondary moderator; batch diagnostic |
| LCC/N | max_C |C|/N | Phạm vi liên thông của overlap; không bắt buộc tất cả task trong component nối trực tiếp | Discrete, phụ thuộc percolation/size; khi có edge LCC/N≤δ, edgeless thì LCC/N=1/N | Connectivity descriptor, không serialization score |
| Max degree fraction | max_i d_i/(N−1) | Task có nhiều đối tác overlap nhất; không chứng minh một shared hot file | Có thể saturation=1; không độc lập δ/ρ; không đủ mô tả hub load theo file | Hub diagnostic; không bắt buộc thêm vào mọi regression |
| η_file | max_f Σ_i 1[f∈F_i]/N | Tỷ lệ task cùng chạm một file | N-dependent, ≥1/N nếu có footprint; max degree≥Nη_file−1 | Resource concentration descriptor; giữ thông tin mà H bỏ mất |
| Repo size S_r(b) | Số tracked source files theo rule scanner tại full base b | Quy mô snapshot; không episode overlap, không task difficulty trực tiếp | Repo-level, không đổi theo N cùng base; proxy liên quan eligible task count/footprint mix | Stratification/covariate, kèm log size nếu hợp lý |
| Quantile label | Bin từ CDF reference đã khai báo | Relative rank, không construct overlap mới | Theo N/repo/reference, discrete/ties | Sampling/reporting sensitivity |

Không đưa mean degree và ρ như hai predictor độc lập khi đã có N: một biến được xác định từ hai biến kia. Khi fixed N thì hoàn toàn tỷ lệ; khi N thay đổi thì thêm mean degree tương đương đưa tương tác có cấu trúc (N−1)ρ, không phải nguồn thông tin mới. Có thể mô hình hóa interaction có chủ ý nhưng không diễn giải hai hệ số như hai construct độc lập. Tương tự edges được xác định bởi N và ρ. Không bỏ mọi descriptor có tương quan: khác construct có ích, song cần xét support/collinearity và không fit quá nhiều tham số với khoảng 20 repo/cell.

### Phản ví dụ và kiểm tra toán học

**Cùng δ không có nghĩa cùng density.** Với N=20, 10 cặp rời nhau cho δ=1, 10 edges, ρ=1/19, LCC/N=1/10. Cả 20 task cùng chạm một file cho δ=1, 190 edges, ρ=1, LCC/N=1. δ đúng về breadth ở cả hai; nó không được thiết kế để phân biệt intensity.

**LCC không xác định serialization.** Chain P20 và clique K20 đều LCC/N=1 và δ=1, nhưng có 19 so với 190 edges. Trong mô hình toy mỗi task chiếm một time slot, hai task kề nhau không được cùng slot, không precedence: chain cần 2 màu/batch, clique cần 20. Đây là hệ quả của mô hình incompatibility toy, không là runtime prediction: shared file không tự tạo precedence hoặc hard exclusion. Chain và star cùng N có N−1 edges, δ=1, cùng ρ và LCC, nhưng max degree rất khác; cả hai vẫn 2-colorable. Hub cũng không tự chứng minh phải N batch.

**Toàn bộ H vẫn mất thông tin resource.** Ba task có F1=F2=F3={f} tạo triangle. Ba task với F1={a,b}, F2={a,c}, F3={b,c} cũng tạo triangle. Cả hai δ=ρ=LCC/N=max-degree-fraction=1, nhưng η_file lần lượt là 1 và 2/3. Các giao từng cặp thậm chí cùng có một file, nhưng file đó có phải cùng resource cho cả ba không đã bị projection H bỏ mất. B giữ được sự khác biệt; η_file chỉ là một summary của B, chưa đo conflict.

**Normalized không có nghĩa N-invariant.** Audit random-null trên cùng 57 repo có đủ N64 cho mean δ ở N=4,8,16,32,64 lần lượt 0,457; 0,613; 0,745; 0,852; 0,925. P(any overlap) Monte Carlo tương ứng 0,625; 0,895; 0,990; 1; 1. Đây là 32 nested-prefix replicates/repo, không outcome và các giá trị 1 không chứng minh xác suất thật tuyệt đối bằng 1.

Với full repo có T task, degree g_t, dưới uniform N-subset:

E0[δ_N] = 1 − (1/T) Σ_t C(T−1−g_t,N−1)/C(T−1,N−1).

Tỷ lệ combinatorial giảm khi N tăng, nên kỳ vọng δ không giảm. Event có ít nhất một overlap là monotone trên nested subsets. Riêng δ của một realization có thể giảm khi thêm task cô lập; không được tuyên bố pointwise monotonicity. E0[ρ_N] bằng density full repo, nhưng variance/distribution và feasibility bins không nhất thiết invariant.

**Repo size không phải mẫu số sửa δ.** Cùng episode/footprints nhưng thêm 1.000 source files không liên quan làm S_r lớn hơn, không làm overlap episode giảm. Dùng S_r làm covariate hoặc stratum tại snapshot, không chia δ/edges cho số file repo rồi gọi “overlap đã chuẩn hóa”. Scanner hiện dùng source_file_count, rank tertiles tại base; phải giữ cả raw count và rule inclusion/exclusion để tái lập.

**Metric gắn với concurrency.** Chọn đều batch S⊂V có |S|=A, 0≤A≤N. Với mỗi cạnh e, Pr(e⊂S)=A(A−1)/[N(N−1)]. Linearity of expectation cho:

E[|E_H(S)|] = |E_H| A(A−1)/[N(N−1)] = C(A,2)ρ(E).

Không cần giả định các cạnh độc lập. Kiểm tra exhaustive chain N6,A3: trung bình 1 overlap pair/batch, đúng C(3,2)×(5/15)=1. A=1 cho zero pairs dù δ của cả episode có thể là 1. Đây là kỳ vọng pair exposure dưới random batching, không xác suất có conflict, không xác suất ít nhất một overlap, không số conflict thực, không output của scheduler tránh overlap. Batch duration khác nhau còn làm time-weighted exposure khác. Có thể dùng làm diagnostic cho scheduling tốt hơn δ đơn lẻ, không ngầm thay overlap tiers bằng risk tiers.

## 6. Hướng ưu tiên và estimand

### Primary question vẫn là hiệu quả PACT

**[D]** Primary estimand nên là chênh lệch (hoặc ratio được chốt trước) verified throughput/latency giữa PACT và từng baseline trên **cùng episode, base, task population, A, CI capacity và information condition**. Repo được trọng số theo target population đã công bố; nếu mục tiêu macro repo effect thì trung bình contrast trong repo trước, sau đó trung bình repo. Không để repo có nhiều witness/slot tự có trọng số lớn hơn.

Actual δ là moderator/covariate để hỏi “lợi ích của PACT thay đổi thế nào theo breadth?”, không thay mục tiêu nghiên cứu bằng hồi quy overlap–conflict. Phân tích overlap–outcome để construct validation là secondary study riêng. Phải phân biệt pre-execution oracle/predicted overlap với realized footprint overlap sau scheduler; realized footprint là post-treatment, không điều chỉnh như covariate baseline nếu muốn total method effect.

Model/reporting nên có method, N_tasks, A, CI capacity, actual δ, repo effect; ρ là structural sensitivity hoặc moderator thứ hai nếu dữ liệu đủ, LCC/η_file dùng descriptors và matched contrasts có chủ đích. Xem xét footprint cardinality, task-type/reference-patch size và test workload như metadata difficulty proxies; không dùng outcomes evaluation để chọn task. Repo fixed effects hấp thụ biến size bất biến trong repo, nên không cố ước lượng hệ số size riêng cùng đầy đủ repo dummies. Nếu dùng random effects và size, phân biệt within-/between-repo variation; không mặc định random intercept giải hết confounding do cell availability.

Không nhất thiết tuyến tính theo δ: chọn dạng đơn giản/phi tuyến ít bậc trước, kiểm tra sensitivity và uncertainty; tránh một công thức nhiều biến quá tham số. Chỉ report method contrasts tại vùng (N,A,δ) có overlap support, kèm repo counts và CI. Missing support là thiếu nhận dạng từ dữ liệu, không được lấp bằng curve extrapolation. Ghép theo repo và δ ở đúng contrast cần so; không yêu cầu mọi phân tích đều dùng intersection 15 cell vì có thể bỏ dữ liệu vô ích.

### Tách task count và agent capacity mà không mất RQ gốc

Gọi N_tasks=N, giới hạn active agents=A; original proposal N_agents tương ứng A hoặc active count k(t), không tự động bằng N_tasks. A là capacity upper bound, active count có thể thấp hơn khi queue trống/agent hoàn thành. CI capacity lại là biến thứ ba, không bằng A.

Hai contrasts khác nhau: (i) giữ A cố định, thay N_tasks để nghiên cứu episode size/backlog; (ii) giữ cùng task set N_tasks đủ lớn, thay A để nghiên cứu agent scalability đúng tinh thần RQ3/H3. Có thể dùng một tập con factorial có A≤N và không tạo full Cartesian experiment không cần thiết. Chưa chọn giá trị A hoặc đổi execution protocol trong báo cáo này. Nếu một agent giữ một task suốt episode và khởi chạy tất cả cùng lúc, N=A là điều kiện riêng; không thể từ đó tách hai tác động.

288 unique episodes/assignments, 1.728 seed slots và 5.184 capacity scenarios không phải 5.184 workload độc lập. So sánh methods paired trên cùng episode/condition; cùng numeric seed không đảm bảo cùng random trajectory, cần định nghĩa random-stream coupling nếu áp dụng. Repo-cluster bootstrap phải giữ cả episode, methods, seed/capacity và task-sharing structure trong mỗi repo. Có thể average seeds hoặc hierarchical episode-within-repo effects; không bootstrap từng scenario như independent. With few repositories, báo CI rộng và sensitivity, không sửa bằng thêm seeds. Inverse-Simpson task diversity là structural reuse summary, không phải effective sample size của method effect.

### Vì sao chọn hướng này, khi nào đổi?

Giữ δ bảo toàn construct breadth đã gần với proposal; actual values tránh mất khác biệt trong tier; descriptors không cố biến mọi cấu trúc thành một severity score; B đáp ứng đúng resource-oriented PACT. Các certificates buộc sửa ít nhất một ràng buộc của old factorial, nhưng không buộc quantile primary. Đây là amendment cần approval, không tuyên bố đã giải quyết yêu cầu 20 repo/cell.

Nếu có nguyên văn approval bắt buộc thirds và toàn bộ factorial, thiết kế hiện tại không thực hiện được trên Frozen-64; dừng freeze để xin sửa cam kết. Nếu GVHD ưu tiên 20 repo/cell và cho phép đổi semantics nhưng muốn tiers chung, thử cặp cutoff có lý do định trước và meaningful-contrast constraint, rồi đánh giá joint budget/reuse; exploratory 3/4,7/8 chỉ chứng minh option này tồn tại về support. Nếu sau calibration held-out có mô hình risk vận chuyển tốt, bổ sung risk-based analysis/decision weights, không xóa raw δ/H/B. Nếu mục tiêu chỉ simulation, thu hẹp claims về model cost và mechanism checks; không gọi verified execution efficacy.

## 7. H, B, G và cost proxy

### Định nghĩa và tương ứng proposal

H=(V,E_H) với (i,j)∈E_H iff i≠j và F_i∩F_j≠∅. Nó là graph giữa task của workload. B_ir=1[r∈F_i] là incidence task–resource; đối với H hiện tại r là file. H_ij=1[(BBᵀ)_ij>0] ở off-diagonal. G=(R,E_G,w) giữa resource được dựng trên pinned repo snapshot, độc lập một episode cụ thể.

Giữ tên ma trận chi phí là K_h, tránh nhầm với H task graph:

K_h[r,s]=h(r,s)={κ_r nếu r=s; w_rs nếu r≠s và relation được mô hình hóa; 0 nếu relation được mô hình xác định không đưa vào}.

q_ij=Σ_rΣ_s B_ir h(r,s)B_js=(B K_h Bᵀ)_ij, i≠j.

**[P]** h và tổng trên hai bundle đã là Eq.1 proposal. **[D]** B-matrix là cách viết/triển khai incidence rõ ràng; gọi q là interaction-cost proxy, không probability. B cố định chỉ cho footprint cố định. Khi agent chọn action a_i trong feasible A_i, phải dùng X_ir(a_i)=1[r∈a_i], và c_ij(a_i,a_j)=X_i K_h X_jᵀ mới đúng game proposal. Nếu mỗi task chỉ có duy nhất một bundle file, phần file của cost không tạo khả năng reroute: vẫn có thể chọn CI/tool hoặc admission/batching, nhưng không được tuyên bố đã kiểm định feasible file-bundle reallocation.

κ_r xử lý hai task cùng resource ngay cả G không có self-loop hoặc import relation. w_rs xử lý hai resource khác nhau có coupling. Bỏ κ sẽ bỏ mất direct sharing; dùng w thay κ nhầm dependency với contention cùng tài nguyên. κ/w≥0 và K_h đối xứng giữ pairwise symmetry của §3; directed import/call raw phải có rule symmetrization công khai, không giả vờ relation thực tế không có hướng. Nonnegative symmetric không cần đồng nghĩa positive semidefinite; proposal pairwise argument không đòi covariance-kernel interpretation.

### Granularity, evidence và missingness

Chọn atomic resource scheme. Một file và symbol nằm trong chính file đó không tự là hai chi phí độc lập. Bản đơn giản dùng FILE cho code; TEST/CI_WORKER/TOOL là channel riêng. Nếu dùng symbol-level, cần containment/aggregation rule hoặc chỉ dùng file như fallback khi symbol chưa đo được; không cộng cả parent và child cho cùng một event.

Graph code hiện lưu IMPORT/CALL/COCHANGE/COVERAGE và raw evidence, snapshot/cutoff/status; [model.py](../../src/data/graph/interaction/model.py) ghi `final_weight_formula = UNSPECIFIED_RAW_EVIDENCE_ONLY`. Do đó chưa có bằng chứng bốn layers đã thành final w được validate. Boolean import, call counts, co-change counts và coverage proportions khác đơn vị; cộng thẳng chúng không có cách diễn giải ổn định.

Nếu tương lai dùng w_rs=Σ_l θ_l φ_l(r,s): định nghĩa φ từng layer và support denominator trước; chẳng hạn structural presence là binary, historical co-change association dựa trên marginal exposure trong một past window, coverage là relation ở test–code hoặc projection được khai báo. Chọn normalization trên calibration/reference đã khóa, không max-scale theo evaluation graph để mỗi repo đổi đơn vị. θ_l≥0 là weights dimensionless nếu φ đã cùng thang; θ không biến score thành phút hoặc xác suất. θ chọn theo cơ chế/single-layer assumption hoặc học trên calibration với regularization; không gán 0,4/0,3/0,2/0,1 không căn cứ. Ablation direct-only, từng layer, leave-one-layer-out; các layer có thể trùng bằng chứng nên additive rule là giả định cần kiểm tra.

Missing coverage/call resolution phải lưu UNSUPPORTED/NOT_RUN/UNRESOLVED khác với OBSERVED_ABSENT. Model cố ý không dùng layer có thể đặt contribution layer bằng 0 theo model specification, nhưng đó không chứng minh relation ngoài đời bằng 0. Nếu layer cần cho một condition mà unavailable, condition phải unsupported hoặc fallback đã khai báo. Không chuyển không đo được thành zero coverage, không renormalize weights theo layer còn lại một cách ngầm định. Co-change/history chỉ từ trước cutoff, không lẫn post-base/evaluation changes.

### Delay, units và double counting

Load tại thời điểm t là n_r(a,t)=Σ_{i active tại t}X_ir(a_i,t); không phải tổng tất cả task sẽ chạm r trong cả episode. CI congestion có d_r(k) là per-user waiting/service burden không giảm trong model; empirically nonmonotone noise cần fit/constrain và kiểm tra. Source history có thể giúp prior, nhưng CI runner/toolchain/arrival distribution hiện tại cần calibration riêng.

Theo proposal:

c_i=Σ_{r∈a_i}d_r(n_r)+γΣ_{j≠i}q_ij;
Cost=Σ_r n_r d_r(n_r)+2γΣ_{i<j}q_ij.

Factor 2 là accounting mỗi pair gây chi phí cho cả hai agent trong định nghĩa proposal, không lỗi cần tự sửa. Nếu label calibration là total pair harm, phải phân bổ/scale cho nhất quán thay vì lại nhân đôi cùng phút. Nếu d tính phút và q là count thì γ phải mang phút/count hoặc mọi thành phần phải quy về một dimensionless declared utility. Full-suite correctness không được suy chỉ từ Cost giảm.

Ledger outcome nên tách queue wait, useful service, invalidated rerun/rework, merge repair. Một wasted test-minute không được vừa ở conflict cost vừa ở congestion delay tổng. Có thể chia delay riêng queue-only, conflict riêng rework hoặc mô hình tổng khác với accounting rõ. Proposal ví dụ expected rebuild trong d_r khiến giao nhau này cần được làm rõ trước khi fit.

### Hai phiên bản đề xuất

**Bản tối giản có thể bảo vệ ngay về giả định:** FILE incidence; κ_file=1 count unit, off-diagonal w=0; q_ij=|F_i∩F_j|, CI queue delay riêng. Nó đo shared-file exposure, không calibrated conflict cost. Đây là direct-only ablation/reference của PACT, không được thay toàn bộ inter-resource claim bằng nó. Bản tiếp theo để thử giả thuyết inter-resource có thể dùng đúng một layer static import đã symmetrize, một λ≥0 được khai báo và sensitivity sweep trước outcomes; λ là giả định cơ chế, không probability. Không cần ghép bốn layer ngay.

**Bản calibrated sau:** trước hết chọn target (P(textual), P(build), P(test), semantic labels hoặc expected rework cost), đơn vị/timestamp và eligibility. Calibration phải có cả conflict/non-conflict, gồm successful and failed attempts theo sampling rule. Split discovery/calibration với held-out confirmation ở cấp repo hoặc dependency groups chứa task tái sử dụng; nếu split trong Frozen-64 thì cũng cần approval vì giảm evaluation support. Merge-Bench có thể giúp feature hypotheses/prior, nhưng tập đã chọn conflict không tự cho denominator hoặc calibration probability của SWE-smith controlled execution.

Report association và monotonic trends của δ,ρ/profile với từng outcome bằng effect size và repo-level CI; calibration curves/Brier hoặc proper scoring nếu dự đoán probability, riêng discrimination; kiểm tra N,A,repo-size strata và uncertainty. Không coi absence significance là equivalence, không causal. Freeze feature/threshold/weights trước held-out; không chọn chúng để tối đa hóa advantage PACT. Không calibrate risk từ evaluated PACT outcomes rồi dùng chính outcome đó như validation độc lập.

### Oracle boundary và balanced candidate

[normalize.py](../../src/data/sources/swesmith/normalize.py) lấy target_files trực tiếp từ b-side diff headers của dataset `patch`. Đây là reference-patch-derived footprint dùng được cho benchmark construction và retrospective analysis, không bằng chứng scheduler có thể biết trước. Main §3.2 yêu cầu upstream localization, chưa có harness xác minh information flow. Phải phân biệt B_ref (oracle/reference), B_pred (pre-run prediction), B_observed (runtime logs). Tên condition `ORACLE_FOOTPRINT` phải hiển thị nếu scheduler nhận B_ref; các method comparators cần cùng information access trừ khi chính information là ablation.

Balanced: kiểm tra nhỏ xác nhận 288 assignments, 3.090→2.999 tasks, 29 episode đổi. Mạnh hơn summary H: multiset file footprints giống nhau trong từng assignment, và η_file drift=0. Nếu h file-only cố định, B K_h Bᵀ tương đương sau hoán vị task rows; không nên phủ nhận bất biến có điều kiện này. Nhưng giữ summary H nói chung không suy ra giữ B; và ngay cả B_file giữ nguyên cũng không bảo đảm symbol/test footprints, thời lượng, semantics, feasible actions, task-specific weights hoặc difficulty. Chưa có outcome để kiểm tra các phần đó.

Audit trước báo inverse-Simpson diversity 2054,847→1989,008 (−3,204%), max reuse=13, within-repo mean task Jaccard +0,010081. Đây là giá diversity của budget candidate, không bằng chứng method-effect sample size chỉ giảm đúng 3,2%. Candidate không được promote chỉ vì các structural checks đạt.

## 8. Việc có thể làm ngay và decision gate

**Có thể làm ngay, không cần đổi chính thức:** dùng evidence hiện có để viết amendment options; thống nhất thuật ngữ N_tasks/A/k(t), breadth/density; thiết kế information-boundary contract B_ref/B_pred/B_observed; định nghĩa riêng outcomes và missingness; xác định contrasts cần common support; lập single-layer/direct-only ablation specification và delay accounting. Những việc này là đặc tả để duyệt, không phải benchmark run.

**GVHD cần quyết định trước freeze:**

1. Mục tiêu thực nghiệm là real controlled execution hay simulation-first, và claims tương ứng.
2. Giữ old thirds với scope amendment, hay dùng actual-δ coverage primary, hay sửa common cutoffs để giữ ba nhóm/20 repo. Không thể đồng thời giữ mọi old constraint đã bị certificate loại.
3. Sampling target/estimand và phần nào cần 20 repo; không tự xem unbalanced sample đã được chấp nhận. Revisit power với số independent repos thực, không thêm seeds để thay repo.
4. Hai axis task count/agent capacity và CI capacity; điều kiện nào trực tiếp kiểm định H3.
5. Resource granularity, observability/oracle condition, feasible bundles và units/cost partition.
6. Discovery/calibration/held-out partition, đặc biệt nếu dùng Frozen-64 cho pilot.
7. Có chấp thuận 29 replacements của balanced với reuse/diversity trade-off hay không; đây là gate riêng với sampling design.

**Hành động nhỏ nhất tiếp theo:** trình một amendment ngắn với hướng ưu tiên actual-δ coverage, giữ paired method comparisons và agent-scalability arm; đính kèm hai fallback: common-cutoff revision có support nhưng semantics đổi, hoặc old-thirds scope revision. Chỉ sau lựa chọn đó mới kiểm tra selection/budget cho thiết kế đã chọn. Không cần search thêm N32LOW/N64LOW dưới old constraints; N64MED search repo cuối không thể cứu mục tiêu 20, nên chưa đáng mở rộng trước quyết định.

## Nguồn nghiên cứu và giới hạn vận dụng

1. **Altman, D. G.; Royston, P. (2006).** [The cost of dichotomising continuous variables](https://pmc.ncbi.nlm.nih.gov/articles/PMC1458573/), BMJ 332:1080, DOI 10.1136/bmj.332.7549.1080. Bài cảnh báo mất thông tin khi chia biến liên tục, không chứng minh mọi stratified sampling sai. [L] Hỗ trợ giữ actual values khi phân tích; [D] cách áp dụng vào δ của PACT (vốn rời rạc theo N) là đề xuất, không theorem từ bài. Bản publisher/indexed abstract hỗ trợ nội dung này; full-text endpoint gặp hạn chế truy cập trong lần đọc, nên không dùng numerical power claim của bài làm kết quả PACT.
2. **Dias, K.; Borba, P.; Barreto, M. (2020).** [Understanding predictive factors for merge conflicts](https://pauloborba.cin.ufpe.br/publication/2020understanding_predictive_factors_for_merge_conflicts/2020ISTPredictiveFactorsForMergeConflicts.pdf), Information and Software Technology 121:106256, [DOI](https://doi.org/10.1016/j.infsof.2020.106256). [L] Trong mẫu Rails/Django, những yếu tố liên quan occurrence không đồng nghĩa dự đoán conflict extent; tác giả lưu ý số conflicts/files cũng không phản ánh chính xác độ khó sửa. Không suy thành định luật cho SWE-smith hay mọi severity model.
3. **Brun, Y.; Holmes, R.; Ernst, M. D.; Notkin, D. (2011).** [Proactive Detection of Collaboration Conflicts](https://people.cs.umass.edu/brun/pubs/pubs/Brun11fse.pdf), ESEC/FSE. [L] Phân biệt textual, build và test conflict; text merge sạch chưa bảo đảm build/tests. [D] Với PACT, lưu outcomes riêng và thêm semantic adjudication khi có oracle phù hợp; không tự đồng nhất semantic conflict với mọi test failure. Toolchain/test không chạy được không phải non-conflict.

Nguồn PACT phụ trợ: [audit entrypoint](../../interaction_graph_v1/workload_revision_v1/README.md), [threshold status](../../../docs/reports/06-threshold-audit-and-protocol-status.md), [graph model](../../src/data/graph/interaction/model.py), [certificate implementation](../../src/data/benchmark/concurrent_swe/workload_revision/search.py), [small-check evidence](evidence_checks.json). Những phát biểu support/candidate không phải kết quả performance. Không có threshold/cost model nào được báo cáo ở đây là đã được conflict-outcome validation.
