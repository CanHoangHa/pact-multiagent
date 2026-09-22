# Báo cáo review draft marker so với `feat/pilot-data-manifests`

**Ngày review:** 2026-09-21  
**Manuscript được review:** `manuscript/main_revised_1.tex`  
**Nhánh đối chiếu:** `feat/pilot-data-manifests@7f068981`  
**Phạm vi:** 14 lệnh `\submissiontodo{...}` do bản draft đề xuất, cộng các vấn đề liên quan trực tiếp đến evidence gate  
**Chế độ:** read-only; không sửa manuscript, protocol, dataset, manifest hoặc result artifact

## 1. Kết luận điều hành

Không nên triển khai nguyên trạng toàn bộ 14 draft marker.

Nhánh `feat/pilot-data-manifests` đã cung cấp phần lớn cơ chế chạy và provenance cần
cho runtime: seed derivation, activation order, tie-breaking, initial allocation,
canonical trace, evaluator và repository-level bootstrap. Tuy nhiên, nhánh này không
đóng được các hứa hẹn mới mà `main_revised_1.tex` đưa thêm vào, gồm footprint-error
robustness, cross-workspace coupling `rho > 0`, construct validation, independent
execution outcome và mixed-effects model.

Phân loại đề xuất:

| Nhóm xử lý | Marker | Kết luận |
|---|---|---|
| Đóng bằng mô tả đúng implementation hiện có | 4, 9 | Không cần thay đổi protocol/code |
| Xóa hoặc thu hẹp vì ngoài active protocol | 3, 5, một phần 7, 11, 13 | Không mở thêm experiment sát deadline |
| Blocker cần freeze/implementation/quyết định | 6, 8, 10, 12, 14 | Phải xử lý trước confirmatory execution |
| Công việc citation | 1, 2 | Phải hoàn tất trước submission, không phụ thuộc pilot runtime |

### Readiness verdict

- **Scoped implementation:** có.
- **Pilot evidence:** chỉ là pilot/candidate/rehearsal.
- **Confirmatory-ready:** chưa thể kết luận từ nhánh này.
- **Reportable empirical result:** không có.
- **Submission-ready:** không.

Pilot payload v9 trên nhánh vẫn ghi `interaction_status: CANDIDATE`. Runtime-v5 có
trong nhánh là golden development rehearsal, không phải confirmatory release hay kết quả
có thể đưa vào paper.

## 2. Nguyên tắc review

Các quyết định dưới đây dùng `docs/PLAN.md` làm authority chính:

1. Nghiên cứu hiện hành là **trace-driven static allocation**, không phải end-to-end
   coding-agent benchmark.
2. Chỉ artifact có `evidence_class=confirmatory` và `reportable=true` mới được dùng cho
   claim, table hoặc figure trong paper.
3. Candidate, pilot, smoke và rehearsal artifact chỉ chứng minh plumbing/readiness.
4. Không mở rộng confirmatory scope nếu một limitation statement đã đủ trung thực và
   phù hợp với active protocol.
5. Manuscript phải mô tả implementation thực tế; không được biến proposed sensitivity
   thành experiment đã đăng ký.

## 3. Review từng draft marker

### Marker 1 — Audit các hệ thống coordination/admission 2025–2026

**Vị trí:** `manuscript/main_revised_1.tex:267`  
**Phân loại:** Giữ — công việc citation  
**Ưu tiên:** P1, trước submission

Nhánh pilot có các tài liệu baseline và một số ghi chú về admission control, nhưng không
có bibliography/reference audit đủ để sử dụng trực tiếp. Một số tài liệu archived còn
chứa projected values hoặc candidate system descriptions, nên không được dùng như bằng
chứng đã audit.

**Cần xử lý:**

- Audit nguồn gốc của các hệ thống gần nhất bằng publication chính thức.
- Thêm entry vào `manuscript/references.bib` và `manuscript/reference-audit.md`.
- So sánh theo đúng bốn trục: decision timing, state model, objective và cơ chế
  admit/serialize/price placement.
