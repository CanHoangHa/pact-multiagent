# Plan: freeze inventory 2.999 task và production EpisodeManifest theo actual δ/ρ

Ngày: 2026-09-15. Trạng thái: kế hoạch triển khai, **chưa promote/freeze dữ liệu**.

## 1. Mục tiêu, phạm vi và quyết định đã chốt

**Goal:** chuyển candidate SWE-Smith `balanced` thành release tái lập được: inventory khóa ở 2.999 task unique, episode được chọn bằng cấu trúc H và actual δ/ρ, demand/placement/G/provenance đầy đủ, và production manifests hợp lệ với contract static allocation của `audit-v2`.

**Quyết định của người dùng:** trần 3.000 task unique là bắt buộc; dùng candidate 2.999, không dùng selection 3.090 làm production. Chốt inventory đúng 2.999 ID; không coi slot thứ 3.000 là quyền tự bổ sung task. Mọi main/sensitivity/extension của release phải lấy task từ inventory này. Release mới có thay đổi inventory cần quyết định và version mới.

**Architecture:** ba lớp riêng biệt: (1) source inventory bất biến; (2) structural episode selection theo repo/base/N và H; (3) EpisodeManifest theo topology, G, seed/order và parameter checksum. Data pipeline làm I/O; phép đo H, construction của A_i, graph lift và game math là hàm thuần; tất cả phương pháp tiêu thụ cùng manifest qua common adapter/runner/evaluator.

**Tech stack:** Python của project, PyArrow đọc parquet theo batch, canonical JSON/JSONL, YAML, pytest/hypothesis; tái sử dụng `coordination/workload/`, không triển khai lại game hoặc method.

**Spec:** `audit-v2:docs/PLAN.md` §§3.1.1, 3.4, 6.1–6.5; `audit-v2:artifact/configs/parameters.yaml`; `docs/03_IMPLEMENTATION_BLUEPRINT.md` §26. Đây là kế hoạch dữ liệu và tích hợp M0/M1/M5/M9/M11, không mở thêm baseline trong M0 và không đảo thứ tự milestone. Phần chạy method chỉ thực hiện khi các milestone phụ thuộc đã được xác minh.

**Bổ sung authoritative từ người dùng:** “Luồng xử lý dữ liệu cuối cùng cho scope static-allocation (`audit-v2`)”, cung cấp trong hội thoại ngày 2026-09-15. Áp dụng continuous **δ primary**, ρ/degree/component/Jaccard diagnostic; pin immutable Hugging Face revision; source snapshot và historical cutoff có bằng chứng; Decision P1 là declared dimensionless parameters; không nối Merge-Bench/TravisTorrent/delay pilot vào confirmatory flow. Protocol overlap phải có decision/approval record của team/GVHD trước promotion; việc người dùng chọn inventory 2.999 không được coi là đã phê duyệt mọi sampling/graph-policy đề xuất trong plan.

Không nằm trong scope: sửa merge đang diễn ra, tải dataset mới, MergeBench replay, thực thi patch/test suite, thêm import/call/coverage extractor, hiệu chỉnh parameter từ CI duration, thay baseline, chạy thí nghiệm chính hoặc commit trong lượt lập plan này.

Các lựa chọn thuật toán và tham số mới dưới đây là **đề xuất cụ thể để preregister khi triển khai**, không phải cấu hình đã tồn tại hay kết quả thí nghiệm.

## 2. Evidence snapshot và giới hạn của khảo sát

- Worktree: `feature/fetch-data`, HEAD lúc kiểm tra `e8be6e6efe7e7d858156d9b6570de4b7ad89101e`.
- Contract audit-v2: `f947d5988156dfee092d89afe2fcf550dc02b065`.
- Worktree đang có unmerged entries, gồm `artifact/configs/parameters.yaml`, `coordination/parameters.py` và các file dữ liệu/tài liệu. Không lấy YAML có conflict làm contract; không ghi đè các thay đổi này.
- GitNexus không có indexed repository trong phiên kiểm tra. Plan dùng đối chiếu source và đọc parquet trực tiếp; không tự nhận có graph/PDG certification. Sau merge phải re-anchor source trước implementation.
- Các số ở §3 là phép đếm/đo dữ liệu có sẵn, không phải experiment outcomes, power hoặc dự báo hiệu năng.

Các root dùng trong tài liệu:

```text
ORIGINAL = artifact/interaction_graph_v1/benchmark_design_v1/
           45b87c7246e848f671a390e5dfd7802eae86b6aa3dc91cca19d51169b673a4a4
REVISION = artifact/interaction_graph_v1/workload_revision_v1/
           93a41bec1c2d72e9d303277141a3973ae0775e43162fddf52924cb479ad0a458
BALANCED = REVISION/data/candidates/balanced
SAMPLING = artifact/interaction_graph_v1/benchmark_sampling
CURATED  = artifact/data/curated/swe_smith_python_instances.parquet
HISTORY  = artifact/interaction_graph_v1/git_history
```

SHA-256 file bytes đã tính lại lúc lập plan:

```text
ORIGINAL/episode_manifest.parquet
b4da3f1f96f9440289e904b55e0a7bd360b38c49671d9878168753543da567d1
BALANCED/episode_manifest.parquet
155cf9bd735ca912a117b4a03f0d07f417d85d8e596af354989582e16ff43f65
ORIGINAL/task_pool_candidate.parquet
b9103d96abfaeecdad61585472c9a15bfcf81903fbe6bf06e88b99140c9b9336
BALANCED/task_pool_candidate.parquet
57a2e1f49b6bc108853d228ee7a1579b020ebc053fcdaf4ac47c0eb6093b86ca
```

