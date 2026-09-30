# Kế hoạch chỉnh sửa `main_revised_2`: từ major revision đến submission candidate

## 1. Mục tiêu

Chuyển `manuscript/main_revised_2.tex` và các artifact được sinh tự động từ trạng thái
**partial confirmatory draft** thành một manuscript có câu chuyện khoa học hoàn chỉnh,
trả lời trực tiếp RQ1--RQ4, sử dụng hết thông tin cần thiết trong kết quả confirmatory,
và không vượt quá phạm vi static allocation đã được khóa trong `docs/PLAN.md`.

Kết quả cuối phải làm rõ ba phát hiện trung tâm:

1. PACT cải thiện mạnh so với Independent Choice;
2. PACT gần nghiệm tối ưu và gần Centralized Greedy trên các instance đủ điều kiện;
3. lợi ích gia tăng của từng price component có thể rất nhỏ, và phải được báo cáo như
   một null/boundary finding thay vì bị che hoặc diễn giải quá mức.

## 2. Phạm vi và nguyên tắc bắt buộc

### Trong phạm vi

- Thiết kế lại tables và figures cho RQ1--RQ4.
- Hoàn thiện workload/evidence coverage, statistical summary và finding blocks.
- Đồng bộ Methods với implementation và analysis pipeline thực tế.
- Viết lại Abstract, Results, Discussion và Conclusion từ evidence đã xác nhận.
- Kiểm tra provenance, submission build, bố cục ACM và anonymous-review safety.

### Ngoài phạm vi

- Không thêm research question, baseline hoặc metric mới chỉ để làm kết quả đẹp hơn.
- Không đưa throughput, latency, makespan, patch correctness hoặc developer productivity
  vào claim của nghiên cứu static allocation.
- Không thay đổi protocol, frozen parameters hoặc population sau khi đã xem kết quả,
  trừ khi phát hiện correctness bug; khi đó phải invalidate và chạy lại phần bị ảnh hưởng.
- Không dùng pilot, candidate, builder-smoke hoặc audit-only output làm paper evidence.
- Không chép tay số liệu vào LaTeX; mọi số phải đi qua renderer.

### Evidence contract

Chỉ artifact có `evidence_class=confirmatory` và `reportable=true` được phép sinh claim,
table hoặc figure. Chuỗi provenance bắt buộc:

```text
frozen inputs
  -> canonical traces
  -> episode-level CSV
  -> repository-level/statistical summaries
  -> generated LaTeX/PDF
  -> manuscript
```

Giữ nguyên các invariant: `pi_i(a_i)=D_i`, quy ước pair cost `2 gamma`, phân biệt
workload graph `H` và interaction graph `G`, và repository là đơn vị generalization.

## 3. Baseline hiện tại cần bảo toàn

- Target source: `manuscript/main_revised_2.tex`.
- Target PDF: `output/pdf/main_revised_2.pdf`.
- Đã có: `primary_results.tex`, `ablation_results.tex`, `density_tradeoff.pdf`,
  `optimality_gap.pdf`, `scaling.pdf`.
- Còn thiếu: workload table, statistical summary, RQ1 primary-effect figure, RQ3
  ablation figure, RQ1--RQ4 finding blocks, abstract result, discussion summary và
  conclusion findings.
- Source, renderers, tests và generated artifacts đang có thay đổi chưa commit. Không
  được reset, checkout, regenerate hàng loạt hoặc ghi đè trước khi chụp inventory/diff.

## 4. Target artifact set

### Tables trong main paper

| ID | Mục đích | Nội dung bắt buộc |
|---|---|---|
| T1 | Workload/evidence coverage | repositories, episodes, task-count/density/capacity ranges, candidate-set distribution, exclusions, exact-solver coverage |
| T2 | Primary effectiveness | absolute modeled cost, paired relative delta, 95% repository-bootstrap CI, congestion/conflict components, repository N, episode N |
| T3 | Exact reference và effort | verified optimality gap, exact coverage, timeout/exclusion; decisions và activations ở cột hoặc panel riêng |
| T4 | Ablation | full PACT, congestion-only, interaction-only, no-price, log-linear; total/component deltas, common-cohort N và precision đủ phân biệt null effects |

### Figures trong main paper

