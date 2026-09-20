# Kế hoạch runtime v5 và manuscript cho FSE 2027

> Bản tiếng Việt dễ đọc của `2026-09-19-runtime-v5-manuscript.md`.
> Khi triển khai, đánh dấu trực tiếp các ô `- [ ]`. Nếu hai bản diễn đạt khác nhau,
> ưu tiên các contract, checksum và điều kiện dừng được kiểm chứng trong repository.

## 1. Mục tiêu

Kế hoạch này có ba đầu ra chính:

1. Đưa `runtime-confirmatory-v5` thành runtime chính thức của repository.
2. Chạy pilot có làm mù, sau đó chỉ mở confirmatory khi toàn bộ gate đã đạt.
3. Tạo manuscript có thể biên dịch ngay cả khi chưa có kết quả, nhưng tuyệt đối
   không dùng số giả, số dự phóng hoặc kết quả pilot để thay cho confirmatory.

Luồng bằng chứng duy nhất được phép dùng cho paper là:

```text
manifest/parameters đã đóng băng
  -> runtime v5 + cell-plan lock
  -> JSONL chuẩn
  -> episode CSV
  -> statistics JSON
  -> bảng/hình sinh tự động
  -> manuscript
```

Manuscript không đọc trực tiếp trace và không chứa số kết quả nhập tay.

## 2. Phạm vi khoa học cần giữ nguyên

- Bài toán confirmatory là **static allocation**, không phải scheduling theo thời
  gian. Không báo cáo throughput, latency, makespan, CI minutes, patch correctness
  hoặc developer productivity.
- Sáu phương pháp chính:
  `independent_choice`, `fixed_order_greedy`, `conflict_aware_greedy`,
  `central_greedy`, `ilp`, `pact`.
- Bốn ablation:
  `pact_no_prices`, `pact_congestion_only`, `pact_conflict_only`,
  `pact_log_linear`.
- Mọi phương pháp dùng chung manifest, tham số, không gian placement, môi trường,
  budget và evaluator.
- Chỉ dữ liệu có `evidence_class=confirmatory` và `reportable=true` mới được đi
  vào bảng, hình và kết luận của paper.
- Builder smoke, candidate, pilot và audit-only chỉ là bằng chứng chuẩn bị.
- JSONL là raw artifact chuẩn; CSV, thống kê, bảng và hình đều phải tái tạo được.
- Không mang sang paper các phần cũ trong proposal về 14 baseline, real-agent,
  Merge-Bench replay, TravisTorrent calibration, `N=64` hay verified throughput.
- Proposal chỉ được dùng để viết motivation, framing, related work và theory đã
  đối chiếu với implementation/theorem ledger hiện tại. Không sao chép bảng kết
  quả dự phóng hoặc số sensitivity trong proposal.

## 3. Contract của runtime v5

- Gamma: `{0.25, 1.0, 4.0}`; gamma chính là `1.0`.
- 6 seed slot, 6 repetition.
- HiGHS: solver timeout 5 giây, process timeout 6 giây.
- ILP chỉ có một cell cho mỗi episode.
- ILP chỉ là exact reference khi `N <= 16`, nghiệm optimal đã được kiểm chứng,
  allocation reportable và child process đã thoát. `N=32` chỉ là diagnostic.

Số cell trên mỗi manifest:

| Giai đoạn              |                    Phương pháp |             Gamma |             Số cell |
| ------------------------ | --------------------------------: | ----------------: | -------------------: |
| Pilot                    |           6 phương pháp chính |           `1.0` | `5 x 36 + 1 = 181` |
| Confirmatory chính      |                 10 phương pháp |           `1.0` | `9 x 36 + 1 = 325` |
| Confirmatory sensitivity | 9 phương pháp không phải ILP | `0.25`, `4.0` | `9 x 2 x 36 = 648` |
| Tổng confirmatory       |                                — |                — |  `325 + 648 = 973` |

Giữ nguyên `runtime_protocol_v3.yaml`, `runtime_protocol_v4.yaml` và
`artifact/data/pilot_manifests_v9/` như các release lịch sử. Pilot gắn với v5
phải được phát hành thành v10, không sửa v9.