Source seams đã đọc: `data/benchmark/concurrent_swe/workload_revision/core.py` (`metrics`, `validate_episode`, `reuse_audit`); `coordination/workload/{demand,placement,manifest,routable,repository}.py`; `coordination/adapter.py`; `coordination/evaluator.py`; `analysis.py`; `interaction_graph/git_history/{schemas,extractor,cochange}.py`; `scripts/{check_setup,run_slice}.py`. Tất cả nằm dưới `artifact/pact_artifact/` trừ `artifact/scripts/`.

## 3. Chọn 2.999 thay vì 3.090: giữ được gì, đánh đổi gì?

### 3.1 Hai alternative, không phải hai stage nối tiếp

Selection gốc có 3.090 unique task. Optimizer `balanced` thay task trong một số episode để còn 2.999; không phải sau selection candidate 2.999 lại sinh ra 3.090 task.

Cả hai selection hiện hữu có 288 structural episode, 64 repo, 6.704 task memberships. Phân bố N là 4:60, 8:60, 16:60, 32:59, 64:49. Với 6 seed × 3 capacity, mỗi selection có 5.184 scenario rows. Scenario/seed/capacity không phải các task hoặc repository độc lập mới.

Phương án gốc vượt trần 3.000 đúng 90 task; phương án balanced loại 91 ID, không thêm ID ngoài original. Giảm 2,945% inventory; đáp ứng giới hạn người dùng đã chọn.

### 3.2 Tổn thất đo được của balanced

- 29/288 episode thay task: N=8 có 2; N=16 có 2; N=32 có 7; N=64 có 18.
- Cả 29 cặp thay thế đều giữ nguyên **multiset target-file footprint**; actual δ và ρ giữ nguyên. Đây mạnh hơn việc chỉ giữ nhãn LOW/MEDIUM/HIGH.
- Inverse-Simpson của task reuse giảm 2.054,85 → 1.989,01, khoảng 3,20%; max episode reuse vẫn 13.
- Mean within-repository task-set Jaccard tăng 0,24145 → 0,25153. Nghĩa là tái sử dụng tập task nhiều hơn một chút, không chứng minh mất 3,20% power hoặc effective sample size của outcome.
- Trong mô hình file-only, cùng G cố định theo repo và cùng resource-class delay, các footprint-twin giữ cấu trúc allocation tương ứng. Tuy nhiên task/test identity và tie-breaking theo ID/seed khác nhau: không tuyên bố trace hoặc kết quả từng method bit-identical.

### 3.3 Main N≤32 khác toàn bộ inventory

Nếu chỉ lọc selection cũ xuống main, cả hai còn 239 episode, 61 repo và 3.568 memberships. Original dùng 1.918 task; balanced dùng **1.893 task**. Chỉ 11 episode main đã thay. 239 × 6 × 3 = 4.302 scenario rows — đây là kích thước của thiết kế cũ sau lọc, không phải số cam kết cho release mới.

Trên toàn inventory balanced, số repo đủ task theo cardinality lần lượt là N=4:64; N=8:59; N=16:51; N=32:43; N=64:28. Có **43 repo đủ task cho cả bốn N main**, nhưng selected episodes cũ chỉ có **1 repo xuất hiện ở cả bốn N** và 119 repo×N cells main. Do đó chỉ đổi nhãn thành continuous vẫn giữ nhiều confounding repo–N của selection cũ.

**Hệ quả triển khai:** khóa inventory 2.999 nhưng chọn lại episode cho cohort repo chung theo actual δ/ρ. Task vốn chỉ xuất hiện ở N=64 trong selection cũ vẫn được phép dùng ở episode main mới nếu cùng repo/base; N=64 jobs vẫn không được bật. Số unique task thực sự xuất hiện trong main được đếm lại sau selection và có thể nhỏ hơn 2.999.

## 4. Contract của continuous design

### 4.1 Phân biệt ba đại lượng

Với episode có N task, dựng H vô hướng, không self-edge: task i–j có cạnh khi target-file sets giao nhau.

```text
m = số task có degree_H > 0
q = số cạnh H không hướng, mỗi cạnh đếm một lần
actual_delta = m / N
rho = 2q / (N(N−1))
```

`actual_delta` là tỷ lệ task tham gia overlap; `rho` là pair-edge density. Cả hai nằm trên lưới hữu hạn phụ thuộc N; “continuous analysis” nghĩa là dùng giá trị số thực đo được, không ép thành ba category tuyệt đối. δ=1 vẫn có thể là các cặp rời nhau hoặc clique; ρ phân biệt hai trường hợp đó.

`interaction_density` hiện có trong common evaluator lại là tỷ lệ task pairs có interaction weight dương từ **G**. Giữ nguyên ý nghĩa legacy này; thêm `actual_delta` và `rho`, không ghi đè nó bằng H density. Theo flow người dùng chốt, RQ4 dùng **`actual_delta` làm primary continuous overlap covariate**; ρ/Jaccard/degree/component là diagnostic phụ. Nếu phân tích robustness với ρ, đăng ký riêng trước outcome và không thay primary δ sau khi thấy saturation hoặc kết quả. G density là diagnostic có tên rõ ràng.

### 4.2 Cohort, support và điều kiện mở rộng