- Không đưa các hệ thống vào empirical comparator set nếu chưa có implementation fidelity
  và common-harness evidence.

**Tiêu chí đóng marker:** mọi citation được audit và related-work prose không chứa novelty
claim rộng hơn bằng chứng.

### Marker 2 — Marginal-contribution/distributed welfare-game literature

**Vị trí:** `manuscript/main_revised_1.tex:298`  
**Phân loại:** Giữ — công việc citation  
**Ưu tiên:** P1, trước submission

Không có nguồn marginal-contribution/welfare-game đã audit trên nhánh pilot.

**Cần xử lý:**

- Bổ sung một tập nguồn nền tảng nhỏ, trực tiếp liên quan đến marginal externality hoặc
  distributed utility design.
- Giới hạn novelty claim ở việc áp dụng local marginal-externality pricing cho
  repository-aware static placement.
- Không tuyên bố marginal-cost exact-potential design là đóng góp mới tổng quát.

**Tiêu chí đóng marker:** citation đã audit và novelty sentence được giới hạn đúng scope.

### Marker 3 — Footprint-error operator

**Vị trí:** `manuscript/main_revised_1.tex:362`  
**Phân loại:** Xóa/thu hẹp scope  
**Ưu tiên:** P0, trước protocol freeze

Nhánh pilot không có footprint perturbation operator, false-positive/false-negative
levels, seed contract, evaluator hoặc registered cells cho sensitivity này. Active
`docs/PLAN.md` không yêu cầu footprint-error experiment như một thành phần tối thiểu của
confirmatory study.

**Khuyến nghị:**

- Xóa footprint-error study khỏi confirmatory promises.
- Xóa generated input/figure tương ứng khỏi danh sách submission-required artifacts.
- Giữ limitation rằng primary evaluation dùng planner-visible/oracle footprint và chưa
  chứng minh deployment robustness khi footprint bị ước lượng sai.

Chỉ giữ marker nếu nhóm chấp nhận tạo protocol version mới, triển khai operator, đăng ký
levels và rerun toàn bộ methods trên cùng perturbed inputs.

**Tiêu chí đóng marker:** prose và artifact schema không còn hứa một sensitivity chưa có;
limitation vẫn được phát biểu rõ.

### Marker 4 — Unit hay weighted validation occupancy

**Vị trí:** `manuscript/main_revised_1.tex:389`  
**Phân loại:** Đóng bằng prose  
**Ưu tiên:** P0, sửa manuscript

Implementation hiện tại đã chọn unit occupancy:

- Mỗi task tạo một validation-worker occupancy unit.
- Required-test list là immutable metadata, không phải resource được charge riêng.
- `parameters.yaml` định nghĩa affine delay cho resource class `validation_worker`.

**Cần xử lý:** thay marker bằng một quyết định dứt khoát rằng study giữ unit validation
occupancy. Nêu đây là modeling simplification và không diễn giải test count thành runtime
hoặc lượng công việc.

Không nên thêm task weight ở thời điểm này vì thay đổi đó sẽ tác động đồng thời đến
theory, manifest, evaluator và mọi result cell.

**Tiêu chí đóng marker:** manuscript mô tả unit occupancy đúng implementation và không
hứa weighted demand.

### Marker 5 — Cross-workspace sensitivity `rho > 0`

**Vị trí:** `manuscript/main_revised_1.tex:421`  
**Phân loại:** Xóa/thu hẹp scope  
**Ưu tiên:** P0, trước protocol freeze

Không có implementation cho cross-workspace coupling. Active plan đã freeze interaction
lift sao cho chỉ cùng workspace mới tạo modeled co-location exposure; eventual merge cost
nằm ngoài model.

**Cần xử lý:**

- Xóa `rho > 0` khỏi planned confirmatory sensitivities.
- Xóa marker sau khi prose khẳng định đúng boundary.
- Giữ threat statement: tách workspace chỉ loại modeled co-location exposure, không loại
  eventual integration hoặc merge conflict.

**Tiêu chí đóng marker:** không còn câu nào ngụ ý replica separation loại bỏ merge risk;
không còn hứa sensitivity chưa được đăng ký.

