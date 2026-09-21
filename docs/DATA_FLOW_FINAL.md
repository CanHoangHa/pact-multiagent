# Luồng xử lý dữ liệu cuối cùng cho scope static-allocation (`audit-v2`)

## 1. Mục đích của tài liệu

Tài liệu này chốt luồng xử lý dữ liệu sau khi đề tài được thu hẹp từ thí nghiệm
coding-agent/CI chạy thật sang thí nghiệm **trace-driven static allocation**.

Mục tiêu của phần data trong scope hiện tại là biến dữ liệu thô thành các
**confirmatory episode manifests** có thể kiểm tra, đóng băng và đưa cho tất cả
phương pháp phân công chạy trên cùng một đầu vào. Phần data không có nhiệm vụ:

- đo thời gian CI thật;
- hiệu chuẩn `alpha`, `beta`, `gamma` từ TravisTorrent;
- chạy agent để sửa code;
- đánh giá khả năng LLM giải quyết merge conflict bằng Merge-Bench;
- tạo kết quả nghiên cứu trực tiếp từ các builder-smoke hoặc structural audit.

Thứ tự ưu tiên khi các tài liệu mâu thuẫn nhau là:

1. `audit-v2:docs/PLAN.md` revision e tại commit
   `38c603068b515deeda7c08c679a61b937454408e`, đặc biệt Decision D1, Decision
   P1 và protocol tại mục 6;
2. `artifact/configs/parameters.yaml` và contract executable hiện hành;
3. `docs/protocol/overlap_v1/DECISIONS.md`, chỉ đối với các nguyên tắc không bị
   scope `audit-v2` thay thế;
4. proposal cũ và các báo cáo pilot/audit chỉ làm provenance; riêng Frozen64 được
   tái sử dụng làm sampling frame vì có deterministic stratified selection, seed và
   checksum trước khi có method outcome.

Vì vậy các thiết kế cũ như 3.000 task, 1.800 episode, ba mức overlap tuyệt đối,
TravisTorrent calibration hoặc full coding-agent benchmark không được tự động
đưa trở lại confirmatory protocol. Tài liệu này dùng `audit-v2` làm nguồn quyết
định cuối và ghi rõ phần nào đã chốt, phần nào mới là đề xuất cần freeze.

---

## 2. Kết luận ngắn gọn về các nguồn dữ liệu

| Nguồn | Vai trò trong scope hiện tại | Bắt buộc cho confirmatory run? |
|---|---|---:|
| SWE-Smith | Cung cấp task, repository, base commit, patch/test metadata và `target_files` để xây workload | Có |
| Repository snapshot của SWE-Smith | Cung cấp source tree đúng commit và bằng chứng tĩnh cho resource/demand | Có |
| Git history của các repository được chọn | Cung cấp bằng chứng lịch sử như `COCHANGE`, với cutoff chống future leakage | Có khi loại cạnh này được khai báo trong G |
| Merge-Bench | Nhánh historical merge-conflict replay của proposal cũ | Không; đã hoãn |
| TravisTorrent | Nhánh hiệu chuẩn wall-clock CI/delay của proposal cũ | Không; đã hoãn |
| Delay pilot `termcolor`/`chardet` và production pilot cũ | Bằng chứng kỹ thuật cho một mô hình delay khác | Không được dùng để sinh tham số confirmatory hiện tại |
| `parameters.yaml` | Tham số dimensionless đã khai báo trước cho mô hình static allocation | Có; phải đóng băng và bind bằng checksum |

Các artifact Merge-Bench, TravisTorrent và delay pilot đã tạo trước đây vẫn được
giữ để bảo toàn provenance và phục vụ nghiên cứu mở rộng. Chúng không bị coi là
"vô dụng", nhưng không nằm trên đường chạy chính hiện tại.

---

## 3. Sơ đồ luồng cuối

```text
SWE-Smith snapshot đã pin revision
        |
        v
Kiểm tra provenance và tính toàn vẹn raw data
        |
        v
Normalize task records
        |
        v
Curate phạm vi hợp lệ (ngôn ngữ, identity, commit, target/test evidence)
        |
        +------------------------------+
        |                              |
        v                              v
Clone/hydrate repository           Xây Task-Overlap Graph H
đúng base commit                   từ target_files
        |                              |
        v                              v
Trích xuất resource và G evidence  Đo delta/rho và chọn episode
IMPORT/CALL/COCHANGE/COVERAGE       theo N-conditioned coverage
        |                              |
        +---------------+--------------+
                        |
                        v
            Tạo demand D_i và candidate set A_i
                        |
                        v
             Tạo confirmatory manifests
                        |
                        v
       Chạy validation gates + bind parameters checksum
                        |
                        v
             Freeze manifests và chia shard
                        |
                        v
     Mỗi shard chạy tất cả methods trên cùng manifests
                        |
                        v
      Canonical JSONL trace -> episode CSV -> thống kê
```

Hai nhánh sau **không nối vào flow chính**:

```text
Merge-Bench ------> historical replay / external-validity extension (deferred)
TravisTorrent ----> empirical wall-clock delay calibration extension (deferred)
```

---

## 4. Chi tiết từng bước

### Bước 0 — Đóng băng protocol trước khi tạo dữ liệu confirmatory

Trước khi chọn episode cuối, nhóm phải chốt:

- revision của SWE-Smith;
- định nghĩa task đủ điều kiện;
- tập repository và quy tắc chia tập;
- các mức `N` của thí nghiệm chính;
- định nghĩa `delta`, `rho` và cách phủ miền overlap theo từng `N`;
- các loại bằng chứng được phép dùng trong Interaction Graph G;
- cutoff thời gian cho bằng chứng lịch sử;
- `parameters.yaml` và checksum;
- seed, activation-order protocol và capacity grid;
- schema version và `evidence_class`.

Các quyết định đã có và không cần mở lại là:

- thí nghiệm chính là static allocation, không có trục thời gian;
- task count chính là `N in {4, 8, 16, 32}`;
- `N = 64` chỉ là scaling extension sau khi toàn bộ pipeline `N <= 32` đã hoàn
  tất và tái lập được;
- density được phân tích liên tục; không có nhãn LOW/MEDIUM/HIGH tuyệt đối;
- `delta` là metric overlap chính, `rho` chỉ là diagnostic cấu trúc;
- capacity chỉ thay đổi số replica/worker, không thay `alpha`/`beta`;
- D1 bundle model và P1 `parameters.yaml` là contract của confirmatory run.

Các quantile theo từng `N`, nếu xuất hiện trong bảng/plot, chỉ là bin mô tả sau
khi tập workload đã freeze. Không dùng Q10/Q30/Q50/Q70/Q90 hoặc các ngưỡng một
phần ba cũ làm quota bắt buộc để chọn episode.

Không được nhìn kết quả của các phương pháp rồi quay lại đổi threshold, hệ số,
task pool hoặc manifest.

### Bước 1 — Pin và kiểm tra nguồn SWE-Smith

SWE-Smith phải được nhận diện bằng immutable Hugging Face Git revision, không chỉ
bằng tên dataset hoặc thời điểm tải. Metadata cần ghi tối thiểu:

- source URL/dataset ID;
- revision;
- thời điểm thu thập;
- SHA-256 của artifact tải về hoặc artifact normalized;
- schema version;
- số row và các lỗi/thiếu dữ liệu phát hiện được.

Raw bytes là bất biến. Nếu cần sửa logic, tạo output/version mới thay vì âm thầm
chỉnh dữ liệu nguồn.

### Bước 2 — Normalize task records

Mỗi task normalized cần giữ được các trường phục vụ identity, workload và
provenance, tối thiểu gồm:

- `instance_id`;
- `repository_id`;
- `base_commit` hoặc commit identity tương đương;
- ngôn ngữ;
- problem/task metadata cần thiết;
- `target_files`;
- test evidence như `FAIL_TO_PASS`/`PASS_TO_PASS` khi có;
- trạng thái hợp lệ và lý do loại;
- source revision và checksum.

Các giá trị thiếu phải để là unknown/null và đi qua quy tắc loại rõ ràng; không
được mặc định biến dữ liệu thiếu thành hợp lệ.