| ID | RQ | Thiết kế mục tiêu | Quyết định với figure hiện tại |
|---|---|---|---|
| F1 | Overview | một sơ đồ duy nhất: frozen demand -> candidates -> two prices -> local updates -> settled placement | gộp vai trò Figure 1/2 hoặc giữ Figure 2 ở appendix |
| F2 | RQ1 | repository-level paired-effect forest/dot plot; aggregate CI; đường SESOI `-10%` | tạo mới `primary_effect.pdf` |
| F3 | RQ1/RQ4 | cost và normalized exposure theo density, có uncertainty và tên method đọc được | thiết kế lại `density_tradeoff.pdf` |
| F4 | RQ2 | optimality-gap distribution/interval với exact-eligible N | thay boxplot nhãn xoay hiện tại |
| F5 | RQ3 | paired ablation effect cho total, congestion và conflict; log-linear tách rõ cohort | tạo mới `ablation.pdf` |
| F6 | RQ4 | small multiples cho task count/capacity/density hoặc predicted marginal effects | giản lược `scaling.pdf`; phần phụ đưa appendix |

## 5. Dependency graph

```text
Task 0: Preserve state
    -> Task 1: Evidence/claim audit
        -> Task 2: Generated-artifact contract
            -> Task 3: Workload/statistics tables
            -> Task 4: RQ1
            -> Task 5: RQ2
            -> Task 6: RQ3
            -> Task 7: RQ4
                -> Checkpoint A: Empirical story frozen
                    -> Task 8: Methods/implementation alignment
                    -> Task 9: Conceptual figures and space
                        -> Task 10: Narrative rewrite
                            -> Task 11: Submission validation
```

Tasks 4--7 chỉ được làm song song sau khi Task 2 khóa schema và estimand. Task 10 phải
đợi Checkpoint A để tránh viết prose theo kết quả dự đoán.

## 6. Kế hoạch thực thi

### Task 0: Bảo toàn worktree và xác định canonical target

**Mô tả:** Ghi lại trạng thái hiện tại trước khi chỉnh renderer hoặc generated artifact.
Không xử lý hay xóa các thay đổi không thuộc manuscript revision.

**Actions:**

- Lưu named-file inventory và diff cho `main_revised_2.tex`, hai renderer, analysis test
  và toàn bộ generated artifact.
- Xác nhận `main_revised_2.tex` là working source; chưa promote sang `main.tex`.
- Lập danh sách file nào là source, generated output và read-only confirmatory input.

**Acceptance criteria:**

- [ ] Không có thay đổi hiện hữu nào bị mất hoặc bị ghi đè ngoài ý muốn.
- [ ] Mỗi file liên quan có owner và trạng thái source/generated/input rõ ràng.
- [ ] Regeneration chỉ nhắm đúng output đã khai báo.

**Verification:**

```bash
rtk git status --short
rtk git diff -- manuscript/main_revised_2.tex artifact/scripts/render_results.py artifact/scripts/render_figures.py artifact/tests/test_analysis_protocol.py
rtk git diff --check
```

**Dependencies:** Không.  
**Scope:** XS; không sửa scientific content.

### Task 1: Lập claim-to-evidence matrix và khóa câu chuyện khoa học

**Mô tả:** Đối chiếu từng RQ, contribution và câu trong Abstract/Conclusion với artifact
hoặc theorem thực sự hỗ trợ nó.

**Actions:**

- Tạo matrix: claim, estimand, population, comparator, artifact, evidence class, status.
- Gắn nhãn từng claim: `supported`, `needs-generated-artifact`, `must-weaken`, `remove`.
- Chốt narrative: strong improvement vs Independent; near-optimal solution quality;
  small/null incremental price effects; robustness chỉ trong các registered factors.

**Acceptance criteria:**

- [ ] Mọi claim định lượng có một artifact confirmatory duy nhất làm nguồn.
- [ ] Không có claim runtime/software-quality hoặc causal claim vượt thiết kế.
- [ ] RQ3 null result được ghi thành finding cần giải thích, không phải lỗi cần che.

**Verification:** Review matrix cùng `docs/PLAN.md`, protocol checksum và generated-file
headers; không dùng PDF wording làm nguồn chân lý.

**Dependencies:** Task 0.  
**Files likely touched:** một note/audit nhỏ dưới `manuscript/research/`; không sửa result.

### Task 2: Khóa contract cho generated manuscript artifacts

**Mô tả:** Sửa điểm nghẽn gốc: renderer hiện chỉ tạo một phần table/figure và chưa tạo
finding prose. Contract phải được khóa trước khi thiết kế từng RQ.

**Actions:**

