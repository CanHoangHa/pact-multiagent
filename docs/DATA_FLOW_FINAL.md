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

Nguồn quyết định của scope mới là `docs/PLAN.md`, đặc biệt Decision D1 về bundle
model và Decision P1 về parameter freeze. Proposal cũ được giữ làm provenance,
không được dùng để ghi đè quyết định đã chốt trong scope mới.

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

Theo scope mới, `N <= 32` là phạm vi chính. `N = 64` chỉ là scaling extension,
không được làm chậm hoặc thay đổi thí nghiệm chính.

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
được chọn lại repository sau khi xem overlap chỉ để cứu một vùng LOW/MEDIUM/HIGH,
vì như vậy có thể làm overlap bị confound với repository size.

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
cấu trúc overlap.

Không dùng một bộ ngưỡng LOW/MEDIUM/HIGH tuyệt đối cho mọi `N`. Kết quả audit cho
thấy `delta` tăng và bão hòa khi `N` lớn; do đó episode construction phải dùng
target/coverage phụ thuộc `N`, còn phân tích chính giữ `delta` liên tục.

### Bước 6 — Chọn và đóng băng episode workload

Episode builder lấy task từ population hợp lệ và tìm các episode phủ miền
`delta` khả thi của từng repository và từng `N`. Mục tiêu là coverage có kiểm
soát, không phải ép dữ liệu đạt những threshold không khả thi.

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

Để tránh future leakage và circularity:

- mọi historical evidence phải xảy ra trước cutoff của task/episode;
- demand/footprint window và historical co-change window phải tách theo protocol;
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
3. protocol overlap được team/GVHD phê duyệt: continuous `delta`, N-conditioned
   coverage, không dùng global LOW/MEDIUM/HIGH;
4. final episode set cho các `N` chính;
5. production G gắn đúng với các episode cuối, chỉ chứa evidence đã xác nhận;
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
- yêu cầu mỗi episode có ít nhất một G edge ngoài đường chéo với provenance độc lập;
  same-file collision mặc định không đủ để biến episode thành confirmatory;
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
được team/GVHD phê duyệt; cho tới khi có G specification hợp lệ, pipeline phải FAIL
thay vì tự biến co-change hoặc H thành confirmatory edge weights.