- Main N=[4,8,16,32], W=2; worker multipliers=[0.5,1,2]. Không giữ quotas LOW/MEDIUM/HIGH.
- Giữ contract §6.5: bắt đầu 20 repo × 6 seed; reserve nested cohort 40 repo và tối đa 12 seed. Chọn cohort một lần bằng hash ổn định trong các repo có đủ task hợp lệ cho cả bốn N; không dựa vào method outcome hoặc G score.
- 43 repo chỉ là **khả năng theo số lượng** trước khi kiểm tra full metadata. Nếu sau kiểm tra không đủ 40, báo reserve thiếu; không lấy task ngoài inventory. Nếu không đủ 20 cho common-N cohort, dừng promotion và đưa ra amendment về estimand/partial support, không tự đổi cohort rule.
- Dải δ/ρ có thể hẹp hoặc suy biến trong một repo×N. Vẫn giữ repo đó, báo `density_support_status`; không âm thầm chỉ lấy repo có spread tốt. Không hứa tạo được toàn [0,1] hay ba mức khác nhau ở mọi cell.
- Chọn tối đa 3 representative structural episode/cell bằng thuật toán §5, ưu tiên coverage δ rồi mới ρ, không gọi chúng là low/medium/high. Cell ít điểm phân biệt hơn thì lấy ít hơn, ghi số thực tế; không clone seed để giả tăng structural coverage.
- Với đúng 3 episode/cell, 20 repo cho tối đa 240 structural episode và 4.320 primary manifests ở 6 seed × 3 capacity. 40 repo cho tối đa 480 episode/8.640 manifests; 40 repo × 12 seed cho tối đa 17.280. Đây là phép tính quy mô thiết kế, không phải runtime dự báo; chưa nhân method, gamma sweep hoặc sensitivity.
- Reserve 40 repo chọn trước pilot. Pilot làm mù trên ít nhất 5 repo của cohort định trước; không loại/chọn repo theo performance. Định danh pilot riêng và không nhập nhằng với production results.
- Mở rộng 20→40 một lần nếu conservative blinded power estimate cho hiệu ứng 10% <0,80; mở 6→12 theo Monte Carlo error >20% between-repo variation; xử lý variance interval rộng >2 lần theo §6.5. Không suy power từ inverse-Simpson hoặc CI duration. Báo decision trước unblinding.

### 4.3 Giữ nguyên ranh giới khoa học

H dùng selection; G dùng exposure/cost. Không chọn episode dựa vào kết quả allocation hoặc hiệu quả PACT; không lọc bỏ G=0 để làm method có vẻ tốt. Dùng Git co-change giảm sự trùng lặp định nghĩa H/G, **không chứng minh density độc lập thống kê hoặc tác động nhân quả**. Generalization vẫn giới hạn ở repository/task population được khóa.

## 5. Thuật toán chọn episode: deterministic, bounded, không threshold chung

Config mới đề xuất: `artifact/configs/datasets/continuous_swe_v1.yaml`; không sửa optimizer/config v1 cũ để viết lại lịch sử.

1. Input là inventory đã validate; group theo `(repository_id, full_base_revision)`. Không trộn base. Sort task IDs trước mọi thao tác.
2. Construction seed=20260915, namespace=`pact.continuous-swe.v1`; dùng SHA-256 với encoding được đặc tả, không dùng Python `hash()` hoặc wall-clock để dừng search.
3. Mỗi eligible repo×N: sinh 256 proposals uniform subsets không hoàn lại trong một subset. Các proposal có thể trùng nhau rồi được deduplicate. Bổ sung witness cũ từ original/balanced và candidate pool đã lưu **chỉ khi mọi ID thuộc inventory 2.999**, cùng repo/base và metric được recompute. Số witness nhập thực tế và source hashes phải vào report; con số 8.769 của optimizer là metadata tham chiếu, không là số mặc định được nhận.
4. Mở rộng support bằng bốn search tracks min/max δ và min/max ρ. Mỗi track bắt đầu từ witness cực trị tương ứng; chạy đúng 256 one-task swap proposals theo PRNG/namespace đã khóa. Chỉ nhận cải thiện mục tiêu, tie-break bằng canonical task-set hash; lưu các proposals hợp lệ vào pool. Không dùng điều kiện LOW/MEDIUM/HIGH, không dùng G hoặc outcome.
5. Deduplicate task-set keys; tính lại m,q,δ,ρ và diagnostics H. Group thêm footprint-multiset key để không tiêu quota cho hai bài toán file-only giống nhau. Trong nhóm chọn canonical minimum hash, lưu aliases/provenance, không xóa task khỏi inventory.
6. Normalize hai tọa độ bằng min/max **quan sát được trong pool của chính repo×N**; chiều không có range nhận 0. Raw δ/ρ không thay đổi. Representative đầu là canonical minimum `(actual_delta, rho, taskset_hash)`; tiếp theo tối đa hai điểm farthest-first: tối đa hóa khoảng cách δ nhỏ nhất tới tập đã chọn, nếu hòa mới tối đa hóa khoảng cách ρ nhỏ nhất, rồi canonical hash. Dùng rational từ m,q,N để so sánh ổn định. Đây là δ-first coverage, không cho spread của ρ đánh đổi spread δ; khi δ bão hòa, ρ vẫn mô tả được phần cấu trúc còn khác nhau.
7. Không chọn thêm điểm cùng `(m,q)` chỉ để đủ 3. Vẫn xuất topology diagnostics của mọi candidate để biết cùng δ/ρ có nhiều cấu trúc. Ví dụ này là bounded space-filling theo pool quan sát, **không** uniform sample từ toàn bộ tổ hợp hoặc chứng nhận global extrema.
8. Lưu selection ledger cho tất cả proposals/candidates: origin, parent/swap, seed, metric, admissibility, dedup key, selection reason. Task reuse được audit lại theo repo/N, không tái sử dụng số reuse của 288 episode cũ làm số release mới.