- Định nghĩa output manifest gồm T1--T4, F2--F6 và các file:
  `abstract_result.tex`, `rq1_finding.tex` ... `rq4_finding.tex`,
  `discussion_summary.tex`, `conclusion_findings.tex`, `statistics_summary.tex`.
- Mỗi output ghi source hashes, protocol/method/parameter checksums, evidence classes,
  `reportable`, population filters và exclusions.
- Submission mode fail nếu thiếu output, mixed evidence class, unmatched cohort hoặc
  renderer phát hiện denominator/coverage không hợp lệ.

**Acceptance criteria:**

- [ ] Renderer tạo đúng toàn bộ manifest hoặc từ chối rõ lý do; không partial success.
- [ ] Không số liệu nào được hard-code trong `main_revised_2.tex`.
- [ ] Một test nhỏ bắt được missing artifact và non-confirmatory contamination.

**Verification:** Chạy targeted analysis/render tests; kiểm tra generated headers và
`git diff --check` trước khi tiếp tục.

**Dependencies:** Task 1.  
**Files likely touched:** `artifact/scripts/render_results.py`,
`artifact/scripts/render_figures.py`, `artifact/tests/test_analysis_protocol.py`.

### Task 3: Hoàn thiện workload, coverage và statistical-decision reporting

**Mô tả:** Cho reviewer biết population thực sự là gì trước khi nhìn effect size.

**Actions:**

- Sinh T1 với repository N nổi bật; episode N chỉ là paired observations, không phải
  independent sample size.
- Báo distribution/range của task count, density, validation capacity, candidates và
  số episode bị loại theo từng reason.
- Sinh statistical summary: primary estimand, SESOI, bootstrap unit, multiplicity family,
  zero-denominator handling, leave-one-repository-out và exact-reference eligibility.

**Acceptance criteria:**

- [ ] Reader xác định được population, generalization unit và coverage mà không đọc artifact.
- [ ] Tổng included/excluded reconcile với input rows.
- [ ] Solver timeouts/incumbents không bị gọi là verified optimum.

**Verification:** Recompute counts độc lập từ sealed summaries; totals và exclusions phải
khớp renderer output.

**Dependencies:** Task 2.  
**Generated outputs:** `workload_table.tex`, `statistics_summary.tex`.

### Task 4: Làm lại RQ1 -- coordination effectiveness

**Mô tả:** Biến kết quả `-21.0%` so với Independent Choice thành headline có uncertainty,
heterogeneity và component explanation, đồng thời không giấu khoảng cách rất nhỏ với
greedy mạnh hơn.

**Actions:**

- Thiết kế F2: một point/interval cho mỗi repository, aggregate repository-weighted CI,
  zero-effect line và SESOI `-10%`; không để episode count tạo cảm giác pseudo-replication.
- Mở rộng T2 bằng absolute cost và congestion/conflict components; báo các comparator
  theo cùng direction/sign convention.
- Viết `rq1_finding.tex`: headline vs Independent, CI và practical threshold; sau đó nêu
  Fixed-order/Conflict-aware/Centralized như boundary của gain.

**Acceptance criteria:**

- [ ] Figure cho thấy cả aggregate effect lẫn repository heterogeneity.
- [ ] Table giải thích improvement đến từ congestion, conflict hay cả hai.
- [ ] Prose phân biệt statistical significance với practical significance.

**Verification:** Spot-check ít nhất một repository và aggregate CI từ statistics output;
caption định nghĩa dấu âm và denominator.

**Dependencies:** Tasks 2--3.  
**Outputs:** `primary_effect.pdf`, revised `primary_results.tex`, `rq1_finding.tex`.

### Task 5: Làm lại RQ2 -- optimality và computational effort

**Mô tả:** Tập trung vào finding mạnh: PACT có verified optimality gap khoảng `0.1%`,
nhưng Centralized Greedy gần như bằng optimum và phải được thừa nhận rõ.

**Actions:**

- Thay boxplot nhãn xoay bằng dot/interval, violin/ECDF gọn hoặc repository-level summary;
  dùng tên hiển thị, không dùng snake_case.
- T3 tách solution quality khỏi effort: gap/coverage/exclusions ở phần chính; decisions,
  activations và candidate evaluations ở panel/cột riêng.
- Viết RQ2 theo thứ tự: verified gap, exact coverage, strongest centralized reference,
  extra local-search effort, giới hạn từ timeouts/ineligible instances.