### Marker 6 — Phương trình và construction policy của `h_abs`

**Vị trí:** `manuscript/main_revised_1.tex:478`  
**Phân loại:** Blocker  
**Ưu tiên:** P0, trước final manifest freeze

Nhánh pilot chứa đủ implementation để viết định nghĩa, nhưng có nhiều thế hệ policy nên
phải dùng artifact thực tế thay vì decision record cũ.

Policy phù hợp với frozen graph implementation hiện tại:

```text
h_abs(r,s) = |C_r ∩ C_s| / |C_r ∪ C_s|
```

Trong đó `C_r` là tập commit admissible thay đổi resource `r`. Implementation/release
hiện tại dùng:

- ancestry reachable từ pinned `base_commit`, gồm cả base commit;
- Git history với `--no-renames`;
- không threshold bổ sung;
- không normalization bổ sung;
- không large-commit truncation trong promoted policy;
- direct same-file collision weight bằng `1.0`;
- absent pair weight bằng `0.0`;
- commit timestamp chỉ là audit metadata; ancestry quyết định temporal admissibility.

Điểm cần đặc biệt xử lý: decision record cũ từng mô tả 365-day lookback, loại commit trên
100 files và follow rename. Không được ghép policy cũ này với graph release hiện hành.

**Cần xử lý:**

1. Viết đúng phương trình và policy thực tế vào paper.
2. Giải thích vì sao việc gồm pinned base commit không đưa target outcome tương lai vào
   graph.
3. Xác nhận final manifest release bind đúng graph checksum/freeze report.
4. Chỉ xóa marker khi interaction status không còn là candidate.

**Tiêu chí đóng marker:** paper, graph release và manifest binding mô tả cùng một policy
và cùng checksum lineage.

### Marker 7 — Normalization của `h_abs` và alternative delay family

**Vị trí:** `manuscript/main_revised_1.tex:514`  
**Phân loại:** Đóng một phần, xóa một phần  
**Ưu tiên:** P0

Nhánh pilot đã freeze:

- `h_abs` bằng co-change Jaccard và không normalization bổ sung;
- primary `gamma=1`;
- gamma sensitivities `0.25` và `4`;
- affine delay family trong `parameters.yaml`;
- capacity sensitivity bằng replica count.

Không có alternative monotone delay family đã đăng ký.

**Cần xử lý:**

- Thay phần normalization bằng câu mô tả quyết định hiện có.
- Giữ gamma/capacity sensitivity đã freeze.
- Xóa yêu cầu alternative delay family khỏi confirmatory promises.
- Giữ limitation rằng affine cost và relative class scaling là modeling choices.

**Tiêu chí đóng marker:** không còn hứa delay-family sensitivity ngoài protocol; paper
không mô tả `gamma=1` như physical calibration.

### Marker 8 — Budget-equivalence unit

**Vị trí:** `manuscript/main_revised_1.tex:603`  
**Phân loại:** Blocker  
**Ưu tiên:** P0, trước analysis freeze

Nhánh pilot ghi `candidate_scored` events, nhưng operational budget chưa tương đương:

- Với constructive methods, `max_decisions` chủ yếu đếm task placement decisions.
- Với PACT, `max_decisions` được dùng như activation budget.
- Số candidate được score có thể suy ra từ trace nhưng chưa phải frozen evaluator field
  dùng làm common budget unit.

Do đó manuscript chưa được phép nói các phương pháp chạy với “same budget” theo nghĩa
computational effort.

**Cần xử lý:**

- Dùng natural-termination comparison làm phân tích chính.
- Thêm `candidate_evaluation_count` vào common evaluator, được derive từ canonical trace.
- Dùng candidate evaluations như effort diagnostic, không đồng nhất nó với wall-clock.
- Chỉ gọi budget-matched khi exact rule và reporting path đã được freeze.

**Tiêu chí đóng marker:** một common effort field tồn tại cho mọi method và manuscript
không đánh tráo decisions, activations, candidate evaluations hoặc elapsed time.

