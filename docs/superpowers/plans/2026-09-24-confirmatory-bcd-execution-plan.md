# Confirmatory tasks B–D: dispatch, freeze, audit, analysis

**Trạng thái ban đầu:** Task A hoàn tất; runtime release ở
`artifact/data/confirmatory_v6_active_v5_runtime`, commit
`0a8761a070c39f3c3618fe5f943e950615739878`. Chưa dispatch confirmatory run.

**Mục tiêu:** chạy đúng release đã khóa, đóng completeness, tạo package kết quả
bất biến có audit độc lập, rồi chạy analysis đã đăng ký và đóng gói evidence.
Thứ tự bắt buộc là B → C → D. Không xem pilot, smoke, candidate, retry hoặc
projected data là confirmatory result.

**Nguồn ràng buộc:** `AGENTS.md`, §26 trong
`docs/03_IMPLEMENTATION_BLUEPRINT.md`, các release descriptors và cell-plan
locks của Task A, `docs/PLAN.md`, `docs/DATA_FLOW_FINAL_CONFIRMATORY_V2.md`,
và các giao diện hiện có trong `artifact/scripts/run_slice.py` /
`artifact/scripts/analyze.py`.

## Snapshot đã khóa từ Task A

- Dataset nguồn: `artifact/data/confirmatory_v6_frozen` (read-only).
- Runtime release: `artifact/data/confirmatory_v6_active_v5_runtime`.
- 3,888 manifests, 4 disjoint shard archives/runlists, 4 release descriptors,
  4 cell-plan locks; evidence class `confirmatory`.
- Mỗi shard có 175,932 cell; tổng registered plan là 703,728 cell.
- Protocol: `runtime-confirmatory-v5`; image identity trong release:
  `sha256:f37aa8edab4925aed771264713b26a7f49bb35aeca19b907837c83ac7b55395e`.
- Khi kiểm tra image archive, so sánh identity này với OCI image-manifest digest
  trong `index.json` và xác minh bytes của manifest blob. `manifest.json.Config`
  là config digest của image; nó có thể khác manifest digest và không được dùng
  riêng để kết luận archive sai. Ghi nhận cả hai digest cùng TAR SHA-256 trong
  dispatch evidence.
- Cell family: `primary_gamma`; method set và cell identity lấy từ lock, không
  tự dựng lại từ CSV hoặc thay bằng toàn bộ gamma sweep.
- Preflight, release/lock validation, enumeration và focused tests đã PASS theo
  handoff Task A. `make test` chưa chạy được vì thiếu `make`; full pytest chưa
  hoàn tất. Đây là giới hạn verification đã biết, không được báo thành PASS.

## Vai trò và cách phối hợp

| Vai trò | Trách nhiệm | Không làm |
|---|---|---|
| Run lead / release custodian | Xác nhận dispatch gate, quản lý identity/checksum, run ledger và completeness roll-up | Không sửa release, manifests, locks hoặc protocol |
| Shard operators 01–04 | Mỗi người sở hữu một shard, chạy/resume đúng lệnh đã ghi, trả journal/CSV/log và checksum | Không đọc/tổng hợp treatment effects giữa lúc chạy; không đổi run ID/output |
| Result freezer | Sau khi B đóng, đóng băng raw traces, journals, CSV và provenance thành package mới | Không sửa hay bỏ cell để làm package “đủ” |
| Independent auditor | Đọc package frozen, tái kiểm tra input identity, toàn bộ cell/traces/CSV, checksums và completeness; ghi PASS/FAIL riêng | Không là operator duy nhất của shard được audit; không sửa package |
| Analysis lead | Sau audit PASS, chạy analysis pipeline đã đăng ký trên package; lưu code/protocol/input identity và outputs | Không thay estimand, exclusions, bootstrap hoặc analysis code sau khi xem kết quả |
| Evidence reviewer | Đọc lại audit, analysis provenance, figures/tables và replication package | Không thay đổi raw evidence |

Nếu ít người hơn vai trò, có thể gộp run lead với result freezer hoặc analysis
lead với evidence reviewer. Auditor phải độc lập với thao tác tạo package; tối
thiểu một teammate không vận hành shard/package cần review audit evidence.