**Acceptance criteria:**

- [ ] Mọi gap chỉ dùng solver-certified optimum.
- [ ] Figure/table hiển thị exact-eligible N và timeout/exclusion count.
- [ ] Không dùng wall-clock như modeled outcome; solver runtime chỉ là diagnostic nếu cần.

**Verification:** Reconcile exact rows với `solver_optimality_proven` và
`solver_solution_verified`; kiểm tra không có incumbent bị nhập vào denominator.

**Dependencies:** Tasks 2--3.  
**Outputs:** revised `optimality_gap.pdf`, exact/effort table, `rq2_finding.tex`.

### Task 6: Làm lại RQ3 -- mechanism attribution và null finding

**Mô tả:** Đây là task có rủi ro khoa học cao nhất. Current rounded results cho thấy
interaction-only, congestion-only và no-price gần như không khác full PACT; paper phải
định lượng độ nhỏ này và điều chỉnh claim cơ chế tương ứng.

**Actions:**

- T4 dùng precision đủ để không biến mọi effect thành `0.0%`; thêm absolute paired delta,
  component deltas, repository N, episode N và common-cohort flag.
- F5 là paired-effect forest/small-multiple cho total, congestion và conflict; log-linear
  được tách hoặc đánh dấu vì cohort `5,832` khác cohort `139,968`.
- Viết RQ3 như null/boundary result nếu CI nằm trong vùng negligible; phân biệt theorem
  alignment với empirical necessity của từng price.

**Decision gate:**

- Nếu full PACT không hơn no-price/one-price một cách practically meaningful, sửa
  contribution từ “both prices drive empirical gains” thành “pricing provides alignment;
  observed gains are largely reproducible by simpler response variants in this regime”.
- Chỉ giữ mechanistic superiority claim nếu pre-specified contrast và CI thực sự hỗ trợ.

**Acceptance criteria:**

- [ ] Không so trực tiếp cohorts khác nhau mà không ghi rõ.
- [ ] Null result được trình bày nổi bật, không chỉ nằm trong appendix.
- [ ] Abstract/Introduction không claim empirical necessity trái với ablation.

**Verification:** Independent paired recomputation cho từng ablation contrast và component;
kiểm tra rounding sau cùng không đảo diễn giải.

**Dependencies:** Tasks 1--3.  
**Outputs:** revised `ablation_results.tex`, `ablation.pdf`, `rq3_finding.tex`.

### Task 7: Làm lại RQ4 -- robustness và boundary conditions

**Mô tả:** Thay scaling figure đông và thiếu uncertainty bằng các interaction plots trả lời
đúng task count, density, capacity, topology, gamma, activation order và repository.

**Actions:**

- Chọn tối đa ba moderator chính cho main paper dựa trên preregistration, không dựa trên
  độ đẹp của effect; các moderator còn lại chuyển appendix.
- F3/F6 dùng uncertainty band/interval, cùng method colors, cùng display names và facet
  scales có thể so sánh; tránh legend sáu method dưới ba panel nhỏ.
- Báo leave-one-repository-out hoặc repository heterogeneity; nêu strongest null/negative
  boundary thay vì chỉ kể positive trend.

**Acceptance criteria:**

- [ ] Mỗi main-paper panel trả lời một registered interaction/robustness question.
- [ ] Figure không dùng raw episode means nếu claim là repository-weighted.
- [ ] `rq4_finding.tex` nêu ít nhất một điều kiện PACT ít hoặc không có leverage.

**Verification:** So sánh plotted aggregates với adjusted model/repository bootstrap;
kiểm tra method ordering, axes, units và uncertainty captions.

**Dependencies:** Tasks 2--3.  
**Outputs:** revised `density_tradeoff.pdf`, `scaling.pdf`, `rq4_finding.tex`.

## Checkpoint A: Khóa empirical story

- [ ] T1--T4 và F2--F6 đều được sinh từ confirmatory/reportable data.
- [ ] RQ1--RQ4 mỗi RQ có một headline, CI/effect, strongest comparator và boundary.
- [ ] Repository N, episode N, exclusions và cohort differences được báo nhất quán.
- [ ] Không còn placeholder trong Results.
- [ ] Nhóm tác giả phê duyệt cách diễn giải null result RQ3 trước khi rewrite toàn bài.

### Task 8: Đồng bộ Methodology với implementation đã chạy

**Mô tả:** Loại bỏ prose được viết trước implementation và mô tả đúng executed protocol.