Guardrails: candidate selection chỉ đọc inventory/H/policy; không có method-result input. Thay policy hoặc search bound => design ID mới. Giữ selection cũ 239 main episode như reference audit; nếu chạy sensitivity về legacy sampling phải có run group riêng, nằm trong cùng inventory và không gộp vào main estimand.

## 6. EpisodeManifest hoàn chỉnh phải chứa gì?

### 6.1 D_i và task provenance

- Pin nguồn SWE-Smith bằng dataset ID/URL và **immutable Hugging Face Git revision**; không chỉ source_version tùy ý, timestamp tải hay tên image. Lock phải chứa download/acquisition time, raw hoặc normalized artifact byte checksum, schema, row count và error/missing-data report. Trace normalized/curated record về đúng snapshot này. Không suy HF revision từ repository base commit vì đó là hai namespace khác nhau.
- Tái sử dụng raw/normalized/curated artifacts đã có sau verify, không mặc định chạy lại fetch. Nếu provenance không còn đủ, chặn source lock và điều tra local download metadata/cache trước; recovery qua mạng hoặc dataset revision mới là scope/version decision, không âm thầm nhận “latest”. Raw bytes bất biến; logic normalize/curate sửa thì output version mới.
- Join `BALANCED/task_pool_candidate.parquet` với `SAMPLING/task_overlap_nodes.parquet`, `selected_repositories.parquet` và CURATED. Task-pool parquet chỉ có identity/base, không đủ để build D_i.
- Một task ID ánh xạ đúng một repo/full base/source record. Không silent many-to-many join. Full revision 40 hex phải resolve đúng commit và cùng frozen repo mapping; short SHA hoặc tên image không thay thế revision.
- Snapshot gate phải chứng minh source tree hydrate/checkout được ở full base. Dùng read-only Git object/tree inspection hoặc detached materialization riêng; không checkout/reset cache/worktree đang dùng. Tree identity và checksum inventory file/source evidence được lưu; task lỗi không được gán commit thay thế. Unknown/null giữ nguyên và đi qua eligibility rule, không biến thành valid mặc định.
- `TaskDemand(granularity="file", repo_resources=sorted_unique_target_files, required_tests=sorted_unique_test_ids)`.
- `required_tests` lấy full benchmark-required metadata từ FAIL_TO_PASS ∪ PASS_TO_PASS, giữ hai nhóm gốc trong provenance. Không thay bằng `test_files`, không bỏ test IDs chỉ vì static runner không thực thi test.
- Tất cả 3.090 source tasks có nonempty target files và ít nhất một test ID theo metadata đã đọc; vẫn cần gate kiểm tra completeness/joins của 2.999. Có metadata không chứng minh patch replay hoặc test pass.
- Path policy: POSIX relative, giữ case, chống absolute/traversal/control characters/resource-codec collision; không tự lower-case vì Windows. Xác minh file tại base hoặc bằng patch metadata cho added/deleted/renamed path. Không drop path mới vì chưa có trong base.
- Không dùng bộ lọc commit-footprint smoke (`.py/.pyi`, bỏ tests, 2–8 files) của `workload/repository.py` cho SWE-Smith; nó làm thay đổi demand gốc.
- Thiếu metadata thiết yếu => reject input và chặn release; không tự thay task bằng task thứ 3.000. Record task/source row/patch/test-list checksums và nguyên nhân reject có thể điều tra.

### 6.2 A_i, capacity và equivalence

- Tái sử dụng `ReplicaTopology`, `CandidateGeneration`, `generate_candidates`; A_i là exhaustive Cartesian product workspace×shared validation worker, enumerate lexicographic.
- `C = ceil(multiplier × N)`. Mỗi action đặt toàn bộ repo resources của một task vào cùng workspace và đúng một worker. Worker không có co-change edge.
- Main W=2: số candidate/task ở N=4 lần lượt 4/8/16; N=8:8/16/32; N=16:16/32/64; N=32:32/64/128. W=4 sensitivity tối đa 256 với N≤32. Không bật N=64 vượt enumeration guard.
- Manifest phải chứa toàn bộ A_i theo compact placement format và generator/version/topology. Validator kiểm tra exact set, không chỉ bounds: thiếu candidate, duplicate, sai thứ tự/worker hoặc sai generator đều bị reject.
- Kiểm tra `pi_i(a)=D_i` cho mọi action; external/materialized candidates đi qua `TaskEntry.from_materialized` và được so với frozen demand. T_i không đổi giữa placements.

### 6.3 H, G và evidence provenance