Mỗi artifact bàn giao qua shared workspace hoặc manifest bàn giao có SHA-256.
Không copy một file đang được ghi. Mọi operator ghi nhận giờ bắt đầu/kết thúc,
hostname, OS, runtime/image identity, command nguyên văn, exit code và mọi lần
resume. Chỉ run lead cập nhật trạng thái tổng hợp; các operator không sửa ledger
của nhau.

## Task B — Dispatch, execute/resume, completeness closure

### B0. Dispatch gate (run lead, trước khi khởi chạy bất kỳ shard nào)

1. Xác nhận HEAD/checkout chứa đúng release Task A và bốn descriptors/locks vẫn
   khớp checksum; ghi full commit SHA, tracked-tree SHA (nếu có trong metadata),
   protocol SHA, parameters SHA, image digest, manifest-index SHA, lock SHA và
   archive SHA vào `dispatch_record.json`.
2. Chạy lại read-only validation/preflight trên cả bốn shard trong đúng runtime
   image. Yêu cầu zero error, solver identity đúng descriptor, shard membership
   rời nhau và union bằng đúng 3,888 manifest.
   Với TAR runtime image, chạy
   `artifact/scripts/verify_runtime_image_archive.py` với
   `--expected-manifest-digest` lấy từ release descriptor; yêu cầu validator
   khớp OCI manifest digest, config blob, toàn bộ layer và entry tương ứng trong
   `manifest.json`. Lưu TAR SHA-256, image-manifest digest và image-config
   digest. Không đối chiếu `manifest.json.Config` trực tiếp với release image
   identity.
3. Kiểm tra `--pilot-gate-report` mà `run_slice.py` đòi hỏi cho manifest
   confirmatory: schema/status đúng; đọc quyết định theo đúng schema thực tế để
   xác nhận cohort/cell plan này được phép chạy; xác minh checksum của decision
   record, method-blinded summary và source report với đúng input files; lưu các
   binding vào dispatch record. Không đòi một chuỗi literal `PASS` nếu schema
   không dùng giá trị đó, và không suy ra authorization chỉ từ việc file tồn tại.
   Lưu ý: runner hiện xác nhận schema/status và hình dạng 64-hex của bindings;
   nó không tự đối chiếu ba binding với input file. Vì vậy bước đối chiếu hash
   độc lập ở đây là gate bắt buộc. Tại thời điểm viết plan, file
   `artifact/results/active_v5_pilot_3ca0b08/custodian/pilot-v9-gate-decision.json`
   có mặt với schema `pact.confirmatory-expansion-decision/v1`, status
   `PILOT_GATE_DECISION`, bindings và cohort 20; schema không có field `PASS`
   riêng, nên run lead phải xác nhận ý nghĩa quyết định bằng decision record và
   policy đã khóa trước khi dùng file này.
   **Kết quả đối chiếu ngày 2026-09-24:** gate report có SHA-256
   `837f8f23a0d7294a71733dd0a572d738a8bf7dde99eb265d01244459737f733b`;
   decision-record byte hash (`ebe6d84e…f970bb`), blinded-summary byte hash
   (`5d604cc…b8de1`) và semantic decision hash (`f42cc535…4a1e0`) đều khớp
   binding. `source_report_sha256=d270dab9…f4798` chưa xác minh được: đây là
   hash canonical của toàn bộ input rows theo `_canonical_source_checksum`,
   không phải file SHA. Bộ pilot-v7 chunked hiện có tính ra
   `397b17b5…1b609`; CSV active-v5 duy nhất trong workspace là shard 02, 48,689
   rows, và tính ra `c6594c47…f4ba01`. Không có đủ bộ source rows pilot-v9 ở
   checkout để khớp `d270…`. Cần lấy đúng input CSV set đã dùng khi tạo summary
   hoặc tái dựng chính xác các rows từ pilot raw evidence rồi đối chiếu lại.
   Cho đến khi việc đó hoàn tất, ba input bindings chưa được xác minh đầy đủ và
   B0 dispatch gate chưa PASS.
4. Dùng namespace output mới dành riêng cho Task B. Kiểm tra run IDs, journal,
   CSV và raw trace roots chưa có dữ liệu khác. Không trỏ vào pilot-v7, pilot-v9,
   smoke/golden, candidate hoặc các run cũ.