### Bước 3 — Curate population hợp lệ

Từ normalized population, chỉ giữ task phù hợp với protocol. Một task không được
đưa vào confirmatory pool nếu thiếu identity quan trọng, không checkout được
commit, không có `target_files`, hoặc không có bằng chứng bắt buộc mà protocol đã
khai báo.

Việc phân tầng repository theo kích thước chỉ phục vụ sampling/coverage. Không
được chọn lại repository sau khi xem outcome, hoặc chỉ để làm đẹp một vùng
overlap, vì như vậy có thể làm density bị confound với repository size.

Các con số audit cũ như 59.136 normalized rows, 50.902 Python-curated rows hoặc
frozen64 là bằng chứng về các giai đoạn trước; chúng không tự động trở thành final
confirmatory population nếu chưa vượt qua protocol và manifest gates mới.

### Bước 4 — Hydrate repository đúng snapshot

Mỗi repository/task được chọn phải liên kết được với source tree tại đúng commit.
Pipeline cần:

- clone hoặc dùng cache có checksum/provenance;
- xác minh commit tồn tại;
- checkout/materialize snapshot mà không làm thay đổi raw cache;
- xác minh file được task tham chiếu tồn tại theo quy tắc đã chốt;
- ghi lại failure thay vì tự đoán commit thay thế.

Snapshot này phục vụ xây resource/demand và bằng chứng Interaction Graph G. Nó
không có nghĩa là agent sẽ thực sự sửa và test repository trong scope hiện tại.

### Bước 5 — Xây Task-Overlap Graph H

H là **workload-design graph**, không phải Interaction Graph G.

- Node: một SWE-Smith task.
- Edge `(i,j)`: hai task trong cùng repository có ít nhất một `target_file` chung.

```text
target_files(i) intersection target_files(j) != empty
```

Mỗi edge nên giữ bằng chứng có thể audit:

- hai task ID;
- danh sách file chung;
- số file chung;
- số target file của mỗi task;
- Jaccard overlap;
- repository và source checksum.

Với episode `E` có `N` task:

```text
delta(E) = số task có ít nhất một hàng xóm trong H[E] / N
rho(E)   = 2 * số edge trong H[E] / (N * (N - 1))
```

`delta` là primary continuous overlap metric. `rho`, Jaccard, số edge, component
và degree là diagnostic phụ. Hai episode có cùng `delta` vẫn có thể khác mạnh về
cấu trúc overlap. `rho` không có trong proposal ban đầu; nó được bổ sung trong
overlap audit để mô tả độ dày cạnh, sau đó được giữ trong decision record và
compiler. Vì `rho` không tham gia chọn treatment, cost hay primary estimand nên
không cần xin duyệt lại chỉ để ghi/report nó. Nếu muốn dùng `rho` làm tiêu chí
sampling, factor hoặc covariate chính thì phải tạo protocol amendment.

Không dùng một bộ ngưỡng LOW/MEDIUM/HIGH tuyệt đối cho mọi `N`. Kết quả audit cho
thấy `delta` tăng và bão hòa khi `N` lớn; do đó episode construction phải phủ miền
khả thi theo từng `N`, còn phân tích chính giữ `delta` liên tục.

### Bước 6 — Chọn và đóng băng episode workload

Episode builder lấy task từ population hợp lệ và tìm các episode phủ miền
`delta` khả thi của từng repository và từng `N`. Mục tiêu là coverage có kiểm
soát, không phải ép dữ liệu đạt những threshold không khả thi.

Không chốt trước một quota kiểu "50 episode mỗi N" hoặc "đúng 3.000 task". Cỡ
mẫu phải theo protocol power của `audit-v2`:

- bắt đầu với 20 repository và 6 seed mỗi cell;
- chỉ mở rộng một lần lên 40 repository nếu power bảo thủ cho hiệu ứng 10% từ
  method-blinded pilot variance thấp hơn 0,80;
- chỉ tăng lên 12 seed nếu Monte Carlo error của stochastic method vượt 20% biến
  thiên giữa repository;
- 5 pilot repository chỉ dùng ước lượng variance, không dùng để suy luận kết quả.

Việc chia pilot/confirmatory phải ở cấp repository để task cùng repository và Git
history không rò qua hai tập. Membership, seed và quy tắc sampling phải freeze
trước khi unblind outcome. Candidate 2.999/3.000 task trước đây là audit artifact,
không phải release gate của workload mới.

Mỗi episode phải ghi:

- episode ID ổn định;
- repository và pinned commit;
- danh sách task ID;
- `N`;
- `delta`, `rho` và các diagnostic đã chọn;
- construction seed/phương pháp tìm;
- checksum của H inputs;
- trạng thái constructability và lý do nếu thất bại.

Random-null, guided witnesses và exploratory search không được gộp tùy tiện nếu
không cùng định danh episode và cùng protocol.

### Bước 7 — Xây Interaction Graph G

G là graph bằng chứng dùng để định giá structural interaction trong bài toán phân
công. G tách biệt về vai trò với H:

- H chọn task nào đi cùng nhau;
- G cho biết resource nào liên quan/tương tác và cung cấp trọng số cho cost.

Resource ontology hiện có thể biểu diễn `FILE`, `SYMBOL`, `TEST`, `CI_WORKER` và
`TOOL`, nhưng cost confirmatory chỉ charge các lớp không lồng nhau đã khai báo
trong `parameters.yaml`: `repository_resource` và `validation_worker`. `symbol`
và `test` được giữ làm metadata/evidence, không charge thêm để tránh double count.

Các loại edge/evidence có thể gồm:

- `IMPORT`: file/module phụ thuộc qua import;
- `CALL`: symbol/hàm gọi nhau;
- `COCHANGE`: hai file cùng thay đổi trong lịch sử Git;
- `COVERAGE`: test bao phủ file/symbol.

Chỉ đưa một loại edge vào production G nếu extractor, schema, provenance và quality
gate của loại đó đã hoàn tất. Nếu chỉ `COCHANGE` được xác nhận thì phải thu hẹp
tuyên bố về G; không được ghi rằng IMPORT/CALL/COVERAGE đã có chỉ vì schema hỗ trợ.

**Đề xuất cuối cho production G:** dùng Git `COCHANGE` làm tín hiệu trọng số chính
và duy nhất trong confirmatory G v1. Target-file overlap tiếp tục nằm trong H để
chọn/mô tả workload, không cộng lại vào primary G. Cách này thỏa contract
`independent_of_h=true`, tránh dùng cùng một quan hệ vừa tạo workload vừa chấm
method, và vẫn giữ đủ hai loại bằng chứng mà plan yêu cầu: target overlap trong H,
Git co-change trong G. Nếu nhóm muốn cộng target overlap vào G, đó phải là một
sensitivity/protocol version riêng với weight khai báo trước; sensitivity bỏ target
overlap phải luôn được báo cáo.

Weight policy được đề xuất để freeze là:

```text
name              = cochange_jaccard
normalization     = joint_commits / (left_commits + right_commits - joint_commits)
lookback          = 365 days before the pinned repository base commit
truncation        = exclude commits changing more than 100 files
rename_tracking   = 50% similarity, mapped back to the frozen resource path
collision_policy  = unit_same_file
independent_of_h  = true
```

`unit_same_file` chỉ là collision bookkeeping khi hai placement cùng dùng một
resource; nó không được tính là independent historical evidence và không thay thế
yêu cầu có off-diagonal COCHANGE evidence. Episode không có cạnh như vậy chỉ được
giữ nếu frozen policy khai báo `retain_as_declared_control`; compiler phải phân biệt
`collision_only_no_independent_g_evidence` với `zero_interaction_control`, và cả hai
không được đưa vào claim riêng về independent G.

Chỉ sinh pair cho resource xuất hiện trong **union target files của các episode đã
freeze**, thay vì liệt kê mọi cặp file trong toàn bộ lịch sử repository. Đây là phép
projection theo workload, không phải cắt xén bằng ngưỡng tùy ý, nên giữ nguyên mọi
co-change evidence có thể ảnh hưởng confirmatory run và tránh bùng nổ bậc hai ở
repository lớn.