- H recompute trực tiếp từ frozen demand footprints; lưu audit edge records gồm task IDs, shared-file list/count, target count hai phía, Jaccard, repo và source checksum. Manifest có thể tham chiếu immutable H edge file bằng digest; giữ m,q,δ,ρ, components/degrees/isolation và policy version. Đối chiếu persisted H edges nhưng không tin stored metrics thay cho oracle.
- Đề xuất primary G: off-diagonal `cochange_jaccard` với weight 1, direct-file collision weight **1 được khai báo tường minh**, không dựa vào default ẩn. Sensitivity bắt buộc: collision weight 0, giữ nguyên H/tasks/placements; ghi riêng graph view. Đây là operationalization đề xuất của §6.1: co-change component cộng secondary overlap component; phải preregister/giải thích weight, không fit theo outcome.
- Không thêm task-overlap edges lần thứ hai vào off-diagonal G. Không có co-change pair có nghĩa zero **chỉ sau khi chứng minh shard extraction đầy đủ**; thiếu/corrupt evidence không được coi là zero.
- Dùng fixed per-repository co-change Jaccard từ ordinary/merge counts và union count đã lưu. Không normalize bằng max trên file universe của từng episode như smoke builder; việc đổi episode không được đổi weight của cùng cặp file.
- Evidence cutoff là ancestors reachable từ pinned base, dùng extractor policy/version chính xác (bao gồm merge/rename handling); không lấy lịch sử sau base, generated patch hoặc arbitrary current HEAD. Source file paths máy-local chỉ là locator, không là scientific identity.
- Khai báo cutoff timestamp và ancestry boundary; giữ supporting commit IDs/timestamps hoặc immutable evidence index đủ truy ngược từng aggregate edge. Tách demand evidence (benchmark task/patch ở pinned base) khỏi historical co-change evidence; không bê quy tắc skip-window của commit-footprint smoke sang SWE-Smith. Historical commit vi phạm cutoff phải reject, không chỉ warning. Nếu aggregate hiện có thiếu timestamp/commit linkage, bổ sung từ local pinned Git log bằng pipeline version mới; không tự tạo timestamp từ thời gian file parquet.
- Mỗi evidence record/immutable reference cần source/target resource IDs, evidence type, observed counts/normalization, timestamp range/cutoff, checksum và confidence semantics đã khai báo. Nếu không có confidence được hiệu chuẩn, ghi unknown/null và trạng thái observed evidence theo policy; không gán 1.0 rồi diễn giải là xác suất đúng. Không được promote nếu protocol yêu cầu trường bắt buộc mà linkage chưa phục hồi.
- HISTORY có 64 manifest rows COMPLETE, nhưng reused shards có thể ghi `commits_scanned=0` trong khi có pair evidence. Không dùng tổng counter này như census toàn history. Validate từng shard/base/population hash/counters; provenance không đủ để chứng minh cutoff thì phục hồi metadata hoặc re-extract local pinned history trước freeze.
- Stream shards theo selected file union; không load toàn bộ co-change dataset vào RAM. Báo covered/unseen files, pair counts/weights và zero-evidence cases. Source separation không xóa hoàn toàn correlation H/G.
- Manifest chứa sparse abstract interaction đủ để chạy offline, collision policy, graph-content hash; provenance bundle chứa extraction manifest, source/shard checksums, normalization/cutoff/generator version. Không chỉ ghi string “git-history”.

### 6.4 Routability: tính đúng, không nhầm thành density

- Dùng pairwise envelopes đúng contract; lưu/recompute `x_min`, `x_max`, share, pair_count, routable_pairs, constant_pairs — current validator mới kiểm tra share nên cần bổ sung strict production validation.
- Uniform W≥2: share=1 khi X_max>0, ngược lại 0. W=1: share=0. Vì vậy không dùng share để chia low/medium/high, không đặt quota routability thay quota density.
- Giữ zero-interaction cases làm negative controls và báo số lượng. Jointly achievable minimum, nếu tính, là diagnostic riêng với solver/status, không thay `x_min` pairwise.
- Fast path cần thiết cho quy mô release: tính `B_ij = h_abs(D_i,D_j)` một lần; X_max=sum B_ij, X_min=0 với W≥2, bằng X_max với W=1. Chỉ áp dụng sau khi kiểm tra A_i là full uniform product; giữ exhaustive fallback cho candidate sets khác.
- Kiểm thử equivalence với exhaustive trên tiny/random cases, gồm trọng số gần tolerance `1e-12`; giữ semantics pair counters và float comparison. Không sửa toán học để đạt performance; cache theo demand/G/topology content hash, không chỉ episode ID.

### 6.5 parameters.yaml: binding byte-exact, không dùng nhánh conflict

Audit-v2 hiện khai báo affine delay: repository `(alpha=1,beta=0)`, validation worker `(2,1)`; gamma primary=1, sweep=[0.25,1,4]; charged classes repository_resource/validation_worker, excluded symbol/test; W primary=2, sensitivity=[1,4], multiplier=[0.5,1,2]. Đây là **declared parameters, không phải calibrated parameters**.

- Hoàn tất merge YAML/loader và đối chiếu các giá trị trên trước khi hash. Sai khác có chủ ý cần decision record; không tự nhập q(k/C) từ pilot CI vào static model.
- Freeze UTF-8/LF bytes; lưu SHA-256 chính file vào mọi manifest. Hash lại sau checkout/package để phát hiện CRLF hoặc chỉnh comment. Chốt `.gitattributes` trước bước này.
- Capacity chỉ đổi số worker, không đổi alpha/beta/gamma. Loader/config gate phải validate policy YAML với topology; không chỉ kiểm tra checksum tồn tại.
- Gamma sweep dùng cùng manifest binding tới file có grid; effective parameters checksum/gamma nằm trong run identity. Không tạo lại task selection/manifests chỉ vì sweep gamma.
- Graph weights/generator/search config được hash riêng trong policy lock và manifest provenance, không giả gọi YAML delay checksum là checksum của cả graph policy.

### 6.6 Schema, identity và writer

Giữ `EpisodeManifest` schema 1.1.0 nếu top-level fields/semantics không đổi; bổ sung versioned `notes.production_contract = "pact.swe-production/v1"` và strict validator. Nếu implementation cần đổi top-level semantics thì bump schema và migration test, không lén đổi 1.1.0.