5. Phát hành một run card chung bốn shard: cùng commit, image, protocol,
   parameters, release, primary cell plan, method set, flags, software/solver
   identity và chính sách retry. Không thay đổi bất kỳ lựa chọn nào sau khi shard
   đầu tiên bắt đầu.

**Stop condition:** nếu gate report không chứng minh PASS, checksum không khớp,
solver/image khác lock, hoặc một preflight fail, không dispatch shard nào. Ghi
`BLOCKED` cùng bằng chứng; chỉ tiếp tục sau khi xử lý bằng release/protocol
revision phù hợp và review lại toàn bộ gate. Không “sửa nhanh” release hiện tại.

### B1. Chạy bốn shard

Mỗi shard có operator riêng. Dùng release descriptor và runlist tương ứng dưới
`artifact/data/confirmatory_v6_active_v5_runtime`, methods `primary`, parameters
đã khóa, pilot gate report đã kiểm tra, và `--resume`. Giữ một run ID cố định
cho mỗi shard; ví dụ `confirmatory-v6-active-v5-shard-01` tới `...-shard-04`.
Đường dẫn runs-root, CSV và journal phải tách theo shard trong một output root
mới; lưu raw JSONL như canonical evidence.

Command shape (chạy trong checkout/runtime image được release chỉ định; thay
`NN` và run ID đúng shard; không thêm override):

```bash
python artifact/scripts/run_slice.py \
  --release artifact/data/confirmatory_v6_active_v5_runtime/releases/shard-NN/release.json \
  --manifest-list artifact/data/confirmatory_v6_active_v5_runtime/runlists/shard-NN.txt \
  --methods primary \
  --parameters artifact/configs/parameters.yaml \
  --pilot-gate-report <verified-frozen-pilot-gate-report.json> \
  --resume \
  --run-id confirmatory-v6-active-v5-shard-NN \
  --runs-root <new-output-root>/raw \
  --output <new-output-root>/results/shard-NN.csv
```

Trước execution, operator xác nhận lại full command, shard number, output path,
và không có journal/raw collision. `--resume` chỉ được dùng để tiếp tục đúng
run ID/binding. Runner phải fail closed nếu journal, trace, manifest, cell,
protocol, parameter hoặc runtime identity mismatch; không xóa trace lỗi, không
đổi run ID để né mismatch, không tự nhận trace dở là hoàn tất. Dừng shard và
báo run lead để phân loại lỗi; nếu cần một attempt mới, phải có decision record
và namespace mới, giữ nguyên attempt cũ làm evidence.

Không dispatch methods theo từng người, không đổi budgets, solver controls,
cell family, gamma, seed/repetition, resource limits hay task manifests. Tiến
độ chia sẻ chỉ gồm số cell hoàn tất/lỗi theo shard, không công bố metric/treatment
ranking trước khi result freeze và analysis provenance được xác nhận.

### B2. Shard closeout và completeness

Mỗi operator bàn giao: release/lock identity, command/run ID, JSONL journal,
episode CSV dẫn xuất, raw `events.jsonl`, stdout/stderr, exit code, timestamps,
runtime identity, SHA-256 inventory, resume history và danh sách lỗi/timeout.
Run lead kiểm tra:

- đúng 4/4 shard và đúng manifest membership; shard disjoint, union khớp release
  index (3,888/3,888), không có manifest ngoài release;
- đúng 175,932 registered cell mỗi shard và 703,728 tổng; đối chiếu theo khóa
  đầy đủ `(manifest_id, method_id, gamma, seed_slot, repetition_index)` từ lock;
- không thiếu/trùng/sai cell; mọi row/trace có `evidence_class=confirmatory`,
  run ID và toàn bộ provenance/runtime identity khớp release, lock, gate;
- mọi trace canonical parse được, có terminal structure hợp lệ, evaluator đọc
  lại thành công và khớp episode/method/cell. Resume journal khớp các trace đã
  xác minh; CSV dựng lại từ canonical raw evidence cho cùng nội dung logic;
- thống kê solver/ILP status riêng: timeout/feasible/infeasible/error giữ nhãn
  thực tế; chỉ ILP `OPTIMAL` có proof verification hợp lệ đi vào exact-reference
  comparisons. Không loại failures khỏi denominator mà không theo missing-data
  rule đã khóa.