Primary extraction dùng ordinary commits trong 365 ngày trước pinned base commit,
bỏ merge commits và commit thay đổi trên 100 file để merge mechanics, vendoring,
format hoặc refactor diện rộng không áp đảo tín hiệu file cùng được sửa. Ngưỡng này
được đăng ký trước khi chạy method và không được chỉnh theo outcome. Hai sensitivity
được tạo cùng lúc: cửa sổ 730 ngày với cùng large-commit policy, và cửa sổ 365 ngày
giữ mọi large commit. Rename được lần ngược với similarity 50% để lịch sử của tên
file cũ được ánh xạ vào resource path đã freeze. Merge chỉ được giữ làm diagnostic,
không trộn vào primary G.

Để tránh future leakage và circularity:

- mọi historical evidence phải xảy ra trước cutoff của task/episode;
- H/demand window và historical co-change window phải không giao nhau: G dùng các
  ancestor commit cũ hơn cutoff đã freeze, không dùng commit tương lai hoặc chính
  task patch;
- evidence phải có timestamp, cutoff, source/target resource ID, confidence và
  checksum;
- future evidence phải bị từ chối, không chỉ gắn cảnh báo.

### Bước 8 — Chuyển task thành demand `D_i` và candidate set `A_i`

Mỗi task có một demand bất biến `D_i`: tập resource/metadata mà mọi phương án đặt
task đều phải bảo toàn. Từ topology/capacity đã khai báo, builder tạo candidate
placement set `A_i`.

Một placement điển hình gồm:

- một workspace/repository replica;
- một validation worker;
- canonical resources tương ứng.

Mọi candidate của cùng task phải tương đương về functional demand. Phương pháp
phân công chỉ được chọn placement; không được thay patch, mức verification hoặc
implementation strategy của task.

Capacity được biểu diễn **chỉ bằng số replica/worker**, không đổi `alpha`, `beta`
theo capacity. Primary topology có số replica theo `parameters.yaml`; các mức còn
lại là sensitivity grid đã đăng ký trước.

### Bước 9 — Gắn tham số static-allocation

`artifact/configs/parameters.yaml` định nghĩa:

```text
d_r(k) = alpha_r * k + beta_r
```

Các hệ số hiện tại là dimensionless modeling choices:

- `repository_resource`: `alpha = 1`, `beta = 0`;
- `validation_worker`: `alpha = 2`, `beta = 1`;
- `gamma.primary = 1`;
- `gamma.sweep = [0.25, 1, 4]`;
- capacity sensitivity được biểu diễn bằng replica/worker count.

Chúng được khai báo và pre-register bởi Decision P1, không phải kết quả fit từ
TravisTorrent hoặc delay pilot. Không diễn giải modeled cost thành giây/phút.

Manifest bind tới checksum của parameter **file**. Trace còn phải ghi checksum
của effective parameter set để phân biệt các điểm `gamma` trong sweep. Không sửa
YAML sau khi confirmatory run đầu tiên bắt đầu; thay đổi nào cũng tạo protocol
version, manifests và run IDs mới.

### Bước 10 — Tạo confirmatory manifest

Confirmatory manifest là sản phẩm cuối của data pipeline và là hợp đồng đầu vào
chung cho mọi method. Tối thiểu nó phải chứa hoặc tham chiếu bất biến tới:

- repository và pinned revision;
- episode/task IDs;
- task demand `D_i`;
- candidate sets `A_i` và generator parameters;
- `N`, continuous density/overlap metadata;
- H provenance/checksum;
- G resources, edges, weights và provenance/checksum;
- capacity topology;
- seed và activation order;
- parameter-file checksum;
- schema/artifact versions;
- `evidence_class: confirmatory`.

Manifest `builder_smoke`, manifest thiếu nhãn hoặc manifest chưa bind parameter
checksum không được dùng làm kết quả nghiên cứu.

### Bước 11 — Chạy gates trước khi freeze

Một manifest chỉ được freeze khi tất cả kiểm tra cần thiết đều PASS:

1. task/repository/commit identity đầy đủ và checkout được;
2. H metrics tái tính được từ task IDs và H edges;
3. G không có dangling resource/edge hoặc future leakage;
4. mọi candidate bảo toàn `D_i`;
5. candidate set không rỗng và topology đúng capacity level;
6. interaction/exposure có thể route qua candidate placements theo Decision D1;
7. parameter file checksum khớp;
8. seed/activation order xác định và tái lập được;
9. `evidence_class` là `confirmatory`;
10. artifact checksums và schema versions đầy đủ.

Sau khi PASS:

- ghi final manifest checksums;
- ghi commit SHA của code/protocol;
- tạo các shard list rời nhau;
- mỗi manifest chỉ thuộc đúng một shard.

### Bước 12 — Bàn giao cho experiment runner

Phần chạy không còn thay đổi data. Mỗi người nhận một shard và chạy **tất cả**
phương pháp trên các manifest của shard đó, thay vì mỗi người chạy một method.
Điều này giữ so sánh paired trên cùng máy/episode.

Đường output là:

```text
frozen manifest + frozen parameters
        -> CoordinationInstance
        -> method allocation transcript
        -> canonical events.jsonl
        -> evaluator tái tính modeled social cost
        -> episode-level CSV
        -> paired statistics, tables và figures
```

Runner/evaluator không được âm thầm tái suy ra task pool, H, G hoặc parameter từ
raw data. Nếu checksum mismatch thì phải fail.

---

## 5. H, G và delay khác nhau như thế nào?

| Thành phần | Node/đối tượng | Quan hệ/chức năng | Dùng ở giai đoạn |
|---|---|---|---|
| H | Task | Hai task cùng target ít nhất một file | Chọn và mô tả episode workload |
| G | Resource | IMPORT/CALL/COCHANGE/COVERAGE có provenance | Tính structural interaction/exposure của placement |
| Delay function | Resource class và occupancy `k` | `d_r(k) = alpha_r k + beta_r` | Tính modeled congestion cost |
| Capacity | Số workspace/worker replica | Thay đổi số placement và occupancy trên từng resource | Factor/sensitivity của static experiment |

Không dùng `delta` của H làm delay. Không dùng delay pilot để tạo H/G. Không dùng
Merge-Bench merge conflict trực tiếp làm SWE-Smith task.

---

## 6. Trạng thái những phần đã làm trước đây

| Phần cũ | Có còn giá trị? | Có đi vào confirmatory run hiện tại? |
|---|---:|---:|
| SWE-Smith fetch/normalize/curation | Có, là nền tảng dữ liệu | Có, sau khi qua gate mới |
| Frozen64 và structural H audits | Có, chứng minh vấn đề threshold và feasibility | Không tự động; episode cuối phải được freeze lại theo protocol mới |
| Delta/rho feasibility và population sensitivity | Có, hỗ trợ quyết định dùng continuous delta/N-conditioned coverage | Là protocol evidence, không phải outcome |
| Git-history/co-change extraction | Có, có thể cung cấp G evidence | Chỉ sau khi map đúng final workload và qua provenance gates |
| Merge-Bench pipeline/replay | Có cho future external-validity arm | Không |
| TravisTorrent normalized 50k/build files | Có cho future empirical calibration | Không |
| Micro/main delay pilot | Có như feasibility/methodology artifact | Không |
| `delay_parameters.json` từ pilot | Có trong nhánh nghiên cứu cũ | Không thay `parameters.yaml` |

---

## 7. Phần data còn phải hoàn thành

Theo scope mới, data work chỉ thật sự xong khi có đủ:

1. final eligible SWE-Smith task population với provenance;
2. repository snapshots đúng commit và quality report;
3. repository-level pilot/confirmatory split và sampling seed được freeze;
4. final episode set cho các `N` chính;
5. production G policy được ghi vào decision record với trạng thái `FROZEN`, rồi
   G được dựng lại đúng trên resource union của các episode cuối;
6. demand `D_i` và candidate set `A_i` hợp lệ;
7. final `parameters.yaml` checksum;
8. `evidence_class=confirmatory` manifests bind đủ H/G/parameter/code provenance;
9. validation report PASS và frozen shard lists.