Production notes tối thiểu: evidence_class, release_id, structural_episode_id, input_lock_checksum, selection_policy_checksum, inventory_checksum, source_episode_refs, task provenance refs/hashes, H counts/metrics/digest, G view/content/provenance checksums, seed_slot, capacity multiplier và schema versions. `interaction_provenance` trỏ content-addressed evidence trong bundle. Các core fields đã có: repo/full revision, demands/candidates, interaction, topology/generator, seed/order, routable report, parameter-file checksum.

- Structural ID hash(repo, full base, sorted task IDs); manifest episode ID phân biệt structural ID + W/C + graph view + seed_slot + release/policy/parameter identities. Không tái sử dụng scenario IDs của selection cũ.
- Construction seed khác execution seed. Freeze 6 primary seed slots; reserve 6 slot bổ sung bằng SHA-256 namespace/slot với integer conversion được đặc tả. Ghi actual seed values trong lock, không chỉ seed count. Cùng structural episode/slot phải có cùng activation order ở mọi capacity/method; thứ tự là permutation xác định và được lưu, không chỉ mô tả PRNG.
- Canonical JSON là `EpisodeManifest.serialize()` UTF-8/LF, finite numbers, sorted stable arrays; production writer dùng bytes, exclusive/no-overwrite và atomic publication, tránh `to_path()` text newline conversion và overwrite ngầm trên Windows.
- Không có hash cycle: input lock hash chỉ input/policy; release ID từ lock+frozen selection/cohort decision; manifest không chứa checksum của chính nó; external index hash các manifest bytes; final release lock hash index/artifacts. Metadata thời gian/máy chạy tách khỏi scientific content IDs.

## 7. Các task triển khai và acceptance gates

Tất cả path `production/`, `freeze_swe.py`, `production_validation.py`, config và tests dưới đây là **file mới đề xuất**. Không có CLI mới nào được coi là đã tồn tại. Root package của data modules là `artifact/pact_artifact/data/benchmark/concurrent_swe/`.

### P0 — Re-anchor contract và đóng protocol ambiguity

- [ ] Sau khi owner hoàn tất merge, kiểm tra unmerged paths bằng `git diff --name-only --diff-filter=U`; không tự giải quyết conflict trong task này.
- [ ] Đọc lại YAML, loader, PLAN/HANDOFF/blueprint và source seams; cập nhật evidence hashes nếu khác snapshot.
- [ ] Thêm `continuous_swe_v1.yaml` chứa inventory bound, cohort/seeds/search, density definitions, graph policy và capacity binding; đồng bộ `docs/02_EXPERIMENT_PLAN.md`/PLAN sau merge để không còn primary tier quotas hoặc density field mơ hồ.
- [ ] Record user decision 2.999/<3.001, statistical estimand, graph weights và seed rule; thay `PROTOCOL_AMBIGUOUS` bằng protocol version có nội dung cụ thể trong **release mới**, không sửa report lịch sử.
- [ ] Gate: zero relevant unresolved conflicts; config schema rejects tier quotas, N64-main, cap>3000, undeclared graph weights hoặc calibration claim không có evidence.

### P1 — Freeze source inventory, chưa freeze episode selection

- [ ] Thêm `production/inventory.py`: `load_inventory(...)`, `validate_inventory(...)`, `build_input_lock(...)`; read parquet qua `ParquetFile.iter_batches` vì full nested conversion từng lỗi trong khảo sát.
- [ ] Pin/verify immutable HF revision và raw→normalized→curated provenance; join 2.999 IDs, normalize D_i/test metadata, resolve repo/base/snapshot, verify source checksums; xuất task inventory full metadata và reject report.
- [ ] Lưu original/balanced mapping 29 replacements/91 removed làm evidence; không lấy task từ original làm production fallback.
- [ ] Tests mới `artifact/tests/test_production_inventory.py`: exact 2.999 census, cap3000, missing HF revision, raw checksum mismatch, duplicate/conflicting ID, short SHA, mixed bases, unhydratable snapshot, thiếu tests, invalid paths/codec, added-file evidence, malformed nested parquet fixture.
- [ ] Gate: union ID chính xác bằng balanced inventory, metadata hợp lệ cho mọi ID, immutable input lock tái tạo được. Nếu một ID không hợp lệ, release giữ BLOCKED_INPUT; không giảm inventory rồi vẫn gọi nó “frozen 2.999”.

### P2 — Build H và continuous selection ledger

- [ ] Thêm `production/structure.py` với pure `measure_overlap(demands)`; `production/selection.py` với `generate_candidates`, `select_representatives`, `select_nested_cohorts` theo §5.
- [ ] Chọn nested20/40 cohort theo inventory eligibility, giữ full support audit của tất cả 64 repo. Xuất observed candidate ranges, selected metrics, missing/degenerate cells và reuse audit.
- [ ] Tests mới `artifact/tests/test_continuous_selection.py`: disjoint H; one pair; all-overlap; cùng δ khác ρ; same footprint khác task ID; support suy biến; reorder input không đổi output; bounded search; không ID ngoài allowlist; cohort nesting; counts không lẫn capacity/seed.
- [ ] Gate: H oracle agrees counts/edges; every selected episode một repo/base, N đúng; selection không đọc G/outcomes; 20-repo main eligibility và reserve availability được báo đúng, không auto-expansion.

### P3 — Freeze G evidence và normalization