## 4. Điều kiện nộp FSE 2027 cần khóa vào quy trình

Các yêu cầu dưới đây đã được kiểm tra ngày 2026-09-19. Phải kiểm tra lại
[CFP Research Track](https://conf.researchr.org/track/fse-2027/fse-2027-papers)
và [các mốc chính thức](https://conf.researchr.org/dates/fse-2027) ngay trước khi
upload vì quy định có thể thay đổi.

### Format và thời hạn

- Deadline full paper: **Thứ Sáu, 2026-10-02, AoE (UTC-12)** qua HotCRP.
- Bản nộp đầu: tối đa **18 trang nội dung/hình + 4 trang tài liệu tham khảo**.
- Major revision: tối đa **20 + 4 trang**.
- Dùng đúng:
  `\documentclass[acmsmall,screen,review,anonymous]{acmart}`.
- Không chỉnh margin, font, line spacing hoặc float spacing để lách giới hạn.
- `Data Availability` phải nằm sau `Conclusion` và hiện không tính vào giới hạn
  trang theo CFP.

Ngân sách 18 trang đề xuất:

| Phần                       | Số trang mục tiêu |
| --------------------------- | -------------------: |
| Abstract                    |                 0.50 |
| Introduction                |                 1.50 |
| Background and Related Work |                 1.25 |
| Problem Formulation         |                 1.75 |
| PACT Mechanism              |                 2.00 |
| Analysis                    |                 2.75 |
| Experimental Methodology    |                 2.75 |
| Results                     |                 3.00 |
| Threats to Validity         |                 1.25 |
| Conclusion                  |                 0.50 |
| Buffer cho float/caption    |                 0.75 |

### Double-anonymous và liêm chính học thuật

FSE áp dụng cơ chế “heavy”: mọi thứ reviewer nhìn thấy phải ẩn danh từ lúc nộp
paper, qua author response và thảo luận của PC, cho tới major revision. Response
letter và experiment bổ sung trong major revision cũng phải ẩn danh. Chỉ đưa
danh tính trở lại khi venue yêu cầu camera-ready sau khi accept. Vi phạm có thể
dẫn tới desk reject.

**Trong paper:**

- Xóa tên, affiliation, email, ORCID, logo và footnote nhận diện tác giả khỏi PDF
  và source review. Để tùy chọn `anonymous` của `acmart` xử lý author block.
- Vẫn phải cite đầy đủ công trình trước của chính nhóm tác giả, nhưng viết ở ngôi
  thứ ba: “Nguyen et al. đề xuất ...” hoặc “Công trình trước đề xuất ...”. Không
  viết “công trình trước của chúng tôi”, “dataset của chúng tôi” hoặc câu xác nhận
  người được cite chính là tác giả đang nộp bài.
- Thay tên trường/công ty/lab bằng đặc điểm cần cho nghiên cứu, chẳng hạn cấu hình
  máy, số repository hoặc quy mô triển khai. Nếu không thể giấu danh tính mà vẫn
  bảo toàn ý nghĩa khoa học hoặc nghĩa vụ pháp lý, hỏi program chairs.
- Bỏ acknowledgement, mã funding, tên supervisor/lab và credit có thể nhận diện
  khỏi bản review; khôi phục phù hợp ở camera-ready sau khi accept.

**Trong link, source và replication package:**

- Không link tới tài khoản cá nhân, lab, trường, công ty hoặc repository owner.
  Dùng upload/repository ẩn danh trung lập, không redirect về owner thật.
- Tạo package cho reviewer dưới dạng anonymous export từ canonical evidence.
  Không sửa tại chỗ JSONL, CSV, manifest, checksum hoặc provenance chuẩn chỉ để
  giấu danh tính. Bản export có thể pseudonymize đường dẫn/machine label chỉ dùng
  cho trình bày, nhưng phải giữ nguyên nội dung khoa học và có mapping nội bộ.
- Xóa `.git/`, remote, commit author/email, repository owner, badge, username,
  home/absolute path, hostname, tên máy thật, Docker/image namespace, notebook
  prompt và author field trong figure. Kiểm tra cả metadata PDF, ZIP, ảnh/archive.
- Giữ attribution và license bắt buộc của bên thứ ba. Nếu attribution hợp pháp
  làm lộ nhóm tác giả, hỏi program chairs thay vì tự xóa.
- Mở link package bằng account sạch/đã đăng xuất và chạy đường reproduce từ đó.
  URL trông ẩn danh nhưng redirect sang owner thật vẫn fail gate.

**Preprint, citation và Data Availability:**

- Preprint công khai được phép nhưng không được ghi rằng bài đang nộp FSE 2027.
  Không đặt link reviewer-facing tới preprint/project page làm lộ tác giả. Việc
  FSE cho phép preprint không có nghĩa submission được phép chứa dấu hiệu trực
  tiếp, dù người tìm kiếm quyết tâm đôi khi vẫn có thể suy ra tác giả.
- Có thể giữ URL dataset/tool của bên thứ ba, bibliography đã kiểm chứng, DOI,
  benchmark name và SHA-256 nếu chúng không nhận diện nhóm nộp bài.
- `Data Availability` phải trung lập và đúng sự thật, ví dụ: “An anonymized
  replication package is available to reviewers through the submission
  supplementary materials. It contains the frozen runtime protocol, manifest
  checksums, analysis code, and table and figure renderers. The authors intend
  to release the package publicly upon acceptance.” Không nêu lab, trường, tài
  khoản cá nhân hoặc repository công khai thuộc tác giả.
- Áp dụng cùng quy tắc cho author response, rebuttal attachment, major-revision
  prose và experiment bổ sung; không thêm giải thích/link lộ danh tính khi rebuttal.

**Điều kiện chặn submission:** tìm trong PDF, LaTeX source, bảng/hình generated,
supplement và package mọi tên tác giả, email/domain, trường/lab, username,
repository namespace, home path, hostname và public project URL. Chuỗi nào có thể
copy sang công cụ tìm kiếm và dẫn thẳng tới tác giả đều phải được xem xét lại.

- Không nộp đồng thời ở venue phản biện khác. arXiv không phản biện vẫn được phép.
- AI không thể là tác giả. Mọi tác giả con người chịu trách nhiệm cho kết quả,
  citation, dataset, hình và claim.
- AI dùng trong hoạt động nghiên cứu ảnh hưởng tới kết luận phải được mô tả trong
  Methodology. Duy trì `manuscript/AI_USE_LOG.md` từ đầu.
- Kiểm chứng từng tài liệu tham khảo và ghi vào
  `manuscript/reference-audit.md`.
- Cấm reference bịa, kết quả/dataset bịa, hidden text và prompt injection nhằm
  tác động reviewer.

### Open science

- Khi nộp, cung cấp replication package ẩn danh hoặc giải thích rõ vì sao không
  thể cung cấp.
- Package cần có protocol v5, parameters, checksum của release/manifest,
  cell-plan lock, method registry, environment lock, lệnh reproduce, analysis,
  renderer và provenance từ JSONL tới bảng/hình.
- Input không được phép phân phối lại phải giữ dưới dạng dependency theo checksum,
  kèm hướng dẫn lấy dữ liệu và license. Không thay bằng file synthetic.
- Artifact Evaluation sau khi accept là quy trình riêng; không thay thế package
  tại thời điểm submission.

### Lịch nội bộ

| Ngày          | Đầu ra bắt buộc                                            | Dừng nếu                                                            |
| -------------- | -------------------------------------------------------------- | --------------------------------------------------------------------- |
| 2026-09-20     | Skeleton ACM, page budget, Data Availability, AI/reference log | source ẩn danh chưa biên dịch được                             |
| 2026-09-22     | Task 1-3 xanh                                                  | runtime hoặc test gate chưa xanh                                    |
| 2026-09-23     | Bundle v10 và máy chạy đã kiểm chứng                    | checksum, solver hoặc Docker còn chặn                              |
| 2026-09-25     | Pilot làm mù đã seal, gate decision đã ghi               | gate bị chặn hoặc chưa chốt sample size                          |
| 2026-09-28     | Confirmatory trace/CSV đã seal                               | thiếu cell, lệch identity hoặc sai evidence class                  |
| 2026-09-29     | Bảng/hình được tái tạo, viết Results                   | renderer từ chối hoặc provenance thiếu                            |
| 2026-09-30     | Paper 18+4 và package ẩn danh qua audit                      | lộ danh tính, citation chưa kiểm, thiếu package hoặc quá trang |
| 2026-10-01     | Freeze nội bộ và diễn tập upload                          | còn nguy cơ desk reject                                             |
| 2026-10-02 AoE | Nộp full paper                                                | không giả định có gia hạn                                       |

Nếu confirmatory chưa seal trước 2026-09-28, không được chèn kết quả pilot hoặc
số dự phóng. Nhóm tác giả phải chủ động chọn hoãn nộp hoặc chuyển thành paper
theory/conceptual với claim phù hợp bằng chứng thực tế.

---

## 5. Kế hoạch triển khai theo task

### Task 1 — Đưa runtime v5 thành runtime mặc định

**Chạm vào:**
`artifact/configs/runtime_protocol.yaml`, các checksum v5, README/HANDOFF và ba
test contract/runtime/ILP hiện có.

- [ ] Viết test trước: runtime mặc định phải là `runtime-confirmatory-v5`;
  canonical checksum phải trùng file v5; số method/gamma/cell là `6`, `4`, `973`.
- [ ] Chạy test và xác nhận assertion mặc định-v2 hiện tại thất bại.
- [ ] Thay `runtime_protocol.yaml` bằng đúng payload v5; không sửa bản
  `runtime_protocol_v5.yaml` khi copy.
- [ ] Tính lại file SHA-256 và protocol checksum; chỉ cập nhật hai file checksum
  nếu giá trị tracked chưa đúng.
- [ ] Đổi các lệnh đang dùng trong README/HANDOFF/confirmatory README sang đường
  dẫn canonical và ghi rõ đó là v5. Không sửa lịch sử v2-v4.
- [ ] Chạy lại test tập trung; mọi đường dẫn mặc định phải resolve về v5.

**Xong khi:** runtime canonical và runtime v5 có payload/checksum giống hệt nhau,
và drift sẽ làm test thất bại.

### Task 2 — Cho cell-plan lock biểu diễn đúng pilot và confirmatory

Vấn đề hiện tại: materializer luôn đưa ra đủ 10 method, trong khi pilot làm mù
chỉ cho phép 6 method chính. Sửa tại materializer, không nới lỏng runner hoặc
validation của pilot summary.

- [ ] Thêm CLI bắt buộc `--methods {primary,all}`.
- [ ] `primary` chọn 6 method chính; `all` chọn đủ 10 method.
- [ ] Áp dụng filter trước khi tạo checksum, `method_ids`, `cell_count`, `cell_keys`.
- [ ] Ghi `method_set: primary|all` vào plan lồng nhau và audit projection.
- [ ] Test `primary_gamma --methods primary` cho đúng 181 cell.
- [ ] Test `primary_gamma --methods all` cho đúng 325 cell.
- [ ] Test `preregistered_sensitivity --methods all` cho đúng 648 cell.
- [ ] Từ chối khi thiếu selector hoặc selector không hợp lệ; không nhận danh sách
  method tùy ý dạng comma-separated.
- [ ] Chạy test materializer và provenance/protocol của `run_slice`.

**Xong khi:** lock và runner vẫn yêu cầu tập method khớp tuyệt đối.

### Task 3 — Khóa môi trường tái lập và process supervision

- [ ] Thêm `duckdb==1.5.5` vào extra `data`; không tạo dependency group mới.
- [ ] Refresh `uv.lock`; xác nhận PuLP `3.2.1`, highspy `1.15.1`, DuckDB `1.5.5`.
- [ ] Chạy `uv sync --extra all --locked`.
- [ ] Chạy test process supervision trên Linux.
- [ ] Chỉ khi hai test deadline/missing-PGID thực sự fail, sửa đúng shared
  liveness decision trong `methods/ilp.py`: chỉ đặt `process_gone=true` sau khi
  child đã được reap hoặc đã xác minh chắc chắn không còn sống.
- [ ] Chạy test timeout và exact solve nhỏ, sau đó chạy toàn bộ `pytest -q`.
- [ ] Docker daemon không có phải được báo là external blocker/skip, không tính
  thành unit-test pass.

**Xong khi:** full test suite collect được trong môi trường locked, timeout không
để lại child process và solver identity đúng.

### Task 4 — Phát hành pilot v10 gắn với v5, không sửa v9

**Đầu ra:** `artifact/data/pilot_manifests_v10/`, bundle ZIP ignored, checksum
tracked và readiness JSON mới.

- [ ] Lấy đủ sáu source artifact và kiểm tra đúng checksum đã ghi trong bản plan
  tiếng Anh. Dừng ngay nếu lệch; không copy metadata v9 rồi đổi tên thành v10.
- [ ] Chạy compiler hiện có với 4 shard và execution revision 40-hex hiện tại.
- [ ] Xác nhận 1.080 manifest pilot, 5 repository, shard size
  `[269, 269, 271, 271]`, không trùng membership.
- [ ] Tạo bundle bằng `build_pilot_bundle.py`, kiểm tra bằng
  `verify_pilot_bundle.py`, ghi SHA-256 và kiểm tra lại bằng `--expected-sha256`.
- [ ] Trên mỗi máy, tạo lock `primary_gamma --methods primary` cho shard được giao;
  bind đủ archive, root giải nén, runtime v5, parameters, machine, image digest,
  revisions, output CSV và journal.
- [ ] Chạy `check_setup.py`; yêu cầu đúng v5, solver identity, bundle checksum,
  181 cell/manifest và không dùng run ID đã supersede.
- [ ] Readiness vẫn là `BLOCKED` cho tới khi bundle, cả bốn máy và resource smoke
  `N={4,8,16,32}` đều pass.
- [ ] Chỉ commit metadata/checksum/readiness nhỏ; không commit ZIP hoặc manifest
  được sinh ra nếu policy hiện tại giữ chúng ngoài Git.

### Task 5 — Chạy pilot v5 có làm mù và quyết định gate

- [ ] Tạo provenance ledger append-only riêng cho mỗi môi trường chạy.
- [ ] Tạo bốn primary lock; run ID có token máy và shard.
- [ ] Mỗi worker chạy một shard với v5, `--methods primary`, `--pilot-blinded`,
  `--resume` và đúng lock/ledger. Tổng dự kiến: `1.080 x 181 = 195.480` cell.
- [ ] Khi resume, chỉ tái dùng trace hoàn chỉnh và khớp identity. Run không hợp lệ
  phải được append supersession record và cấp run ID mới; không ghi đè trace cũ.
- [ ] Seal bốn CSV và hash trước khi sinh summary. Người quyết định sample size
  không được mở nội dung có nhãn method.
- [ ] Summary phải có `method_blinded=true`, đủ cặp của 6 method, không có
  winner/ranking/observed effect; chỉ chứa variance/power đúng schema.
- [ ] Chạy `run_pilot_gate.py` đúng một lần. Chỉ được `keep` hoặc `increase` theo
  block 4 repository trong khoảng `[20,80]`; performance không được ảnh hưởng.
- [ ] Hash và freeze gate decision. Nếu blocked hoặc cần tăng repository, không
  compile/chạy confirmatory.
- [ ] Chỉ ghi trạng thái pilot vào data-flow docs; không đưa số pilot vào paper.

### Task 6 — Biên dịch và chạy confirmatory v5

- [ ] Yêu cầu đủ Gate B: pilot decision đã seal, membership và số repository đã
  khóa, source artifact đã kiểm, D1/H/G/parameters và revisions v5 đã freeze.
- [ ] Dùng compiler hiện có để tạo release mới với
  `evidence_class=confirmatory`; cần manifest index content-addressed, freeze lock,
  freeze report và shard rời nhau.
- [ ] Không đổi nhãn 9.261 candidate manifest thành confirmatory.
- [ ] Mỗi shard có hai lock: 325 cell primary và 648 cell sensitivity.
- [ ] Chạy `check_setup.py` cho từng lock và bắt buộc có pilot-gate decision đã freeze.
- [ ] Primary và sensitivity dùng output/journal riêng nhưng cùng code revision,
  analysis revision, image, package lock, solver, parameters và manifest release.
- [ ] Chỉ seal khi đủ cặp, không trùng cell key, identity khớp lock và cell count đúng.
- [ ] Giữ `N=32` ILP trong diagnostic nhưng loại khỏi exact-reference claim.
- [ ] Chưa được unblind/render trước khi mọi shard đã seal hoặc missing-data rule
  đăng ký trước đã tạo quyết định non-reportable rõ ràng.

### Task 7 — Tạo sườn manuscript an toàn khi chưa có kết quả

**Tạo:** `main.tex`, `references.bib`, `AI_USE_LOG.md`, `reference-audit.md` và
`artifact/tests/test_manuscript_contract.py`.

- [ ] Dùng một `main.tex`; chỉ tách section khi thật sự cần làm song song.
- [ ] Test bắt buộc đúng class `acmsmall`, đủ 9 section khoa học,
  `Data Availability` sau `Conclusion`, và có đường dẫn đọc generated artifacts.
- [ ] Dùng đúng wording trung lập của phần heavy-anonymity cho `Data Availability`;
  chỉ link supplemental material hoặc anonymous review URL, không nêu lab, trường,
  tài khoản cá nhân hay repository công khai thuộc tác giả.
- [ ] Draft mode hiển thị thông báo chữ “confirmatory artifact chưa được tạo”.
  Không có số, chart mẫu hoặc artwork synthetic.
- [ ] Submission mode phải fail nếu thiếu bất kỳ bảng/hình bắt buộc nào.
- [ ] Viết trước phần Problem/Model/Theory từ scope hiện tại: D1 placement,
  social cost, congestion/conflict prices, tie breaking, serial activation,
  convergence scope và việc không có time axis.
- [ ] Theory từ proposal chỉ được dùng sau khi đối chiếu theorem ledger; không giữ
  nguyên theorem number cũ.
- [ ] Related Work dùng các nguồn đã kiểm chứng về conflict detection,
  concurrent-agent control, congestion/potential games, pricing, log-linear
  learning và SE interaction data. CoAgent/HiveMind/CONCUR là related systems,
  không phải baseline đã chạy.
- [ ] Chỉ thêm BibTeX sau khi kiểm tác giả, tiêu đề, venue/năm, DOI/URL và ghi log.
- [ ] Ghi các hoạt động AI đã dùng trên nhánh vào `AI_USE_LOG.md`, phân biệt hỗ trợ
  viết với hoạt động nghiên cứu có thể ảnh hưởng kết luận.
- [ ] Thêm kiểm tra giới hạn 18 trang nội dung và 4 trang references.
- [ ] Build draft thành công; build submission khi chưa có artifact phải fail.
- [ ] Kiểm tra metadata và text trích xuất để tìm thông tin lộ danh tính.
- [ ] Audit thủ công mọi self-citation và mô tả tổ chức: self-citation ở ngôi thứ
  ba, prior work cần thiết vẫn được cite, tổ chức chỉ còn đặc điểm liên quan study.

### Task 8 — Hoàn thiện contract cho bảng và hình

Mở rộng analysis/renderer hiện có, không tạo định dạng thống kê thứ hai.

- [ ] `workload_summary`: số repository/episode, phân phối N, density liên tục,
  candidate-set size và routable-conflict share.
- [ ] `absolute_outcomes`: mean theo trọng số repository và bootstrap CI 95% cho
  modeled social cost và normalized pair exposure của 6 method chính.
- [ ] Giữ `primary`, `secondary`, `optimality_gaps`, `ablations` làm nguồn inference.
- [ ] `ilp_coverage`: N, registered/solved/verified/budgeted/timeout và eligibility.
- [ ] `figure_series`: điểm và CI theo trọng số repository; raw episode mean không
  được report.
- [ ] Test phải từ chối evidence không-confirmatory, checksum lệch, group thiếu,
  `reportable=false` và incomplete pairs.
- [ ] `primary_results.tex` sinh bốn bảng: workload; outcomes 6 method; paired
  relative/optimality + ablations; ILP coverage/status.
- [ ] Density/scaling đọc `figure_series`; CSV chỉ dùng để xác minh hash/evidence.
- [ ] Chỉ tạo `optimality_gap.pdf` khi có exact reference hợp lệ.
- [ ] Sửa `reproduce_results.py` để truyền `--summary`, protocol v5 canonical và
  cùng input list cho renderer; thêm end-to-end test.
- [ ] `figure_manifest.json` phải ghi input hashes, mọi checksum, exclusions,
  reportability và tên file đã tạo.
- [ ] Builder smoke chỉ chạy vào thư mục tạm với `--allow-nonconfirmatory`, phải
  hiện rõ non-reportable và không thể thay artifact submission.

### Task 9 — Tái tạo artifact confirmatory và viết phần phụ thuộc kết quả

- [ ] Chạy đúng một lệnh `reproduce_results.py` trên toàn bộ sealed confirmatory
  CSV, không dùng `--allow-nonconfirmatory`.
- [ ] Truy được mọi giá trị về summary hash -> episode CSV -> canonical JSONL.
- [ ] RQ1: paired effect theo trọng số repository và CI so với IndependentChoice;
  baseline phụ dùng Holm-adjusted inference, không dùng causal language quá mức.
- [ ] RQ2: chỉ dùng exact reference `N<=16`; `N=32` báo riêng là diagnostic.
- [ ] RQ3: bốn ablation đã đăng ký và bằng chứng primary gamma; gamma `0.25/4.0`
  là sensitivity, không phải tìm winner lần hai.
- [ ] Báo cả kết quả âm, null và boundary condition. Không tune method, exclusion
  hoặc hypothesis sau khi unblind.
- [ ] Threats phải bao phủ construct validity, external validity của static
  trace-driven allocation, provenance G/H/data, solver coverage, sampling theo
  repository và việc không đo real-agent/task correctness.
- [ ] Build submission thành công, không còn fallback; mọi reference/caption và
  nhắc tới bảng/hình phải resolve.

### Task 10 — Kiểm chứng clean-room và bàn giao nhánh

- [ ] Từ môi trường sạch, chạy `rtk uv sync --extra all --locked` và
  `rtk uv run pytest -q`.
- [ ] Chạy `rtk git diff --check` và `rtk git status --short`; không stage
  `.worktrees/`, bundle ngoài, raw run hoặc cache cục bộ.
- [ ] Chạy lại toàn bộ checksum, bundle verification, lock validation, analysis,
  renderer và LaTeX submission build từ lệnh đã ghi trong docs.
- [ ] Tìm runtime v2-v4, số dự phóng, throughput/latency/makespan và số result nhập
  tay trong manuscript/live docs. Chỉ lịch sử được giữ version cũ.
- [ ] Audit PDF: single-column, ẩn danh, đúng 18+4 trang, Data Availability đúng chỗ.
- [ ] Audit toàn bộ citation và replication package bằng account sạch.
- [ ] Export package ẩn danh từ sealed canonical evidence; không sửa tại chỗ JSONL,
  CSV, manifest, checksum hoặc provenance. Pseudonym chỉ áp dụng cho thông tin
  trình bày, giữ nguyên scientific payload và có mapping nội bộ.
- [ ] Mở package bằng account sạch/đã đăng xuất; URL không được redirect về owner
  thật và lệnh reproduce phải tạo lại đúng bảng/hình đã claim.
- [ ] Kiểm tra source/archive metadata và tìm `.git/`, remote, commit author/email,
  repository owner, badge, tên/email/domain tác giả, username, home/absolute path,
  hostname, tên máy thật, Docker/image namespace, notebook prompt, public project
  URL và author field trong figure.
- [ ] Giữ attribution/license bắt buộc của bên thứ ba. Nếu disclosure khoa học hoặc
  pháp lý bắt buộc làm lộ danh tính, hỏi program chairs thay vì tự xóa hoặc bỏ qua.
- [ ] Đưa các AI use ảnh hưởng kết luận từ log vào Methodology.
- [ ] Quét paper/package, author response và major-revision attachment để tìm hidden
  text, prompt injection, acknowledgement/funding ID, organization name làm lộ
  tác giả và self-citation ngôi thứ nhất.
- [ ] Chốt title/author list, no-simultaneous-submission, ORCID và ACM Open/APC.
- [ ] Báo readiness theo từng mức riêng: code-ready, pilot-ready, pilot-gate
  passed, confirmatory-ready, confirmatory complete, manuscript-ready.
- [ ] Handoff phải có commit, mọi checksum, manifest release, cell count, test,
  Docker/solver evidence, blocker còn lại và đúng một lệnh reproduce.

## 6. Bản đồ nội dung paper và artifact

| Phần               | Có thể viết trước experiment                  | Chỉ viết sau confirmatory                       | Artifact                      |
| ------------------- | -------------------------------------------------- | ------------------------------------------------- | ----------------------------- |
| Abstract            | vấn đề, scope, cơ chế, thiết kế đánh giá | kết quả chính và giới hạn                   | macro/bảng generated         |
| Introduction        | motivation, contribution, non-goals                | một headline finding thận trọng                | overview figure               |
| Related Work        | coordination, allocation, games, SE agents         | không có                                        | bibliography đã kiểm       |
| Problem Formulation | D1, demand/capacity, H/G, cost                     | không có                                        | notation/assumption table     |
| PACT Mechanism      | price, best response, activation, convergence      | không có                                        | overview figure               |
| Analysis            | theorem/proposition và phạm vi guarantee         | không có                                        | assumption/guarantee table    |
| Methodology         | dataset, method, ablation, v5, estimand, gate      | cohort/cell count cuối                           | workload + ILP coverage       |
| Results RQ1         | câu hỏi và decision rule                        | outcomes/effects/density                          | method table + density plot   |
| Results RQ2         | rule cho exact reference                           | optimality gap và solver coverage                | gap plot + ILP table          |
| Results RQ3         | thiết kế ablation/sensitivity                    | ablation và scaling                              | ablation table + scaling plot |
| Threats             | khung validity                                     | exclusion, missingness, timeout quan sát được | facts từ renderer            |
| Conclusion          | nhắc contribution/non-goals                       | tóm tắt finding không ngoại suy               | không tạo artifact mới     |

## 7. Tiêu chí hoàn tất toàn bộ kế hoạch

- Runtime canonical là v5 và test phát hiện được mọi drift.
- Lock pilot/confirmatory có đúng 181/325/648 cell trên mỗi manifest.
- Full test suite pass trong môi trường locked; process và solver đã kiểm chứng.
- Pilot v10 được version/checksum riêng, giữ làm mù và không bị dùng làm paper evidence.
- Không thể chạy confirmatory khi chưa có gate decision hoặc lock bị lệch/supersede.
- Draft manuscript biên dịch được khi chưa có kết quả; submission build phải fail
  nếu thiếu artifact bắt buộc.
- Mọi bảng/hình là sản phẩm deterministic của confirmatory statistics reportable.
- Prose chỉ claim static allocation, báo đủ exclusion, solver coverage và kết quả
  âm/null.
- PDF và replication package qua đủ gate về format, giới hạn trang, ẩn danh, open
  science, AI use, citation integrity và submission policy của FSE 2027.

## 8. Tài liệu nguồn

- Scope hiện hành: `docs/PLAN.md`.
- Data flow: `docs/DATA_FLOW_FINAL.md` và
  `docs/DATA_FLOW_FINAL_CONFIRMATORY_V2.md`.
- Runtime: `artifact/configs/runtime_protocol_v5.yaml`.
- Proposal: `docs/proposal/`.
- Bản kế hoạch chi tiết tiếng Anh:
  `manuscript/plans/2026-09-19-runtime-v5-manuscript.md`.
- FSE 2027 Research Track CFP:
  [https://conf.researchr.org/track/fse-2027/fse-2027-papers](https://conf.researchr.org/track/fse-2027/fse-2027-papers).
- FSE 2027 dates: [https://conf.researchr.org/dates/fse-2027](https://conf.researchr.org/dates/fse-2027).
- ACM proceedings template:
  [https://www.acm.org/publications/proceedings-template](https://www.acm.org/publications/proceedings-template).