### Marker 9 — PACT initialization và quan hệ với Independent Choice

**Vị trí:** `manuscript/main_revised_1.tex:632`  
**Phân loại:** Đóng bằng prose  
**Ưu tiên:** P0, sửa manuscript

Implementation thực tế:

- Adapter dùng placement đầu tiên theo lexicographic order làm complete
  `initial_allocation`.
- PACT và các ablation bắt đầu từ allocation này.
- Independent Choice chọn solo-minimum cho từng task và dùng runtime-seeded tie-break.
- Constructive greedy methods xây allocation từ rỗng; frozen initial allocation chỉ là
  fallback cho task chưa được place nếu budget kết thúc sớm.

**Cần xử lý:** viết đúng bốn semantics trên. Không nói tất cả methods cùng tối ưu từ một
complete initial allocation.

**Tiêu chí đóng marker:** initialization prose khớp `adapter.py`,
`independent_choice.py`, `greedy_common.py` và `pact.py`.

### Marker 10 — Dataset, population và episode sampling

**Vị trí:** `manuscript/main_revised_1.tex:812`  
**Phân loại:** Blocker  
**Ưu tiên:** P0, trước confirmatory execution

Nhánh pilot đã có provenance candidate:

- nguồn: SWE-Smith Python population;
- source population: 50,902 tasks trên 131 repositories;
- strict population: 50,066 tasks trên 129 repositories;
- hai repositories bị loại vì base commit không resolve được;
- sampling frame: 64 repositories từ strict population;
- pilot: 5 repositories;
- initial confirmatory allocation: 20 repositories;
- episode sampling dùng deterministic, repository-conditioned construction seeds;
- target files/tests là oracle fields dùng để xây fixed demand, không phải deployable
  pre-execution observations.

Tuy nhiên candidate lock vẫn ghi `CANDIDATE_NOT_FROZEN`, và pilot payload vẫn bind
candidate interaction input.

**Cần xử lý:**

1. Viết source/filter/revision/sampling rules vào Methods.
2. Nêu rõ language coverage hiện tại là Python.
3. Phân biệt source, strict, frame, pilot, confirmatory và reserve populations.
4. Xác nhận final promoted release và checksum trước khi gọi các số là final population.
5. Nêu rõ oracle-information boundary của target files và test metadata.

**Tiêu chí đóng marker:** Methods khớp final frozen release; không dùng candidate count
như confirmatory evidence.

### Marker 11 — Construct validation cho interaction graph

**Vị trí:** `manuscript/main_revised_1.tex:830`  
**Phân loại:** Xóa/thu hẹp scope  
**Ưu tiên:** P0

Nhánh pilot có MergeBench preparation với clean/conflict labels, nhưng readiness mới là
`READY_FOR_DISCOVERY_FIT`; held-out evaluation chưa chạy. Dataset này chưa được bind với
PACT graph construction, confirmatory episodes hoặc analysis protocol.

Vì vậy, MergeBench hiện không phải construct-validation evidence cho `G`.

**Khuyến nghị:**

- Xóa construct-validation table/figure khỏi required submission artifacts.
- Mô tả Git co-change là frozen structural proxy, không phải xác suất merge conflict.
- Giữ construct-validity threat và không diễn giải lower exposure thành lower real-world
  conflict risk.

Chỉ giữ marker nếu team đăng ký population, independent label, temporal split, negative
sampling, metrics và held-out analysis trước khi inspect confirmatory labels.

**Tiêu chí đóng marker:** hoặc có một frozen held-out protocol hoàn chỉnh, hoặc mọi
real-conflict interpretation đã được loại khỏi paper.

### Marker 12 — Seed controls và pseudo-replication

**Vị trí:** `manuscript/main_revised_1.tex:878`  
**Phân loại:** Blocker  
**Ưu tiên:** P0, trước cell-plan freeze

Nhánh pilot đã định nghĩa seed semantics:

| Thành phần | Control hiện tại |
|---|---|
| Episode construction/sampling | Construction seeds trong data decision record |
| Initial allocation | Không stochastic; first lexicographic placement |
| Activation order | `hash_shuffle_v1`, derive từ episode và seed slot |
| Independent Choice tie | Task-local SHA-256 seed từ runtime method seed |
| Log-linear sampling | `random.Random(runtime method seed)` |
| Analysis bootstrap | Seed 2027, 10,000 repository resamples |

Vấn đề còn lại là runtime protocol sinh sáu seed slots và sáu repetitions cho hầu hết
methods. Repetition index thay runtime method seed, nhưng activation order chỉ thay theo
seed slot. Một số deterministic methods vì vậy có thể lặp cùng một outcome.

Analysis v5 collapse effects trong cùng manifest trước repository aggregation, nên không
tự động nâng duplicate runs thành independent repositories. Tuy nhiên execution grid vẫn
có thể chạy thừa và manuscript chưa mô tả ranh giới replicate/reproducibility check đủ rõ.

**Cần xử lý:**

- Document seed mapping như bảng trên.
- Chứng minh mỗi counted stochastic replicate thay đổi một stochastic element.
- Với deterministic duplicate cells: loại khỏi final cell plan hoặc giữ như
  reproducibility checks nhưng không tính thành independent replicates.
- Freeze cách collapse repetitions trong analysis protocol.

**Tiêu chí đóng marker:** cell plan không tạo pseudo-replication và effective sample size
được báo cáo theo repository, không theo số trace.

### Marker 13 — Independent software outcome

**Vị trí:** `manuscript/main_revised_1.tex:907`  
**Phân loại:** Xóa/thu hẹp scope  
**Ưu tiên:** P0

Nhánh pilot không có frozen execution/integration outcome độc lập với modeled social
cost. MergeBench preparation không đủ điều kiện thay thế một external validation study.

**Khuyến nghị:**

- Xóa `generated/external_validation.tex` khỏi required submission artifacts.
- Xóa subsection hoặc chuyển thành explicit future-work/boundary statement.
- Giữ kết luận ở mức validated static-placement construct.
- Không claim patch correctness, task success, throughput, developer productivity hoặc
  end-to-end conflict reduction.

**Tiêu chí đóng marker:** paper không phụ thuộc vào một external outcome chưa tồn tại.

### Marker 14 — Mixed-effects robustness model

**Vị trí:** `manuscript/main_revised_1.tex:948`  
**Phân loại:** Blocker governance/analysis  
**Ưu tiên:** P0, trước confirmatory analysis freeze

Nhánh pilot đã triển khai:

- paired relative difference với Independent Choice;
- collapse theo manifest;
- equal repository weighting;
- repository bootstrap 10,000 samples;
- Holm adjustment cho ba greedy comparisons;
- exact-ILP filtering.

Nhánh chưa triển khai mixed-effects model. Ngoài ra có specification conflict:

- `docs/PLAN.md` đăng ký response `modeled_social_cost` với random repository effect.
- `main_revised_1.tex` đề xuất normalized `Delta` và nested
  `repository:episode` random effect.

**Cần xử lý:**

1. Chọn một specification duy nhất.
2. Đồng bộ `docs/PLAN.md`, runtime/analysis protocol, implementation và manuscript.
3. Quy định cách xử lý seed/repetition cells trong model.
4. Kiểm tra số repository clusters trước khi diễn giải asymptotic intervals.
5. Giữ model là robustness analysis; primary decision vẫn dựa vào repository bootstrap.

Nếu không đủ clusters hoặc không kịp triển khai, phải cập nhật authority và hạ model
thành descriptive repository-level sensitivity; không được giữ phương trình chưa chạy
trong final paper.

**Tiêu chí đóng marker:** executable analysis và manuscript sử dụng cùng response,
fixed/random effects, nesting và repeated-run rule.

## 4. Blocker ngoài 14 marker

### 4.1 Illustrative TikZ figures vi phạm evidence boundary