- [ ] Thêm `production/interaction.py`: `build_repository_graph(...)`, `project_episode_graph(...)`, provenance inventory; reuse schemas/counts của git_history, không copy smoke normalization.
- [ ] Validate base cutoff/extraction policy/shard integrity; giải thích reused counters; build primary + no-overlap graph views từ cùng co-change evidence.
- [ ] Tests mới `artifact/tests/test_production_interaction.py`: symmetric/nonnegative finite weights, Jaccard denominator/count consistency, fixed-pair weight qua hai episode, no future commits, missing shard != zero, zero-evidence negative control, collision removal không đổi H.
- [ ] Gate: graph/provenance hashes reproducible offline; mọi claimed source có evidence; không có import/call/coverage claims.

### P4 — Production contract, exporter và scalable routability

- [ ] Thêm `coordination/workload/production_validation.py` cho pure checks; IO/checksum/evidence lookup ở release layer. Thêm `production/manifests.py` dùng `build_manifest(...)`, không reimplement D_i/A_i hoặc graph lift.
- [ ] Strictly validate full A_i, H metrics, toàn bộ routable report, finite values, allowed N/W/C, checksum/policy binding và production notes.
- [ ] Bổ sung exact uniform fast path trong `coordination/workload/routable.py` hoặc equivalent pure helper có fallback; kiểm chứng trước khi dùng full release.
- [ ] Hook production validation vào common `coordination/adapter.py`; `check_setup.py`/`run_slice.py` có release-aware preflight để kiểm tra evidence package, không chỉ tin notes. Smoke vẫn explicit `builder_smoke` và không được đưa vào production manifest list.
- [ ] Tests mới `artifact/tests/coordination/test_production_manifest.py`: roundtrip; all main topology bounds; same demand across every placement; missing/duplicate candidate; forged delta/rho/x_min/x_max/counter; wrong YAML; forged G/hash; LF/CRLF byte mismatch; no-overwrite; tiny exhaustive-vs-fast routability, W1/W2/W4/zero/tolerance.
- [ ] Gate: một small fixture production-contract bundle load được qua adapter/preflight; tests không biến fixture thành empirical result. Benchmark builder/validator ở N32/max128 actions; record resource use, không dùng wall-clock làm modeled outcome.

### P5 — Đưa actual δ/ρ qua JSONL → evaluator → analysis

- [ ] `coordination/evaluator.py`: thêm structural/release/seed_slot identity, `actual_delta`, `rho`, H counts và G-view metadata vào versioned output. Giữ `interaction_density` là G density; không đổi nghĩa silently.
- [ ] Giữ JSONL là canonical raw artifact: run identity bind manifest/YAML/effective params; evaluator lấy covariates từ manifest đã validate được trace tham chiếu, không từ values method tự báo. Export bảng episode-level, không aggregate-only.
- [ ] `analysis.py`: pre-specify RQ4 density=`actual_delta`; ρ là diagnostic/secondary robustness specification được đăng ký riêng. Không nhét δ,ρ,average_degree và G density tương quan cao vào một model rồi chọn p-value. Giữ method:capacity và repo grouping như protocol; saturation δ được báo là hạn chế support, không là lý do hậu kiểm đổi primary metric.
- [ ] Preserve paired comparisons cùng manifest/seed; primary estimand equal weight theo repo. Bootstrap repo giữ toàn bộ các episode/seed/capacity/method bên trong; không bootstrap task memberships như independent samples. Báo missing statuses, non-convergence/timeout, không impute/drop âm thầm.
- [ ] Tests mở rộng `artifact/tests/coordination/test_analysis.py` và test evaluator tương ứng: H≠G density fixture, forged manifest binding, legacy smoke compatibility, capacity/seed không tạo structural ID mới, zero baseline cost, paired/repo weighting, schema migration.
- [ ] Gate: synthetic trace → evaluator → statistics fixture khớp oracle; không có real-agent throughput/latency/patch-correctness headline.

### P6 — Blinded pilot decision và freeze production selection

- [ ] Chỉ khi M0–M9 dependencies cần thiết pass: lập pilot list riêng, ít nhất 5 repo đã định trước, cùng manifest/budget/method contract. Việc chạy pilot là bước implementation sau plan, không được coi đã thực hiện.
- [ ] Freeze blinded-variance procedure trước pilot; chỉ áp dụng expansions §4.2 một lần. Lưu inputs, blinding procedure, conservative estimate, decision20/40 và6/12 trước khi xem ranking.
- [ ] Không sửa G weights, parameter YAML, density search hoặc task inventory bằng pilot performance. Nếu correctness fix bắt buộc đổi contract: version mới, invalidate affected pilot identities và đánh giá lại preregistration, không lặng lẽ refreeze.
- [ ] Gate: cohort/seed decision cùng analysis spec được khóa; claim power chỉ khi có calculation đúng unit. Thiếu pilot variance không cản đóng source inventory nhưng **cản tuyên bố final confirmatory selection đã freeze**.

### P7 — Package, release lock và go/no-go