Nếu hiện chỉ có `builder_smoke` manifests hoặc production G chưa gắn với final
workload thì phần data **chưa hoàn tất**, dù fetch/normalize và nhiều audit đã chạy
xong.

---

## 8. Quy tắc diễn giải trong báo cáo

Được phép nói:

- SWE-Smith cung cấp workload/task metadata;
- H đo structural task overlap;
- G cung cấp auditable interaction evidence;
- modeled social cost được tính bằng tham số dimensionless đã freeze;
- Merge-Bench và TravisTorrent được giữ cho future extensions;
- structural audits hỗ trợ quyết định thiết kế protocol.

Không được phép nói:

- `alpha`, `beta` hiện tại được fit từ TravisTorrent;
- modeled delay là số giây/phút CI;
- structural overlap chứng minh conflict, retry hoặc completion delay thực tế;
- Merge-Bench đã validate confirmatory experiment;
- builder-smoke là kết quả nghiên cứu;
- schema hỗ trợ IMPORT/CALL/COVERAGE đồng nghĩa các bằng chứng đó đã được thu thập;
- global LOW/MEDIUM/HIGH overlap có cùng ý nghĩa ở mọi `N`.

---

## 9. Definition of Done cho data workstream

Phần data hoàn tất khi một người khác có thể lấy đúng commit, không liên hệ người
tạo dữ liệu, và thực hiện được chuỗi sau:

1. xác minh toàn bộ source/artifact checksum;
2. đọc một confirmatory manifest và truy ngược được task, repository, commit, H,
   G và parameter file;
3. tái tính được `delta`/`rho` và kiểm tra candidate-demand equivalence;
4. xác minh không có future leakage;
5. chạy setup/manifest validation đạt PASS;
6. chạy mọi method trên cùng manifest mà không fetch hoặc sửa lại data;
7. tái tính output từ canonical trace;
8. phân biệt rõ confirmatory evidence với smoke/exploratory/deferred artifacts.

Nếu chưa đạt một trong các điều kiện trên, artifact liên quan phải giữ trạng thái
candidate, exploratory hoặc blocked; không được đổi nhãn thành confirmatory.

---

## 10. Phần đã được hiện thực từ tài liệu này

Package `artifact/pact_artifact/data/confirmatory/` hiện cung cấp compiler fail-closed
cho ranh giới cuối của data pipeline. Compiler:

- đọc task, episode plan và H ở định dạng JSON, JSONL hoặc Parquet;
- yêu cầu task có `eligible=true`, full 40-character commit, target files và
  `fail_to_pass`;
- tái tính `delta`/`rho` và đối chiếu từng selected-task edge với H;
- chỉ nhận G specification có trạng thái `FROZEN`, weight policy đầy đủ và
  `independent_of_h=true`;
- mặc định yêu cầu G edge ngoài đường chéo với provenance độc lập; frozen policy
  có thể giữ trường hợp không có cạnh làm declared control, nhưng phải gắn nhãn
  riêng và báo số lượng;
- xác minh checksum của G source artifacts, timestamp/cutoff và future leakage;
- kiểm tra capacity level với `parameters.yaml`;
- tạo `D_i`, `A_i`, bind parameter checksum và gắn
  `evidence_class=confirmatory`;
- tạo manifest index, bốn shard rời nhau, freeze report và freeze lock;
- từ chối ghi đè output đã có.

Lệnh tổng quát từ repository root:

```powershell
python -m pact_artifact.data.confirmatory `
  --tasks <strict-task-table.parquet> `
  --episodes <frozen-episode-plan.parquet> `
  --h-edges <task-overlap-edges.parquet> `
  --interaction <frozen-interaction-weights.json> `
  --parameters artifact/configs/parameters.yaml `
  --protocol docs/DATA_FLOW_FINAL.md `
  --code-revision <full-40-character-commit> `
  --output-root artifact/data/confirmatory_v1 `
  --shards 4