**Actions:**

- Audit từng đoạn Methods theo `implemented behavior -> logged field -> analysis use`.
- Giữ scientific semantics: demand/candidates, initialization, tie-breaking, stopping,
  factors, outcomes, estimands và exact-reference rule.
- Chuyển checksums, registry IDs, JSONL schema, process supervision, CLI flags và file paths
  sang replication package/appendix.

**Acceptance criteria:**

- [ ] Không có mô tả phương pháp nào chỉ tồn tại trong proposal nhưng không được chạy.
- [ ] Baselines dùng cùng manifest, candidate space, parameters và evaluator.
- [ ] Methodology mô tả repository weighting và component outcomes đúng renderer.

**Verification:** Trace sample cho mỗi method từ manifest qua CSV tới table; tìm và xử lý
các từ khóa implementation leakage trước khi build.

**Dependencies:** Checkpoint A.  
**Files likely touched:** `main_revised_2.tex`; artifact docs chỉ khi thực sự sai.

### Task 9: Tinh gọn conceptual figures và phân bổ page budget

**Mô tả:** Giảm hai figure giải thích mechanism đang trùng vai trò để dành không gian cho
evidence quan trọng hơn.

**Actions:**

- Giữ một overview figure duy nhất thể hiện input, decision, two-price update và output.
- Chuyển motivating example thành một panel nhỏ trong overview hoặc appendix.
- Rút caption xuống: what is shown, encoding, takeaway; không lặp cả paragraph Methods.

**Acceptance criteria:**

- [ ] Conceptual content chiếm không quá khoảng một trang main paper.
- [ ] Labels đọc được ở kích thước một cột/hai cột thực tế.
- [ ] Không có thông tin thiết yếu nào chỉ tồn tại trong hình.

**Verification:** Render PDF và kiểm tra ở 100% zoom; caption và prose không lặp nhau.

**Dependencies:** Task 8.  
**Outputs:** revised Figure 1; Figure 2 merged, moved hoặc removed.

### Task 10: Viết lại manuscript theo finding đã khóa

**Mô tả:** Viết lại narrative sau khi tables/figures ổn định để tránh prose dẫn dắt kết quả.

**Actions theo section:**

1. **Title/Abstract:** problem, mechanism, theoretical alignment, strongest empirical
   result, strongest boundary; abstract result lấy từ generated macros.
2. **Introduction/Contributions:** ba contribution: formulation, alignment mechanism,
   empirical evidence/boundaries. Không claim rằng cả hai prices đều empirically necessary
   nếu RQ3 không hỗ trợ.
3. **Results:** mỗi RQ dùng cấu trúc `finding -> effect/CI -> comparator -> mechanism ->
   boundary`; không viết tuần tự “Table X shows”.
4. **Discussion:** giải thích vì sao large gain vs Independent nhưng small gain vs strong
   greedy; phân biệt theoretical correctness với marginal empirical value.
5. **Threats/Conclusion:** static-allocation boundary chỉ lặp ở nơi cần thiết; conclusion
   trả lời RQ1--RQ4 bằng một positive claim và một boundary.

**Acceptance criteria:**

- [ ] Abstract và Conclusion không chứa placeholder hoặc hand-entered result.
- [ ] Mỗi contribution được hỗ trợ bởi theorem hoặc generated confirmatory artifact.
- [ ] RQ3 null result nhất quán giữa Abstract, Results, Discussion và Conclusion.

**Verification:** Claim-to-evidence audit lần hai; search placeholder/boundary repetition;
fresh reviewer đọc PDF mà không cần biết implementation nội bộ.

**Dependencies:** Tasks 8--9 và Checkpoint A.  
**Files likely touched:** `main_revised_2.tex`, generated finding fragments.

### Task 11: Submission build, visual QA và anonymity gate

**Mô tả:** Xác nhận đây là submission candidate, không chỉ là PDF compile thành công.

**Actions:**

- Build draft và `submissionbuild`; missing artifact phải fatal trong submission mode.
- Kiểm tra citations, references, CCS concepts, anonymous metadata, DOI/volume placeholders,
  page budget, overfull/underfull boxes và tất cả rendered pages.
- Scan reviewer package cho tên/email/domain, username, home path, hostname, public repo URL,
  `.git`, remote và commit metadata.

**Acceptance criteria:**