- [ ] Thêm `production/release.py` và CLI `artifact/scripts/freeze_swe.py` với subcommands được đề xuất ở §8. Build vào staging directory riêng, không sửa balanced/original artifacts.
- [ ] Xuất release structure §8, exact manifest census, subgroup lists và checksums. `main` chỉ W2/main G/N≤32; graph-no-overlap, W1/W4 và gamma runs có explicit sensitivity labels. Không auto-enable N64.
- [ ] Kiểm tra mọi group của release đều có task ID subset của frozen2.999; count distinct toàn release <=3000. Legacy reference artifacts không lẫn production allowlist.
- [ ] Mỗi manifest list không duplicate, shards disjoint và union exhaustive, phân shard để paired methods cùng input; solver availability/status là execution gate riêng, không giả timeout thành dữ liệu thiếu.
- [ ] Unpack bundle vào path khác, verify offline toàn source/evidence/index/manifest hashes, rebuild scientific artifacts hai lần byte-identical với pinned toolchain. Tách timestamps/logs khỏi canonical outputs; parquet semantic hash được phân biệt với byte hash.
- [ ] Chỉ sau mọi gate: atomic publish immutable release, `source_inventory_frozen=true`, `final_task_pool_frozen=true`, `production_manifests_frozen=true` trong **release lock mới**, kèm exact allowed/used IDs/counts và `evidence_class=confirmatory`.
- [ ] `promoted=false`/`builder_smoke` lịch sử giữ nguyên. Không promote bằng thao tác sửa boolean trong optimizer report. Nếu gate fail, có failure report và staging chưa được publish; không overwrite release cũ.

## 8. Artifact layout, CLI dự kiến và kiểm chứng

Layout release mới đề xuất (không tạo trong lượt lập plan):

```text
artifact/data/manifests/releases/<release_id>/
  input_lock.json                 # hashes của input files, policy, toolchain/source
  policy.yaml                     # continuous selection, graph, cohort, seed definitions
  parameters.yaml                 # exact frozen parameter bytes
  inventory/tasks.parquet         # đủ 2.999 tasks + demands + source metadata
  inventory/task_ids.json         # allowlist canonical
  evidence/                      # source rows/patch refs, H/G provenance + hashes
  selection/candidates.parquet
  selection/episodes.parquet      # structural episodes, actual m/q/delta/rho
  selection/ledger.jsonl
  selection/cohort_seed_decision.json
  manifests/main/*.json
  manifests/sensitivity/*.json
  indexes/main.txt
  indexes/sensitivity-*.txt
  indexes/manifests.jsonl          # IDs, paths, byte hashes, grouping metadata
  reports/{inventory,support,reuse,d1,provenance,validation}.json
  release_lock.json               # output index/artifact checksums; final statuses
```

Large evidence có thể ở content-addressed external artifact package có location/access/license/retrieval instructions và checksum registry; không coi `.gitignore` là preservation. Bundle chạy offline phải chứa manifest + G + parameters + index và cần phân biệt phần sufficient-to-run với archive sufficient-to-rebuild. Publish/upload external storage là hành động riêng cần scope rõ, không tự thực hiện trong task lập plan.

CLI mới đề xuất, triển khai theo các stage tương ứng, chạy từ workspace root:

```powershell
python artifact/scripts/freeze_swe.py inventory --config artifact/configs/datasets/continuous_swe_v1.yaml
python artifact/scripts/freeze_swe.py select --input-lock <input-lock-path>
python artifact/scripts/freeze_swe.py graph --input-lock <input-lock-path>
python artifact/scripts/freeze_swe.py build --input-lock <input-lock-path> --decision <cohort-seed-decision-path>
python artifact/scripts/freeze_swe.py verify --release <staged-release-path> --offline
python artifact/scripts/freeze_swe.py publish --release <staged-release-path>
```

`<...>` là path runtime do stage trước trả về, không phải file đã có. `publish` chỉ local atomic promotion sau gates; không đồng nghĩa upload. Lệnh hiện có dùng sau exporter/preflight integration:

```powershell
python artifact/scripts/check_setup.py --manifest-list <main-list-path> --parameters <frozen-yaml-path> --require-solver
python -m pytest artifact/tests/test_production_inventory.py artifact/tests/test_continuous_selection.py artifact/tests/test_production_interaction.py artifact/tests/coordination/test_production_manifest.py
make test
git diff --check
```

Các test files mới chưa tồn tại tại thời điểm lập plan. Before commit: chạy `make test` và `git diff --check` theo AGENTS; tách dependency/solver/environment failure khỏi data-validation failure. Không chạy experiment commands chỉ để chứng minh plan đã xong.

## 9. Definition of done và điểm dừng hợp lệ

**Inventory freeze hoàn tất** khi đúng 2.999 ID có D_i/provenance/full base hợp lệ, immutable input lock và source archive/retrieval được xác minh. **Production freeze hoàn tất** khi thêm deterministic selection/cohort decision, G, A_i, seed/order, YAML binding, strict validation, evaluator compatibility, release index và offline reproduction đều pass. Hai mốc không được nhập làm một.

Release phải báo tối thiểu: allowed2999/used_main/used_all, repo cohort/reserve, structural episode count theo N, scenario count theo group/seed/capacity, observed δ/ρ support, H/G-zero counts, reuse/concentration, all provenance/checksums, gate statuses. Không gọi inventory size là sample size của inferential analysis.

Các blocker phải xử lý trước promotion: input/hash drift, unresolved parameter contract, missing task metadata, không chứng minh được G cutoff, không đủ common-N cohort, chưa chốt blinded repetitions, forged/invalid A_i, schema/evaluator density mismatch, package không tái lập. Cách xử lý không được là thêm task ngoài inventory, đổi H definition theo N, nới equivalence, tune G theo outcome hoặc sửa cờ frozen bằng tay.

**Kết luận:** 2.999 là lựa chọn phù hợp với trần bắt buộc và bảo toàn footprint/δ/ρ của selection đã tối ưu. Phần thiếu chủ yếu là protocol/selection mới và bộ chuyển đổi–kiểm chứng–đóng gói production, không phải tự động thiếu 91 task phải fetch lại. Tuy nhiên đủ inventory không tự chứng minh đủ density support, graph provenance hay statistical power; các gate trên mới quyết định release có thể freeze hay không.