```

Contract chi tiết của G input và output nằm trong
`artifact/pact_artifact/data/confirmatory/README.md`.

Compiler không tự chọn công thức/normalization cho G. Đây là chốt khoa học còn phải
được ghi thành decision record `FROZEN`; cho tới khi có G specification hợp lệ,
pipeline phải FAIL thay vì tự biến co-change hoặc H thành confirmatory edge weights.

---

## 11. Đề xuất cuối cùng sau khi đối chiếu toàn bộ tài liệu

### 11.1 Những gì đã được quyết định, không cần hỏi lại

| Nội dung | Quyết định cuối | Lý do |
|---|---|---|
| Scope | Trace-driven static allocation | `audit-v2` đã thay proposal benchmark động/coding-agent |
| Strategic object | D1 bundle model với `D_i`, `A_i` bất biến giữa methods | Đã đóng trong canonical plan và có executable contract |
| Parameters | Dùng P1 `parameters.yaml`; canonical LF SHA-256 hiện tại `30fba9f7dc37eebb7849609a863049b09e1a3b4b48cd68a99b80934889d8c4c6` | Không có calibration production hợp lệ để gọi là thời gian thật |
| Task count | Main `{4,8,16,32}`; `64` chỉ extension | Quy định trực tiếp trong `audit-v2` và compiler |
| Population | Giữ Frozen64 làm primary sampling frame; population129 chỉ làm structural representativeness sensitivity | Frozen64 đã được chọn từ 129 usable repos bằng deterministic stratified sampling trước method outcomes; tránh tái chọn population post-hoc |
| Overlap | `delta` liên tục là primary | Tránh ba tier tuyệt đối không khả thi/không so sánh được giữa N |
| `rho` | Secondary structural diagnostic | Đã có trong overlap audit, decision record, compiler; không thay treatment/cost |
| Capacity | Chỉ đổi số replica/worker | Tránh confound capacity với giá `alpha`/`beta` |
| TravisTorrent/Merge-Bench | Deferred extension | Không nằm trong đường chạy confirmatory static-allocation |

Kết luận riêng về `rho`: nhóm không cần họp để quyết định có được lưu `rho` hay
không. Chỉ cần xin quyết định mới nếu thay đổi vai trò của nó từ diagnostic sang
sampling factor, treatment hoặc primary analysis variable.

### 11.2 Các nhóm quyết định còn thiếu trước khi chạy confirmatory

1. **Freeze repository split:** xác định 5 pilot repository, 20 confirmatory
   repository ban đầu, seed và quy tắc mở rộng lên 40. Các tập không giao nhau.
2. **Freeze G v1 policy:** xác nhận policy đã hiện thực: `cochange_jaccard`, cửa
   sổ 365 ngày, ordinary commits, loại commit trên 100 file, rename 50%,
   `unit_same_file`, workload projection và disjoint historical window.
3. **Freeze episode plan:** chọn episode cho `N={4,8,16,32}` phủ miền `delta` khả
   thi theo repository/N, không có quota LOW/MEDIUM/HIGH và không dựa trên method
   outcome.
4. **Freeze artifact bundle:** strict tasks, H, episodes, G, parameters, source
   revisions và code revision phải qua compiler/gates rồi mới tạo 4 shard.

Đây mới là bốn **nhóm** quyết định, không phải bốn checkbox đủ để chuyển ngay sang
`FROZEN`. Frozen64 membership được giữ nguyên. Phiên bản đề xuất hiện tại đã chốt
hard cap search 4096, tối đa ba distinct-`delta` workload cho mỗi `(repository,N)`
và G 365 ngày; phần còn lại trước freeze là chạy audit/pilot bằng đúng policy này,
áp dụng expansion gate một lần và ghi phê duyệt của nhóm. Trước khi freeze phải hoàn
tất các release gate tại mục 12.

Mục đích của việc freeze là ngăn researcher degrees of freedom: sau khi thấy PACT
hoặc baseline chạy tốt/xấu, nhóm không còn quyền đổi repository, density, công thức
G, cửa sổ lịch sử hoặc sample size theo cảm tính.

### 11.3 Trạng thái dữ liệu hiện tại

| Artifact | Trạng thái | Cách dùng tiếp |
|---|---|---|
| 11 SWE-Smith raw shards | Đã tải và kiểm tra ở giai đoạn acquisition | Giữ bất biến, bind revision/checksum |
| 59.136 normalized rows | Đã có | Nguồn cho curation, không chạy trực tiếp |
| 50.902 Python-curated rows / 131 repos | Đã có | Population trước checkout gate |
| 50.066 strict tasks / 129 repos | Đã có | Candidate population cho split và episode selection |
| Frozen64 + H 25.806 nodes / 826.744 edges | Structural audit đã có | Dùng làm evidence/nguồn xây lại workload; không tự coi là confirmatory |
| Candidate 2.999-task design | `WORKLOAD_NOT_PROMOTED` | Không dùng làm quota hay final episode set |
| Candidate split/workloads v1 | Đã sinh: 5 pilot + 20 initial confirmatory + 35 reserve; 100 workload, 1.800 capacity/seed rows | Chỉ là preflight; thiết kế một workload cho mỗi `(repository,N)` phải được sửa/biện minh trước khi freeze |
| Candidate split/workloads v4 | Đã sinh: 5 pilot + 20 initial confirmatory + 35 reserve; 298 workload, 5.364 capacity/seed rows, 2.856 task unique | Candidate nhiều workload/repo/N; 78/100 repo/N có ba `delta` phân biệt, 22/100 repo/N support collapsed (234/64 workload rows tương ứng) |
| Projected Git co-change G v4 | Đã sinh trên 584 resources: 71.776 ordinary commits, 10.809 edges, không future leakage | 35 workload/630 episode rows không có independent G edge; chờ compiler phân loại collision-only/zero-interaction và chờ freeze history-window policy |
| Candidate split/workloads v5 | Đã sinh theo hard cap 4096: 276 workload, 4.968 capacity/seed rows, 2.696 task unique | 88/100 repo/N có đủ ba distinct `delta`; 12/100 collapsed và chỉ giữ một workload tại `delta` trùng |
| Projected Git co-change G v5 | Đã sinh trên 569 resources: primary 365 ngày có 2.373 edges; sensitivity 730 ngày có 4.783 edges; include-large có 4.930 edges | Primary: 2.934/4.968 rows có independent G edge, 113 workload control; 730 ngày: 4.140/4.968 rows, 46 workload control; vẫn chưa `FROZEN` |
| Full-history/co-change artifacts cũ | Preliminary | Chỉ dùng kiểm extractor/provenance; không thay projected G v1 |
| Pilot compiler | Đã hiện thực, fail-closed | Chỉ nhận `partition=pilot` + G `CANDIDATE`; xuất `evidence_class=pilot`, `pilot_lock.json`, không xuất freeze lock |
| Pilot manifests v5 | Đã compile PASS: metadata/checksum của 1.080 manifest từ 5 pilot repositories và 4 shard được lưu tại `artifact/data/pilot_manifests_v5/`; payload được phân phối riêng bằng `pilot_manifests_v5_bundle.zip` | Đầu vào chung cho PACT/baseline pilot sau khi giải nén; mang `evidence_class=pilot`, chưa chạy benchmark và không phải confirmatory evidence |
| Runtime protocol v4 / Pilot manifests v9 | ILP chạy một lần/episode; calibration outcome-blind trên 5 ca N=16 và 5 ca N=32 chốt solver/process budget 5/6 giây. N=16 đạt 5/5 OPTIMAL ở cả 2/5/10 giây; N=32 chỉ 2/5 OPTIMAL ở 5 và 10 giây. Public-path Docker smoke trên commit `5d43c26` PASS: N=4/8/16 OPTIMAL, N=32 TIMEOUT_NO_SOLUTION và toàn bộ process kết thúc an toàn. | N<=16 chỉ được dùng làm exact reference khi có verified `OPTIMAL`; N=32 là budgeted baseline, không có exact-optimum claim. Pilot-v9 đủ điều kiện runtime để dispatch sau khi full test suite trên release commit PASS. |
| Confirmatory compiler | Đã hiện thực, fail-closed | Chạy ở ranh giới cuối sau khi episodes và G đã freeze |
| Confirmatory manifests/shards | Chưa có | Đây mới là output cuối còn phải tạo |

Vì vậy phần fetch/normalize/strict population và structural H không bị bỏ đi.
Chúng là đầu vào đã hoàn thành phần lớn. Phần chưa xong là chuyển chúng thành một
episode set có protocol hợp lệ, dựng G độc lập đúng trên episode đó, rồi compile
ra manifests có thể tái lập.

### 11.4 Thứ tự hiện thực được chốt

1. Thực hiện blinded structural audit theo mục 12, chưa chạy/đọc outcome của PACT
   hay baseline.
2. Tạo decision record phiên bản mới, ghi đầy đủ các quyết định ở 11.2 và 12 cùng
   checksum của canonical `audit-v2` plan.
3. Freeze quy tắc repository split ở cấp repository; tuyệt đối không split task
   cùng repo qua pilot và confirmatory. Exact membership được sinh một lần từ seed.
4. Sinh nhiều episode candidates trong mỗi `(repository,N)` để tạo within-repository
   variation của continuous `delta`; chạy search-stability và constructability gates.
5. Chốt pilot episode set và pilot G theo cùng contract dự kiến cho confirmatory;
   chạy 5 pilot repositories chỉ để lấy method-blinded variance và Monte Carlo error.
6. Áp dụng đúng một lần các expansion rule đã đăng ký: repository `20 -> 40` nếu
   power dưới 0,80 và seed `6 -> 12` nếu Monte Carlo error vượt ngưỡng.
7. Sau pilot, freeze population, exact repository membership, episode-selection
   algorithm, episode IDs, historical window, G policy, analysis plan và sample size.
8. Lấy union repository-relative resources từ các confirmatory episode đã freeze;
   dựng lại G tới cutoff, chạy primary extraction và các sensitivity đã đăng ký.
9. Chạy confirmatory compiler để tạo manifests, index, `freeze_lock.json` và 4 shard.
10. Chỉ sau đó mới chạy methods trên confirmatory shards. Data pipeline không được
    tự sửa task/episode/G khi benchmark đã bắt đầu.

### 11.5 Điểm dừng an toàn

Không chạy benchmark confirmatory ngay sau khi có H hoặc raw co-change output.
Điểm được phép bàn giao cho runner là khi đồng thời có:

```text
frozen repository split
+ frozen episodes (N <= 32)
+ frozen independent G v1
+ frozen parameters
+ compiler PASS
+ freeze_lock.json và 4 disjoint shard lists
```

Nếu thiếu một thành phần, output phải tiếp tục mang nhãn `candidate`,
`exploratory`, `builder_smoke` hoặc `blocked`; không được gọi là confirmatory.

---

## 12. Methodological repair bắt buộc cho phiên bản hướng tới FSE

Mục này có quyền ưu tiên so với các con số candidate đã sinh ở mục 11.3. Test phần
mềm PASS chỉ chứng minh implementation tuân contract; nó không chứng minh thiết kế
thực nghiệm có construct validity, đủ power hoặc không bị confounding.

### 12.1 Population và phạm vi suy rộng

**Quyết định:** giữ Frozen64 làm primary sampling frame. Frozen64 đã được lấy từ 129
usable repositories bằng deterministic stratified sampling without replacement theo
repository size, seed `20260905`, trước method outcomes. Không lấy mẫu lại từ 129 chỉ
để cải thiện overlap, constructability hoặc kết quả method.

Population129 chỉ dùng cho structural representativeness sensitivity; không cần dựng
production G hoặc chạy methods trên cả 129 repository. Báo cáo phải công bố sampling
frame, strata `21/21/22`, seed, population/artifact checksum và hai repository đã bị
loại trước sampling vì `COMMIT_NOT_FOUND`.

Primary grid cần common support cho `N={4,8,16,32}`. Hiện structural audit cho thấy
60/64 repositories support `N=32`; bốn trường hợp còn lại phải được ghi tên/lý do và
kiểm tra bằng constructability rule đã đăng ký. Sau gate này, split dự kiến là 5 pilot,
20 initial confirmatory và reserve đủ để mở rộng một lần lên 40. Không được thay repo
sau khi xem method outcome. Claim chỉ áp dụng cho strict-eligible Python SWE-Smith
population mà sampling process đại diện, không cho mọi repository/ngôn ngữ.

### 12.2 Episode design phải có biến thiên overlap trong cùng repository

Thiết kế candidate v1 chỉ có một workload cho mỗi `(repository,N)`. Nếu các repository
khác nhau nhận các target `delta` khác nhau, quan hệ method-density có thể bị lẫn với
đặc điểm repository. **Quyết định:** candidate v2 phải tạo nhiều task set trong cùng
`(repository,N)` khi feasible support cho phép:

1. tạo **nhiều workload đã freeze trong cùng `(repository,N)`** khi miền khả thi
   cho phép;
2. phủ các điểm khác nhau trên miền continuous `delta` khả thi của chính cặp
   `(repository,N)`, không gọi chúng là LOW/MEDIUM/HIGH treatment;
3. báo within-repository và between-repository support của `delta` theo từng `N`;
4. đặt số workload bằng blinded support/power/compute decision đã ghi trước, không
   mặc định lấy một workload hoặc một quota đẹp mắt;
5. gắn `DENSITY_SUPPORT_COLLAPSED` khi nhiều target rơi vào cùng observed `delta`,
   thay vì giả vờ rằng chúng là các density condition khác nhau.

Ngay cả khi có within-repository variation, primary wording là association/moderation,
không phải causal effect tuyệt đối, vì các workload có `delta` khác nhau cũng chứa
task composition khác nhau. Repo/N không có distinct support bị loại khỏi claim chính
về method-by-density nhưng vẫn có thể nằm trong overall paired method comparison.

### 12.3 Episode search phải ổn định và không điều khiển ngầm bằng `rho`

Preflight cho thấy budget 128--1024 chưa đạt plateau. Để tránh kéo dài search cho
đến khi dữ liệu trông thuận lợi, production rule được đăng ký trước là hard cap
`candidate_samples_per_repository_n = 4096`. Blinded structural audit chạy các
budget `{128,256,512,1024,2048,4096}` trên ba audit seed và báo:

- coverage/min/max/quantile của `delta` tìm được theo repository và `N`;
- tỷ lệ episode lặp lại hoặc độ ổn định của selected support;
- tỷ lệ constructability failure;
- thời gian/chi phí tìm kiếm;
- điểm mà tăng budget không còn cải thiện coverage đáng kể.

Episode selector không được dùng `rho` làm tie-break ngầm nếu protocol chỉ khai báo
`delta` là sampling target. Tie-break mặc định phải độc lập với diagnostic outcome,
ví dụ canonical task-ID order sau seeded sampling. Nếu muốn dùng `rho` để bảo đảm
structural diversity, phải preregister nó như sampling dimension và báo joint
support `(delta,rho)`.

**Bằng chứng dẫn đến quyết định:** audit v3 đã chạy 2.880 tổ hợp trên Frozen64 common
support với budget `{128,256,512,1024}` và ba audit seed. Khi tăng từ 512 lên 1024,
88,61% repo/N/seed giữ nguyên observed min/max `delta`, còn selected-delta support
giữ nguyên 86,25%; số trường hợp collapsed giảm từ 118 xuống 112 trên 720 dòng mỗi
budget. Vì vẫn còn thay đổi đáng kể ở 1024, audit tiếp theo bổ sung 2048 và 4096.
`search_stability_final_budget = 4096` là giới hạn tính toán đăng ký trước, không
phải tuyên bố rằng 4096 chắc chắn đạt plateau. Nếu vẫn còn bất ổn tại hard cap, báo
con số đó thành limitation và không tăng budget sau khi đã xem method outcome.

### 12.4 Cửa sổ lịch sử và sensitivity của G

`cochange_jaccard` là primary G hợp lý cho structural interaction, nhưng dùng toàn
bộ ancestor history có thể làm project age và kiến trúc lỗi thời chi phối trọng số.
Policy được đề xuất và đã hiện thực dùng 365 ngày trước pinned base commit, ordinary
commits, loại commit trên 100 file và theo rename ở similarity 50%. Decision record
ghi chính xác:

- cutoff cho từng repository/episode;
- lookback rule;
- ordinary/merge commit policy;
- rename/path normalization;
- large-commit policy;
- công thức normalization và zero-denominator behavior.

Hai sensitivity đã đăng ký và được builder sinh riêng là: 730 ngày với cùng ngưỡng
100 file, và 365 ngày nhưng giữ mọi large commit. Chúng không thay primary analysis
sau khi xem method outcome. Claim chỉ là **structural co-change exposure**, không
phải conflict, rework hay thời gian CI thực tế.

### 12.5 Phân loại control chính xác

Episode không có off-diagonal co-change edge nhưng có same-file collision không
phải zero-interaction/zero-routability control. Chúng phải mang nhãn:

```text
collision_only_no_independent_g_evidence
```

Các episode này được giữ theo policy đã freeze và phân tích riêng. Chỉ được gọi là
negative control khi mọi interaction mechanism được dùng trong cost đều bằng 0 và
điều kiện đó được compiler kiểm chứng.

### 12.6 Oracle footprint và giới hạn construct validity

`target_files` trích từ patch là ground-truth information thường chưa biết đầy đủ
tại thời điểm scheduler thực tế ra quyết định. Primary experiment vì vậy phải được
mô tả là:

```text
oracle trace-driven static allocation using ground-truth change footprints
```

Không được suy rộng trực tiếp sang deployable online scheduler. Nếu đủ nguồn lực,
đăng ký một sensitivity arm với footprint bị nhiễu hoặc footprint dự đoán; nếu
không, giữ claim hẹp và ghi đây là limitation.

### 12.7 Đơn vị suy luận và analysis plan

Các manifest/capacity/seed rows không phải các quan sát độc lập. Repository là
independent cluster chính; workload, `N`, capacity và seed là repeated observations
bên trong repository. Analysis plan phải freeze trước confirmatory và tối thiểu ghi:

- primary outcome/estimand và hướng tốt-xấu;
- primary comparison và baseline;
- paired comparison trên cùng workload;
- repository-cluster bootstrap hoặc hierarchical/mixed-effects model;
- cách xử lý stochastic và deterministic methods;
- missing/failed run policy;
- multiplicity correction cho secondary outcomes;
- confidence interval và effect size, không chỉ p-value;
- sensitivity analyses và tiêu chí loại run.

Không được dùng 1.440 episode rows như 1.440 independent samples. Seed chỉ đo Monte
Carlo variation; lặp seed không tự động làm tăng số đơn vị suy luận khoa học.

### 12.8 Blinded power và quy tắc mở rộng

Pilot 5 repository không dùng để ước lượng hiệu quả hoặc chọn phiên bản method tốt
nhất. Nó chỉ được dùng để ước lượng variance/feasibility mà không đọc method labels
hoặc comparative outcome. Báo cáo power phải chứa:

- SESOI 10% và lý do chọn;
- variance estimator và conservative assumptions;
- estimated power với 20 repository;
- quyết định có mở rộng đúng một lần lên 40 hay không;
- Monte Carlo error so với between-repository variation;
- quyết định giữ 6 hay tăng một lần lên 12 seed.

Quy tắc và code power phải được freeze trước khi unblind pilot. Nếu pilot không thể
được làm mù ở mức cần thiết, phải ghi rõ phần nào được quan sát và cấm dùng thông tin
đó để thay đổi hypothesis, outcome hoặc method.

### 12.9 Reproducibility, provenance và AI disclosure

Replication package cuối phải hỗ trợ một lệnh hoặc một chuỗi lệnh được tài liệu hóa
để tái tạo normalized data, H, episode set, G, manifests, traces, tables và figures
từ các source revision hợp lệ. Package tối thiểu phải có:

- data/code/protocol revisions và SHA-256;
- environment/dependency lock;
- schema và data dictionary;
- exclusion/quality reports;
- `freeze_lock.json`, shard membership và random seeds;
- machine-readable run metadata;
- Data Availability statement, license và hướng dẫn lấy artifact không thể phân phối;
- audit log phân biệt pilot, exploratory và confirmatory outputs.

Vì AI đã tham gia thiết kế flow, phân tích dữ liệu và/hoặc sinh code, bản thảo phải
mô tả cụ thể AI được dùng ở công đoạn nào, đầu ra nào đã được con người kiểm tra và
biện pháp nào ngăn AI làm thay đổi protocol sau khi unblind. Yêu cầu về Data
Availability, artifact và disclosure phải được đối chiếu lại với CFP chính thức của
năm nộp bài trước submission. Tại thời điểm soạn tài liệu, nguồn đối chiếu là
[FSE 2027 Research Papers](https://conf.researchr.org/track/fse-2027/fse-2027-papers).

### 12.10 Release gates và quyết định GO/NO-GO

#### Gate A — Cho phép chạy pilot

- population option và repository split rule đã được ghi;
- episode selector không còn tie-break `rho` ngoài protocol;
- search-stability audit đã chạy tới hard cap 4096 và residual instability đã được
  ghi thành limitation;
- pilot episodes có within-repository `delta` support hoặc claim đã được hạ;
- primary G history window và control taxonomy đã được ghi;
- pilot manifest/compiler PASS và tách khỏi confirmatory repositories.

#### Gate B — Cho phép freeze confirmatory data

- blinded power/Monte Carlo report đã sinh và expansion rule đã áp dụng đúng một lần;
- exact repository membership, sample size và analysis plan đã khóa;
- H/G/episode/parameter/source checksums đầy đủ;
- oracle-footprint condition và phạm vi claim được ghi trong protocol;
- sensitivity analyses được đăng ký trước;
- team/GVHD ký hoặc ghi nhận decision record `FROZEN`.

#### Gate C — Cho phép chạy confirmatory benchmark

- compiler PASS trên toàn bộ manifest;
- `freeze_lock.json` và 4 shard rời nhau đã tạo;
- mọi method chạy cùng workload/capacity/parameter bundle;
- evaluator chỉ đọc canonical trace và không tái tạo data post-hoc;
- output path/version tách biệt khỏi pilot và smoke runs.

Nếu một gate FAIL, không được lách bằng cách đổi nhãn file. Phải sửa trên protocol
version mới, chạy lại các gate bị ảnh hưởng và giữ lại provenance của phiên bản cũ.

### 12.11 Tiêu chí hoàn tất ở mức bài báo

Data workstream chỉ được gọi là sẵn sàng cho bài báo khi ngoài Definition of Done ở
mục 9 còn có:

1. đủ within-repository support hoặc claim về `delta` đã được giới hạn rõ;
2. population và external-validity boundary có thể truy nguyên;
3. không có lựa chọn sampling/G/statistics được đổi sau unblinding;
4. inference dùng repository-level clustering;
5. power report, sensitivity plan và failure policy đã freeze;
6. replication package/Data Availability/AI-use disclosure đã được chuẩn bị;
7. mọi bảng/figure truy ngược được tới frozen manifests và canonical traces.

Hoàn thành các gate này không bảo đảm bài được nhận tại FSE, nhưng loại bỏ các lỗi
thiết kế dễ bị reviewer phản biện và làm cho claim khớp với bằng chứng thực sự.

---

## 13. Đề xuất cuối đã được hiện thực ngày 2026-09-16

Mục này là bản tóm tắt duy nhất để nhóm review. Các con số dưới đây thay thế những
candidate default 128/toàn-history trước đó, nhưng chưa tự biến artifact thành
confirmatory hoặc `FROZEN`.

### 13.1 Quyết định được đề xuất

1. Giữ Frozen64 làm sampling frame; lấy 60 repository có common support cho
   `N={4,8,16,32}`, chia 5 pilot, 20 confirmatory ban đầu và 35 reserve ở cấp
   repository.
2. Mỗi `(repository,N)` giữ tối đa ba workload có **giá trị `delta` khác nhau**.
   Ba target fraction `0.2/0.5/0.8` là vị trí 20%/50%/80% trong observed feasible
   range của chính `(repository,N)`, không phải ngưỡng `delta` tuyệt đối và không
   mang nhãn LOW/MEDIUM/HIGH. Khi nhiều target rơi vào cùng `delta`, chỉ giữ một
   workload và đánh dấu support collapsed.
3. Episode search dùng hard cap 4096 candidate draw cho mỗi `(repository,N)`.
   Audit chạy `{128,256,512,1024,2048,4096}` với ba seed. 4096 là giới hạn tính
   toán đăng ký trước; nếu chưa plateau thì báo limitation, không tiếp tục tăng sau
   khi nhìn method outcome. `rho` chỉ được lưu diagnostic; tie-break dùng canonical
   task-ID tuple.
4. Primary G chỉ dùng historical `COCHANGE` với Jaccard, độc lập với H. Cửa sổ
   primary là 365 ngày trước pinned base commit, không chứa base commit; bỏ merge,
   bỏ commit thay đổi trên 100 file và lần rename ngược với similarity 50%.
5. Hai G sensitivity được sinh riêng: 730 ngày với cùng large-commit policy; và
   365 ngày nhưng giữ mọi large commit. Sensitivity không được thay primary sau
   khi xem outcome.
6. Pilot chỉ dùng 5 repository để lấy variance/power/Monte Carlo error ở chế độ
   method-blinded. Power dưới 0,80 thì mở rộng 20->40 repository đúng một lần;
   Monte Carlo error lớn hơn 20% between-repository variation thì tăng 6->12 seed
   đúng một lần. Pilot không chọn winner và không hỗ trợ confirmatory inference.
7. Episode không có independent G edge nhưng còn same-resource collision mang nhãn
   `collision_only_no_independent_g_evidence`; chỉ compiler-verified all-zero mới
   được gọi `zero_interaction_control`.

### 13.2 Phần code đã hiện thực

- `artifact/pact_artifact/data/confirmatory/preparation.py`: enforce production
  budget bằng final registered budget; chỉ giữ distinct-`delta` workload; ghi hard
  cap và selection rule vào report.
- `artifact/pact_artifact/interaction_graph/git_history/projected.py`: parse Git
  name-status, theo rename ngược, áp dụng lookback/large-commit policy, sinh primary
  và hai sensitivity G artifact.
- `artifact/pact_artifact/data/confirmatory/pilot_gate.py`: CLI thuần rule-based
  để quyết định 20/40 repository và 6/12 seed; từ chối input chứa winner, method
  ranking hoặc comparative effect estimate.
- `artifact/pact_artifact/data/confirmatory/pilot_compile.py`: compiler riêng cho
  pilot; bắt buộc mọi row thuộc `partition=pilot`, chỉ nhận G `CANDIDATE`, bind
  H/G/parameters/protocol/code vào manifest và gắn `evidence_class=pilot`. Nó chỉ
  tạo `pilot_compile_report.json` + `pilot_lock.json`, tuyệt đối không tạo
  `freeze_lock.json`.
- `artifact/data/pilot_manifests_v7/`: Git chỉ lưu `manifest_index.jsonl`, bốn
  shard, compile report, pilot lock và hướng dẫn giải nén. 1.080 pilot manifest
  dạng deterministic gzip nằm trong bundle phân phối riêng
  `pilot_manifests_v7_bundle.zip`; SHA-256 của bundle được lưu trong Git. Sau
  khi giải nén, đây là input sẵn sàng cho runner, chưa phải kết quả
  PACT/baseline.
- `docs/protocol/static_allocation_v1/decision_record.json`: machine-readable
  policy cho toàn bộ quyết định trên.
- `artifact/configs/confirmatory_data_v1.json`: candidate output mới dùng namespace
  `v5` để không ghi đè v4 và giữ provenance.
- Test confirmatory kiểm tra distinct `delta`, budget contract, 12/24-month policy,
  large-commit exclusion/sensitivity, rename mapping và pilot expansion gate.

### 13.3 Những gì chưa được phép gọi là xong

Code và policy candidate không thay thế evidence. Audit 2048/4096 và candidate G v5
đã chạy; pilot compiler chỉ chuẩn bị đầu vào chạy thử và không làm thay đổi trạng
thái candidate. Trước `FROZEN` vẫn phải:

1. nhóm review báo cáo v5 và xác nhận policy candidate;
2. dùng các manifest `evidence_class=pilot` chạy 5 pilot repository, tạo
   method-blinded pilot summary và áp dụng pilot gate;
3. nhóm/GVHD ghi nhận quyết định cuối trong decision record;
4. compiler tạo final manifests, `freeze_lock.json` và bốn shard rời nhau.

Không chạy confirmatory methods trước khi bốn bước này hoàn tất.

### 13.4 Pilot execution gate được bổ sung ngày 2026-09-17

Review độc lập bundle v5 phát hiện manifest/data design hợp lệ nhưng execution protocol
chưa đủ để dispatch. Nhóm chấp nhận các sửa đổi sau; đây là hardening của cách chạy,
không thay population, H, G, 5 pilot repository hay 1.080 episode đã chọn:

1. `run_slice.py --pilot-blinded` chỉ in tiến độ tổng, không in method/cost/exposure.
   Raw trace và CSV vẫn là sealed evidence; người quyết định expansion không được mở
   chúng trước khi summary và pilot gate được ghi bất biến.
2. `pilot_summary.py` là implementation duy nhất của method-blinded design summary.
   Nó đòi đủ sáu primary methods cho từng manifest; dùng paired log-cost của comparison
   đã đăng ký, global label swap, repository-equal-weight variance và percentile
   bootstrap 95%. Nếu interval SD rộng hơn factor 2, upper endpoint được dùng cho power.
   Output schema không có method label, observed effect, winner hay ranking.
3. `run_slice.py` fail-fast trước khi ghi trace nếu set method chứa ILP mà PuLP/CBC
   không chạy được hoặc không khớp đúng solver identity đã khóa. Runtime chính thức
   dùng PuLP 3.2.1 + CBC 2.10.3; chỉ kiểm tra CBC tồn tại là chưa đủ.
4. `--resume` chỉ skip trace đã được evaluator đọc lại và khớp `run_id`, `episode_id`,
   method, manifest checksum và toàn bộ runtime identity gồm protocol checksum, gamma,
   seed slot, repetition index, effective seed và activation-order checksum. Trace
   rỗng/dở/hỏng/sai cell làm cả batch dừng trước khi chạy phần còn thiếu; raw evidence
   không bị overwrite, CSV dẫn xuất được dựng lại.
5. JSON metadata được ghi bằng LF ở cấp byte trên mọi OS. Bundle v5 có đúng một lock
   mismatch ở `pilot_compile_report.json` do CRLF trong ZIP nhưng LF trong Git; vì vậy
   v5 bị supersede và không được dispatch. Bundle mới phải có zero lock mismatch sau
   clean-checkout audit.
6. Resource smoke chọn trước manifest đầu tiên theo lexical order trong index thỏa
   `N=32` và validation-worker multiplier `2x`; không đọc modeled cost. Formulation cũ
   timeout sau khoảng 548 giây và dùng peak gần 1,7 GiB. Sau khi collapse conflict theo
   `(task pair, workspace)` và loại worker symmetry bằng balanced worker assignment
   tương đương chính xác, smoke compatibility trước runtime refactor đạt CBC `optimal`
   trong 0,89 giây, wall time 1,43 giây, peak khoảng 40 MiB Python và 28 MiB CBC.
   Sau runtime refactor, một lỗi ghép đường dẫn tạm LP/MPS khiến CBC trả
   `MissingSolution`; lỗi này đã được sửa và có regression test thật với CBC.
7. Smoke theo đúng `runtime-confirmatory-v1` chạy đủ 36 cell cho mỗi case mà không đọc
   modeled cost. `N=4/2x` đạt 36/36 `OPTIMAL`, verified và reportable. `N=32/2x`
   kết thúc an toàn theo giới hạn đã khóa: 35 `TIMEOUT_NO_SOLUTION`, một
   `FEASIBLE_TIMEOUT`, và 36/36 process tree được xác nhận đã dừng. Đây là PASS cho
   resource/process-safety smoke, không phải bằng chứng rằng N=32 có exact optimum.
   Protocol cấm đổi mốc 1 giây sau khi nhìn performance; exact-reference analysis chỉ
   dùng row `OPTIMAL` đã verified. Unit test đối chiếu ILP với exhaustive optimum trên
   instance nhỏ tiếp tục PASS.

Runtime refactor cũng thay cardinality của output: mỗi `(episode, method)` có sáu seed
slot nhân sáu repetition. `pilot_summary.py` vì vậy pair method trong đúng từng runtime
cell, kiểm tra đủ lưới 36 cell, bind runtime protocol checksum, rồi mới aggregate theo
repository. Summary vẫn không xuất method label, observed effect, winner hay ranking.

Balanced worker reduction không đổi bài toán: validation workers không có cạnh trong G,
mọi task có Cartesian product của cùng workspace/worker set, và mọi worker dùng cùng
affine delay không âm. Vì vậy objective tách thành phần workspace và worker; phân công
worker cân bằng tối thiểu hóa phần worker độc lập với workspace. Đây là exact symmetry
reduction, không phải heuristic và không làm thay đổi treatment.

Điều kiện dispatch pilot sau hardening:

- code summary/runner/ILP và protocol này đã commit trước khi xem outcome;
- bundle version mới bind đúng code revision và protocol SHA-256;
- lock verification từ clean checkout không có mismatch;
- PuLP/CBC preflight PASS trên từng máy;
- N=4/2x đạt exact/reportable; N=32/2x hoàn tất dưới supervisor, không orphan/OOM và
  mọi timeout được gắn nhãn trung thực;
- runner luôn dùng `--pilot-blinded --resume` và raw outputs được giữ sealed tới khi
  pilot expansion decision đã ghi.

## 14. Maximum-cohort và production-G freeze bổ sung ngày 2026-09-21

`runtime_protocol_v5.yaml` thống nhất rule method-blinded bằng `k_min=20`,
`k_max=40`, `block_size=20`. Trước pilot, preparation chỉ đăng ký deterministic rank:
5 pilot, 20 confirmatory ban đầu, 20 expansion đầu tiên và 15 reserve còn lại. Rank
được quyết định trước outcome; pilot gate không được tự chọn repository.

Pilot-v9 tiếp tục dùng Candidate G v5 đã bind trong manifest. Không dùng graph
`original-DAG`, không build production G và không đổi decision record sang `FROZEN`
trước pilot. Sau khi raw pilot được sealed, method-blinded gate chạy đúng một lần và
chọn kích thước 20/40 cùng 6/12 seed. Selection artifact lúc đó mới materialize 20
repo ban đầu hoặc prefix 20 repo expansion đã đăng ký.

Production G Candidate chỉ project lên resource universe của đúng 20 hoặc 40
confirmatory repository được gate chọn; năm pilot repository bị loại. Primary dùng
COCHANGE Jaccard 365 ngày, base-exclusive, bỏ merge và commit trên 100 file, follow
rename 50%; sensitivity 730 ngày và include-large được lưu riêng. Candidate build
được phép khi record còn `PROPOSED_FOR_TEAM_FREEZE` và tuyệt đối không tự gắn nhãn
confirmatory/frozen.

Sau audit Candidate G, nhóm/GVHD mới đổi decision record và nested G policy sang
`FROZEN`. Promotion verifier so semantic checksum (mọi policy/cohort field, chỉ bỏ
approval state), checksum artifact, membership, resource endpoint và future leakage
trước khi tạo `interaction_weights_frozen.json` cùng `g_freeze_report.json`.

Hai pha chạy riêng:

```text
python artifact\scripts\build_and_freeze_production_g.py --phase candidate --pilot-gate <pilot-expansion-decision.json> --check-only
python artifact\scripts\build_and_freeze_production_g.py --phase candidate --pilot-gate <pilot-expansion-decision.json>
python artifact\scripts\build_and_freeze_production_g.py --phase freeze --check-only
python artifact\scripts\build_and_freeze_production_g.py --phase freeze
```

Chi tiết nằm trong `docs/PRODUCTION_G_FREEZE_RUNBOOK.md`. Script từ chối overwrite;
thay đổi scientific field sau candidate build bắt buộc tạo protocol/output version mới.