Chỉ khi tất cả điều kiện pass, ghi `execution_closure.json` với từng shard,
expected/observed/missing/duplicate/invalid counts, outcome-status counts,
input/output hashes, reviewer và timestamp; status `COMPLETE`. Nếu thiếu cell,
được phép resume đúng command/run ID sau khi xác thực trace/journal. Sau lần
resume cuối, chạy lại toàn bộ closure từ đầu. Không tự điền, regenerate bằng
method execution ngoài runner, hoặc thay cell thất bại bằng cell khác.

**DoD B:** bốn shard hoàn tất; completeness closure PASS; mọi raw evidence và
derived rows có inventory/checksum; lỗi/timeout được giữ nguyên nhãn; execution
output namespace được seal để đóng băng.

## Task C — Result freeze và independent execution audit

### C1. Freeze (result freezer; sau DoD B)

Tạo package mới, bất biến, ví dụ
`artifact/results/confirmatory_v6_active_v5_frozen/`; không đưa package vào
source tree trước khi nội dung được chốt. Bao gồm tối thiểu:

- bốn release descriptors, locks, runlists/index references và các SHA cần tái
  dựng; scientific dataset lock reference, protocol/parameters/runtime image
  identities, full execution commit và gate report/input-binding hashes;
- raw JSONL traces, journals/checkpoints, per-shard episode CSV, execution logs,
  resource/runtime metadata, resume/incident records;
- `dispatch_record.json`, `execution_closure.json`, file inventory với SHA-256,
  package manifest và README có lệnh tái kiểm tra;
- mapping rõ file nào canonical (JSONL + locked manifests/indices) và file nào
  derived (episode CSV, closure summary). Không biến CSV thành raw source of truth.

Freeze procedure: copy/assemble vào staging mới; kiểm tra inventory/completeness
trên staging; tạo package root checksum/manifest; đổi sang tên final một lần theo
quy trình atomic/no-overwrite; xác minh lại từ final path; chuyển quyền đọc cho
auditor. Nếu checksum sai hoặc publication dở dang, giữ staging/partial package
để điều tra và mở package version mới; không overwrite/repair-in-place.

### C2. Audit độc lập

Auditor lấy package final read-only và tái thực hiện độc lập, không tin
`execution_closure.json` như bằng chứng duy nhất:

1. Kiểm tra package inventory/checksum, release descriptors, lock checksums,
   index/shard binding, protocol/parameters/source metadata và image/
   code identity; xác minh scientific frozen dataset không đổi.
2. Đọc locks/index, tái liệt kê toàn bộ registered cells, join từng manifest ×
   method × gamma × slot × repetition với journal, CSV và raw trace; tính lại
   missing/duplicate/extra/malformed/mismatched totals.
3. Mẫu không thay cho completeness: audit toàn bộ identities/terminal/schema
   trên 703,728 cell. Chọn một tập trace phân tầng để tái chạy evaluator độc lập
   và so sánh metric rows; kiểm tra toàn bộ ILP statuses/proof flags và resume
   adoption records. Ghi rõ sampling seed/rule cho trace replay.
4. Xác minh không có pilot, smoke, candidate, exploratory hay attempt superseded
   trộn vào primary; đối chiếu run IDs/output roots; xác minh mọi failure/timeout
   còn được báo cáo và có incident record.
5. Xuất audit decision riêng với PASS/FAIL, scope, commands/tool versions,
   package-root SHA, exceptions, discrepancies, auditor và timestamp. Auditor
   không sửa package. Bất kỳ discrepancy nào cũng chặn Task D; sửa bằng package
   version mới rồi audit lại.

**DoD C:** package immutable checksum-verified; independent audit `PASS`; clean
replay/validator evidence, zero unexplained mismatch; audit decision được bind
vào package root SHA.

## Task D — Confirmatory analysis, replication evidence/package

### D1. Analysis gate và frozen inputs

Chỉ analysis lead bắt đầu sau audit PASS. Trước khi mở kết quả, commit/identify
đúng analysis code revision và lưu checksum của package root, audit decision,
protocol, parameters, analysis plan/estimand lock, cell-plan family và
registered method registry. Validate package bằng independent audit result;
analysis chỉ đọc package, ghi outputs sang output root mới.

### D2. Chạy analysis đã đăng ký