Các wireframe từ khoảng `manuscript/main_revised_1.tex:989` chứa point, line và bar với
tọa độ minh họa. Dù caption ghi “Draft layout only”, chúng vẫn mã hóa hình dạng kết quả
giả định. Điều này trái với `docs/PLAN.md`, vốn cấm invented numbers, illustrative values
và placeholder figures trong source.

**Cần xử lý:**

- Xóa toàn bộ fake curves, points, intervals và bars.
- Draft mode chỉ hiện text box thông báo artifact chưa được tạo.
- Submission mode tiếp tục fail-closed khi generated table/figure còn thiếu.
- Chỉ renderer từ eligible confirmatory traces mới được tạo final plots.

### 4.2 Protocol lineage không đồng nhất

Nhánh pilot chứa nhiều lớp artifact:

- pilot payload v9 yêu cầu runtime-confirmatory-v4;
- runtime-confirmatory-v5 tồn tại trên nhánh;
- golden active-v5 chỉ là synthetic development rehearsal;
- pilot interaction payload vẫn mang status candidate.

Final manuscript không được mô tả chung tất cả các lớp này như một “current frozen
protocol”. Cần chọn đúng final promoted release và ghi version/checksum lineage thống
nhất.

### 4.3 Hai `TODO(FSE-submission)` không phải scientific marker

Các comment tại `manuscript/main_revised_1.tex:123-125` yêu cầu:

- CCS concepts từ ACM CCS tool;
- metadata từ official FSE 2027 sample.

Đây là submission-packaging tasks. Xử lý sau khi scientific scope ổn định nhưng trước
final anonymous build.

## 5. Triage các marker ưu tiên cao có thể xử lý ngay

Tiêu chí ``xử lý ngay`` ở đây là chỉ cần sửa manuscript theo active protocol và
implementation đã có; không cần chạy experiment, tạo dữ liệu mới hoặc giả định candidate
artifact đã được freeze. Theo tiêu chí đó, có **7 marker có thể đóng ngay**, 1 marker có
thể giảm rủi ro claim ngay nhưng chưa đóng, và 4 marker P0 vẫn cần quyết định/freeze bên
ngoài manuscript.

| Thứ tự | Marker | Việc làm ngay | Trạng thái sau sửa |
|---:|---|---|---|
| 1 | 3 — footprint error | Xóa robustness study, required figure và mọi câu hứa confirmatory; giữ limitation về oracle footprint | Đóng |
| 2 | 11 — construct validation | Xóa required table/figure; gọi co-change là structural proxy và giữ construct-validity threat | Đóng nếu không mở protocol held-out mới |
| 3 | 13 — independent outcome | Xóa required external-validation artifact và end-to-end claim; chuyển thành boundary/future work | Đóng |
| 4 | 5 — `rho>0` | Xóa sensitivity chưa implement; giữ `rho=0` và nói rõ replica separation không loại merge risk | Đóng |
| 5 | 7 — normalization/delay family | Ghi Jaccard không normalize thêm, giữ gamma/capacity sensitivity, xóa alternative-delay promise | Đóng |
| 6 | 4 — validation occupancy | Chốt unit occupancy và nêu đây là modeling simplification; không thêm task weight | Đóng |
| 7 | 9 — initialization | Ghi đúng initialization riêng của PACT/ablations, Independent Choice và constructive greedy | Đóng |
| 8 | 8 — budget equivalence | Bỏ ngay cụm ``same budget``/``budget-matched``; chỉ giữ natural termination và effort diagnostics | Giảm claim ngay; chưa đóng cho đến khi common effort field được freeze |

Thứ tự trên ưu tiên xóa trước các promise tạo ra artifact hoặc evidence không tồn tại
(3, 11, 13), rồi mới đồng bộ các modeling choice đã được implementation quyết định
(5, 7, 4, 9). Đây là đường ngắn nhất để đưa draft về đúng runtime-v5 mà không mở rộng
confirmatory grid.

### P0 chưa nên coi là quick win