- [ ] Submission build exit 0, không undefined citation/reference hoặc placeholder.
- [ ] Không figure/table bị cắt, chữ quá nhỏ, legend dùng internal identifiers hoặc caption
  thiếu population/unit/uncertainty.
- [ ] Không claim nào dựa trên non-confirmatory evidence; reviewer artifact anonymous.

**Verification commands:**

```bash
rtk pdflatex -interaction=nonstopmode -halt-on-error -output-directory=build main_revised_2.tex
rtk bibtex build/main_revised_2
rtk pdflatex -interaction=nonstopmode -halt-on-error -output-directory=build main_revised_2.tex
rtk pdflatex -interaction=nonstopmode -halt-on-error -output-directory=build main_revised_2.tex
rtk pdflatex -interaction=nonstopmode -halt-on-error -jobname=submission-check '\def\submissionbuild{1}\input{main_revised_2.tex}'
rtk pdfinfo build/main_revised_2.pdf
rtk git diff --check
rtk git status --short
```

Sau build, render và kiểm tra toàn bộ trang bằng Poppler. Không coi exit code 0 là đủ.

**Dependencies:** Task 10.  
**Scope:** M; validation và trình bày, không thay đổi scientific design.

## 7. Page-budget rule

Ưu tiên giữ trong main paper theo thứ tự:

1. RQ findings và uncertainty;
2. workload/coverage và exact-reference validity;
3. theory proposition/proof intuition;
4. method semantics cần để đánh giá fairness;
5. threats ảnh hưởng trực tiếp đến interpretation.

Cắt/chuyển appendix theo thứ tự:

1. duplicated conceptual example;
2. implementation/provenance internals;
3. full sensitivity grids;
4. per-repository auxiliary plots;
5. solver/process diagnostics.

Không cắt null result, exclusions hoặc denominator chỉ để tiết kiệm trang.

## 8. Rủi ro và biện pháp

| Rủi ro | Mức | Biện pháp |
|---|---:|---|
| RQ3 không hỗ trợ empirical necessity của two-price mechanism | Cao | Reframe contribution quanh alignment guarantee và near-optimal allocation; báo null result trung thực |
| Episode count lớn che repository N nhỏ | Cao | Repository-level estimates/plots; báo cả hai N và leave-one-repository-out |
| Cohort log-linear khác core ablations | Cao | Common-cohort comparison hoặc tách panel/table, không xếp hạng trực tiếp |
| Renderer trung bình trực tiếp episode rows | Cao | Khóa repository-weighted aggregation trước khi rewrite hoặc regenerate |
| Regeneration ghi đè dirty work | Cao | Task 0 inventory/diff; output paths explicit; named-file staging |
| Figure quá dày trong ACM two-column | Trung bình | Giảm số method/panel, dùng display names, uncertainty rõ, kiểm tra ở 100% zoom |
| Page budget vượt giới hạn | Trung bình | Gộp conceptual figures; đưa diagnostics/full sensitivities sang appendix |
| Prose cũ lệch implementation | Cao | Task 8 trace từng claim qua logged field và executed protocol |

## 9. Definition of Done

Manuscript chỉ được gọi là **submission candidate** khi đồng thời thỏa tất cả điều kiện:

- [ ] Không còn placeholder trong Abstract, Results, Discussion hoặc Conclusion.
- [ ] RQ1 và RQ3 có figure thực, không phải empty box.
- [ ] Mọi table/figure có provenance confirmatory, population, unit và uncertainty rõ.
- [ ] Tables báo repository N, episode N, exclusions và component outcomes phù hợp.
- [ ] RQ3 null/boundary result được phản ánh nhất quán trong claims.
- [ ] Methods khớp implementation và renderer thực tế.
- [ ] Submission mode fail-closed đã pass với đầy đủ artifact.
- [ ] PDF qua visual QA, ACM metadata/layout/citation checks và anonymity scan.
- [ ] `git diff --check` pass; chỉ named files thuộc revision được stage/commit.

## 10. Thứ tự commit đề xuất khi triển khai

1. `analysis: complete manuscript artifact contract`
2. `results: render workload and primary findings`
3. `results: add ablation and robustness evidence`
4. `docs(manuscript): align methods with executed protocol`
5. `docs(manuscript): rewrite findings and interpretation`
6. `docs(manuscript): finalize figures and submission layout`

Mỗi commit phải tự nhất quán, dùng named-file staging và chạy ít nhất targeted checks cộng
`rtk git diff --cached --check`. Không dùng `git add .`.