- Dùng common evaluator/analysis đã được khóa, inputs là episode rows đã tái
  dựng từ audited JSONL. Chạy primary analysis theo estimand, unit-of-inference,
  pairing, repository aggregation, missing-data policy, confidence/bootstrap
  settings và seed đã bind trong protocol/`docs/PLAN.md`.
- Primary inference chỉ dùng primary cell family và primary gamma quy định;
  sensitivity gamma/ablations chạy và báo ở phần riêng theo preregistration,
  không nhập chung vào primary result.
- Xuất tất cả registered comparisons, denominator/coverage, exclusions theo
  rule, uncertainty intervals, diagnostics và solver-status breakdown. Exact
  ILP-reference claims dùng chỉ rows có `OPTIMAL` + verified proof trong phạm vi
  size lock; các row khác vẫn hiện trong operational outcome tables.
- Ghi input hashes, code revision, exact commands, package/audit root, output
  hashes và analysis metadata cạnh từng JSON/table/figure. Không nhập tay số,
  làm tròn trong nguồn, hoặc dùng projected/placeholder values.
- Chạy reproduction từ clean checkout/package theo `artifact/scripts/analyze.py`
  hoặc canonical `reproduce_results.py`/render pipeline nếu pipeline đó là
  registered entry point; truyền rõ protocol v5 thay vì dựa vào default CLI.
  Không sửa analysis code sau khi xem kết quả; nếu có bug, tạo revision mới,
  ghi deviation, chạy lại toàn bộ analysis và giữ outputs cũ để audit.

### D3. Replication evidence và bàn giao

Evidence package cuối liên kết bằng hash tới frozen result package và audit:

- frozen inputs/package manifest + independent audit decision;
- analysis source revision, environment/software/solver versions và exact
  commands;
- machine-readable analysis summary/tables, figures được tạo tự động, logs,
  input/output SHA inventory, denominator/coverage và registered deviations;
- reproduction instructions từ clean checkout, một manifest tổng chỉ tới file
  cần public/archive, README Data Availability và claim boundary.

Người evidence reviewer tái chạy analysis hoặc kiểm tra deterministic outputs
trong môi trường đã bind, xác minh bảng/figure dẫn xuất từ machine-readable
outputs và báo cáo mismatch. Chỉ sau review PASS mới đánh dấu Task D `COMPLETE`
và dùng số liệu làm confirmatory results trong manuscript. Kết quả phải nêu
giới hạn coverage/ILP proof/timeout theo evidence; không diễn đạt task plan hoặc
execution readiness như thành quả thực nghiệm.

**DoD D:** registered analysis hoàn tất; evidence provenance và replication
package độc lập kiểm tra được; reviewer PASS; mọi bảng/figure tái sinh từ frozen
data; không có số liệu ngoài pipeline.

## Gates tổng thể và handoff

| Gate | Điều kiện để mở bước kế | Bằng chứng bắt buộc |
|---|---|---|
| B dispatch | pilot decision authorizes this cohort and its bindings verify; bốn runtime preflight PASS; identities khớp | `dispatch_record.json`, gate-input checksums, preflight logs |
| B complete | đủ 703,728 cells, 3,888 manifests; identities/traces/journals đóng | `execution_closure.json`, inventory |
| C freeze | staging verified, no overwrite, package-root SHA ổn định | package manifest, README |
| C audit | auditor độc lập xác minh package/closure | audit decision PASS gắn root SHA |
| D analysis | frozen code/plan + audit PASS; input package chỉ đọc | analysis provenance + outputs |
| D release | replication check PASS; claims đúng scope | replication report, final evidence index |

Tại mỗi gate, trạng thái chỉ là `PASS`, `FAIL` hoặc `BLOCKED`; không dùng
`READY` thay cho execution result. Mọi thay đổi protocol/data/code/runtime sau
dispatch cần ghi deviation và đánh giá liệu phải phát hành revision mới hay
không. Raw JSONL events là canonical; evaluator/analysis tạo metrics chung;
Agent, Coordinator, Environment và Evaluator giữ đúng trách nhiệm trong
`AGENTS.md`. Thứ tự M0–M11 trong blueprint vẫn có hiệu lực; Task B–D là công
việc confirmatory/result pipeline thuộc M11 và không mở STORM/CoAgent deferred
milestones.