| Marker | Phần có thể viết trước | Điều kiện còn thiếu để đóng |
|---|---|---|
| 6 — `h_abs` | Chèn equation và construction policy từ implementation hiện tại | Final graph/manifest checksum và interaction status không còn candidate |
| 10 — dataset/population | Soạn source, filters, Python scope, oracle boundary và các tầng population | Promoted release và final checksum |
| 12 — seed controls | Chèn seed map và nguyên tắc repository là sampling unit | Final cell plan loại/collapse deterministic duplicates |
| 14 — mixed effects | Không nên giữ candidate equation như cam kết | Một specification được governance chốt và implement, hoặc chính thức bỏ/hạ cấp model |

Marker 1–2 là P1 citation work: có thể bắt đầu ngay nhưng không nên chen trước P0 vì
không giảm rủi ro evidence boundary bằng các sửa đổi trên. Hai TODO ACM/CCS là P2.

Ngoài marker, việc xóa dữ liệu minh họa khỏi các TikZ placeholder là **P0 làm ngay**:
draft mode chỉ nên hiện text box; không nên giữ point, curve, interval hoặc bar giả định.

## 6. Kế hoạch xử lý đề xuất

### P0-A — Thu hẹp draft về active protocol

- [ ] Xóa footprint-error confirmatory promise và figure.
- [ ] Xóa `rho > 0` sensitivity.
- [ ] Xóa alternative delay-family promise.
- [ ] Xóa construct-validation result artifacts nếu không có frozen held-out protocol.
- [ ] Xóa independent execution/external-validation result artifact.
- [ ] Xóa illustrative TikZ data shapes.

### P0-B — Đóng scientific/protocol blockers

- [ ] Đồng bộ exact `h_abs` equation, history policy và manifest binding.
- [ ] Freeze common effort diagnostic hoặc bỏ claim “same budget”.
- [ ] Promote/freeze final dataset and manifest release.
- [ ] Sửa seed/repetition plan để không pseudo-replicate deterministic cells.
- [ ] Chốt và implement robustness model hoặc chính thức bỏ/hạ cấp nó.

### P0-C — Đồng bộ manuscript với implementation

- [ ] Ghi unit validation occupancy là quyết định cuối.
- [ ] Ghi đúng initialization semantics của PACT, Independent Choice và greedy methods.
- [ ] Ghi đúng runtime/data/analysis protocol version lineage.

### P1 — Citation và positioning

- [ ] Audit closest 2025–2026 coordination/admission systems.
- [ ] Audit marginal-contribution/welfare-game literature.
- [ ] Cập nhật `references.bib` và `reference-audit.md`.

### P2 — Submission packaging

- [ ] Thêm official CCS concepts.
- [ ] Đồng bộ official FSE metadata/template.
- [ ] Render và inspect anonymous PDF.
- [ ] Chạy submission-mode build và xác nhận mọi unresolved marker/artifact đều fail.

## 7. Definition of done

Bản draft chỉ được xem là đã xử lý xong marker khi:

1. Không còn `\submissiontodo{...}` trong submission source.
2. Mọi scientific statement khớp final frozen protocol và implementation.
3. Không còn figure/table minh họa mang hình dạng kết quả giả định.
4. Candidate/pilot/rehearsal artifact không xuất hiện như empirical result.
5. Final dataset, graph, parameters, protocol, method registry và cell plan có checksum
   lineage nhất quán.
6. Primary statistics được sinh từ eligible confirmatory traces qua common evaluator.
7. `\submissionbuild` fail nếu bất kỳ required confirmatory artifact nào còn thiếu.
8. Citation audit, anonymity audit, ACM metadata và rendered-PDF QA đều hoàn tất.

## 8. Quyết định khuyến nghị

Phương án ít rủi ro nhất là **thu hẹp `main_revised_1.tex` về đúng runtime-v5 static
allocation study**, thay vì triển khai mọi sensitivity/validation mà draft mới đề xuất.
Giữ đóng góp theory, shared-harness comparison, repository-level bootstrap và explicit
claim boundary. Chỉ mở lại footprint robustness, cross-workspace coupling hoặc external
validation trong một protocol version riêng nếu có đủ thời gian để freeze và rerun toàn
bộ experiment grid.
