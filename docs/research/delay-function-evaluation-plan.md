# Kế hoạch đánh giá hàm trễ d(k) và audit TravisTorrent cho PACT

## 1. Kết luận và phạm vi

Có thể chuẩn bị dữ liệu TravisTorrent, hiệu chuẩn thời gian phục vụ CI, xây dựng mô phỏng và đánh giá các dạng hàm trễ trong khi Merge-Bench tiếp tục thu thập, enrich và replay. Các công việc này không có phụ thuộc bắt buộc vào tập hunk cuối cùng. Đo thời gian thực trên cùng máy đang replay là trường hợp khác: tải nền có thể làm thay đổi chính đại lượng cần đo. Pilot thời gian thực cần máy riêng hoặc một cửa sổ tài nguyên được kiểm soát.

TravisTorrent trong checkout hiện tại chưa đủ điều kiện chạy calibration thực nghiệm. Metadata ghi nhận một lần xử lý và chuẩn hóa trước đây, nhưng raw CSV và ba bảng normalized không tồn tại tại các đường dẫn manifest. Code cũng có các khoảng trống về ngữ nghĩa duration, định danh job, eligibility, timestamp và kiểm tra consistency. Kết luận này không đồng nghĩa toàn bộ dump gốc bị lỗi; chưa có payload để đo tỷ lệ lỗi thực tế.

Mục tiêu nghiên cứu là xác định phạm vi mà một hàm trễ không âm, không giảm, dùng chung cho người sử dụng cùng resource, có thể xấp xỉ chi phí CI đủ chính xác để PACT định giá và lựa chọn resource. Dạng affine là ứng viên cần kiểm định, không phải kết quả được giả định trước. Kế hoạch bao gồm kiểm định dữ liệu, dự đoán độ trễ, sai số marginal toll, tính đầy đủ của biến tải và khả năng chuyển sang workload đích.

Phạm vi đầu tiên là resource CI/build/test. Chi phí Git replay, giải quyết conflict, sửa code, gọi LLM và dựng interaction graph không được coi là CI delay. Báo cáo là kế hoạch và audit, không có hệ số fitted hoặc kết quả performance mới. Kiểm tra checkout và phép thử synthetic được thực hiện ngày 2026-09-10; các số đếm dataset được ghi rõ là từ metadata ngày 2026-09-01.[^1][^2][^3]

## 2. Câu hỏi nghiên cứu và đại lượng đích

### 2.1. Định nghĩa resource, tải và thời gian

Proposal định nghĩa resource r thuộc các nhóm file, symbol, test, CI worker và tool; k là số agent có r trong bundle. Chỉ số r không đồng nghĩa repository. Khi dùng một pool CI làm resource, phải ghi rõ k là số yêu cầu đã được nhận vào pool, bao gồm chờ và chạy, hay số yêu cầu đang chạy. Nếu một agent tạo nhiều job, số job không tự động bằng số agent. Giữ riêng N_agents, outstanding_requests, running_jobs, queue_length và matrix_size.[^1]

Đối với một request đo được bằng telemetry:

\[
W=t_{\mathrm{start}}-t_{\mathrm{enqueue}},\qquad
S=t_{\mathrm{finish}}-t_{\mathrm{start}},\qquad
R=W+S.
\]

W là thời gian chờ, S là thời gian phục vụ và R là thời gian phản hồi. Phải định nghĩa start/finish theo phase: toàn bộ worker allocation, script phase hay test phase. Setup/provisioning, retry và cleanup chỉ được cộng nếu không trùng với các phase đã tính. Không dùng tổng request latency thay thế makespan của một episode; các request có thể chạy song song.

Đề xuất estimand ban đầu:

\[
d_{r,C,z}(k)=\mathbb E[R\mid\text{thí nghiệm đặt tải }k,
\text{capacity }C,\text{profile }z].
\]

Profile z cố định workload mix, chính sách phục vụ trong pool, cache và môi trường. Kỳ vọng lấy trên thứ tự yêu cầu và lần lặp theo thiết kế. Một nhóm burst k request và một hệ thống duy trì k request liên tục là hai thiết kế khác nhau, phải mang nhãn riêng. Hồi quy trên occupancy quan sát được chỉ là quan hệ thống kê nếu chưa có can thiệp hoặc giả định nhận dạng phù hợp.

### 2.2. Vai trò của dạng affine

Ứng viên theo proposal là:

\[
d_r(k)=\alpha_r k+\beta_r,\quad \alpha_r,\beta_r\ge0.
\]

Trong dạng này, d_r(1)=alpha_r+beta_r, không phải beta_r. Nếu viết lại d_r(k)=b_r+a_r(k-1), điều kiện tương đương với proposal là a_r>=0 và b_r>=a_r; chỉ yêu cầu b_r>=0 sẽ cho một lớp rộng hơn ở intercept. Định nghĩa d(0) theo quy ước của mô hình; tổng chi phí tại tải 0 bằng 0 và toll tại k=0,1 bằng 0.

Marginal toll và chi phí sau giá:

\[
\tau_r(k)=(k-1)[d_r(k)-d_r(k-1)],
\]
\[
\widehat d_r(k)=d_r(k)+\tau_r(k)
=k d_r(k)-(k-1)d_r(k-1).
\]

Với affine, tau_r(k)=alpha_r(k-1). Vì vậy cần đánh giá sai số increment và toll, không chỉ MAE của duration. Một đường cong dự đoán level tốt vẫn có thể tạo ra các bước nhảy làm sai quyết định điều phối.

Trong proposal, phép telescoping dẫn đến potential bằng system cost không đòi hỏi affine, nhưng vẫn cần các giả định tương ứng về tính resource-separable, chi phí dùng chung và conflict charging. Bound cụ thể 3+2sqrt(2) ở Proposition 4.7 có điều kiện affine và gamma=0. Nếu affine bị bác bỏ, không tự động bác bỏ toàn bộ cấu trúc potential; ngược lại, fit được đường cong cũng không chứng minh các giả định potential đúng trong hệ thống thật.[^1]

### 2.3. Năm câu hỏi phải trả lời

1. Dữ liệu có đo đúng thời gian và tải, với sampling unit nhất quán hay không?
2. Khi C và workload được kiểm soát, chỉ biết k có đủ để dự đoán expected delay hay còn phụ thuộc đáng kể vào trạng thái khác?
3. Affine có đạt sai số chấp nhận được trên tải và repository chưa dùng để fit không?
4. Sai số d(k) có làm sai toll, chọn sai resource hoặc đổi kết luận giữa scheduler không?
5. Kết quả từ CI lịch sử có chuyển được sang CI của SWE-Smith/Merge-Bench và môi trường đích không?

## 3. Audit TravisTorrent trong codebase

### 3.1. Phân biệt xử lý lịch sử với dữ liệu hiện có

Raw audit ghi snapshot DOI 10.6084/m9.figshare.19314170.v1, file ID 34303124, tên final-2017-01-25.csv.gz, SHA-256 d04ad99ddfb2220ca8d7e7fdae63820a853d2b4a022705d46550691471fee0dc. Figshare xác nhận đây là kho dữ liệu của công trình TravisTorrent 2017, được đăng lưu trữ năm 2022; năm đăng lưu trữ không phải năm đo CI.[^2][^4]

Metadata lịch sử ghi:

- 3.881.992 raw job rows, 66 cột, 948 project.
- 3.878.783 eligible job rows theo rule cũ; 3.209 dòng thiếu duration theo audit.
- 925.400 build rows trong normalization manifest.
- 925.897 distinct non-empty build IDs trong validation findings.
- 50.000 build là cỡ mẫu dự kiến, chưa phải sample calibration đã được kiểm chứng.[^2][^3][^5]

Chênh lệch 497 build IDs chưa được reconcile bằng dữ liệu. Code chỉ aggregate khi có build ID, project và duration hợp lệ theo parser; đây là giả thuyết giải thích cần kiểm tra, không phải nguyên nhân đã xác nhận.

Kiểm tra tồn tại ở artifact/data/raw/travis_torrent/article-19314170-v1/final-2017-01-25.csv.gz và artifact/data/normalized/travis_{jobs,builds,projects}.parquet đều trả về false. Do đó chưa thể đọc lại Parquet schema vật lý, verify SHA, đo missingness, duration distribution, duplicate prevalence hoặc fit hệ số. Audit metadata năm 2026-09-01 không chứng minh dữ liệu vẫn hiện diện hoặc các biến đã đúng về mặt khoa học.

### 3.2. Những phần đã làm hợp lý

Normalizer có source dataset/version, source row ID, schema tường minh, output Parquet và record checksum; giữ dòng bị loại ở bảng jobs với eligibility/exclusion reason. Parser duration chuyển giá trị không parse được hoặc non-finite thành missing. Build/project được xuất riêng, có rule aggregation và strata được ghi trong manifest. Đây là nền tảng provenance hữu ích.[^3][^6]

Tuy nhiên, source_row_id chỉ định danh vị trí dòng trong snapshot, không chứng minh job là duy nhất. Chỉ số integrity và row count không thay thế semantic validation.

### 3.3. Phát hiện A1: duration bị trộn cấp build và job

Ở normalize.py, trường duration_seconds của job lấy trực tiếp tr_duration. Sau đó build_acc tính maximum và total trên tất cả eligible rows cùng build ID, đồng thời job_count tăng cho mỗi dòng. Nếu một build duration lặp trên hai job rows, output sum nhân giá trị đó lên hai lần. Synthetic probe với hai job cùng build, cùng tr_duration=100 cho maximum=100 và sum=200.[^6]

Không thể gọi sum này là worker-seconds khi chưa xác định ngữ nghĩa tr_duration. Maximum cũng không tự tạo ra elapsed time của build. Nghiên cứu Ghaleb, da Costa và Zou phân biệt duration tổng các job với thời gian người dùng chờ, và đã thu thập thêm start/finish timestamps để tính đại lượng sau. Nghiên cứu đó dùng release khác, nên là bằng chứng về rủi ro ngữ nghĩa, không phải chứng nhận trực tiếp cho file đang pin.[^7]

Hướng xử lý trong calibration mới: giữ tên api_build_duration_seconds và nguồn đo; đối chiếu repetition theo build ID; giữ duration job đo từ log dưới tên riêng; chỉ xuất build_elapsed_seconds khi có bằng chứng timestamp và attempt nhất quán. Không tự sửa một tổng duration thành elapsed bằng phép max.

### 3.4. Phát hiện A2: eligibility chưa đủ cho calibration

Rule hiện tại chủ yếu yêu cầu có project và tr_duration parse được. Các probe trong bộ nhớ xác nhận:

- Duration -5 vẫn eligible ở cả jobs và builds.
- Thiếu cả build_id/job_id vẫn eligible ở jobs nhưng không xuất hiện trong builds.
- Chuỗi 2015-not-a-date vẫn được year_of() gán năm 2015.
- Có log build duration=12 nhưng thiếu API duration thì dòng vẫn được giữ ở jobs, song eligible=false và không được aggregate thành build.[^6]

Điểm cuối không phải lỗi mất raw row: đó là giới hạn của một cờ eligible chung cho nhiều mục đích. Cần tách eligible_api_duration, eligible_service_fit, eligible_elapsed_fit và eligible_congestion_fit. Một record thiếu queue telemetry vẫn có thể dùng để nghiên cứu service time; record thiếu API duration không nên bị loại khỏi service fit nếu log riêng đạt chuẩn.

Các probe chứng minh thiếu ràng buộc trong code. Chưa biết dump thật có bao nhiêu duration âm, ID thiếu hoặc timestamp hỏng. Không gán các số synthetic cho population.

### 3.5. Phát hiện A3: duplicate và consistency chưa được kiểm tra

Probe hai dòng có cùng build_id/job_id cho job_count=2. Code không deduplicate semantic key hoặc phân biệt retry attempt. Validator chỉ kiểm tra source_row_id unique cho bảng jobs, trong khi số này được tạo bằng enumerate; kiểm tra đó không bắt duplicate job.[^6][^8]

Khi các dòng cùng build ID bất đồng status, normalizer giữ status dòng đầu. Probe passed rồi failed vẫn cho build status passed, không có conflict flag. Cùng cơ chế first-row cũng áp dụng cho một số metadata khác. Cần kiểm tra các functional dependency như build ID -> project và tính nhất quán status/timestamp trước aggregate; dữ liệu bất đồng phải được ghi nhận thay vì ngầm chọn dòng đầu.

### 3.6. Phát hiện A4: project mean là mean theo row

_project_pass() cộng tr_duration theo job row. Probe một build duration=100 có ba job và một build duration=20 có một job cho project mean=80; mean theo hai build duy nhất là 60. Giá trị 80 không sai nếu estimand là row-weighted mean, nhưng sai nếu được dùng như mean build duration mà không đổi trọng số.[^6]

Project-size stratum dựa trên maximum commit count toàn snapshot cũng không phải kích thước project tại từng build. Dùng được cho mô tả hoặc một sampling design công bố rõ; trong bài toán dự đoán theo thời gian phải tránh đưa thông tin tương lai vào feature và preprocessing của train/test.

### 3.7. Phát hiện A5: normalized không phải bản lossless của 66 cột

Đối chiếu source code với header trong raw audit cho thấy normalizer đọc 20 trường raw; 46 trường khác không được đọc. Các trường bị bỏ đáng chú ý gồm gh_pushed_at, tr_jobs, tr_build_number, tr_prev_build, tr_original_commit, tr_log_analyzer, tr_log_lan, tr_log_frameworks, cờ tests-ran và các số đếm test. Nhận định lossless trong normalization manifest chỉ có thể hiểu là giữ các dòng và một tập trường đã chọn, không phải bảo toàn toàn bộ thông tin raw.[^2][^3][^6]

Không phải cả 46 trường đều bắt buộc cho fit, nhưng tr_jobs giúp kiểm tra matrix completeness; analyzer/test flags giúp giải thích missing duration; timestamps và attempt identity giúp phân biệt thời gian và retry. Raw vẫn phải là nguồn phục hồi các trường này.

### 3.8. Phát hiện A6: audit và test hiện có chưa kiểm chứng semantics

normalization_audit.json ghi all_checks_pass=true từ lần chạy cũ. Validator chủ yếu so row count, SHA và uniqueness của vài trường; không có kiểm tra duration không âm, timestamp parse đầy đủ, duplicate job key, matrix coverage, consistency theo build hoặc trường tải k. Hai test TravisTorrent hiện có kiểm tra scalar parsing và era đều chạy thành công, nhưng không kiểm tra normalize/aggregation end-to-end.[^8][^9]

Fetcher cũng ưu tiên một filename và nếu thiếu thì chọn CSV gzip lớn nhất trong article hiện tại. Đây là cơ chế discovery, không đủ bảo đảm restore đúng snapshot đã pin. Phục hồi phải dùng đúng article version, file ID và SHA lịch sử, không chỉ chạy lại latest fetch rồi coi là dữ liệu cũ.[^10]

## 4. Đủ trường cho loại thí nghiệm nào?

### 4.1. Thời gian phục vụ: có nền tảng schema, chưa chứng minh đủ dữ liệu

Các trường log build/setup/test duration, project, language và status đã có trong schema normalized. Chúng hỗ trợ một service-time calibration có điều kiện sau audit completeness, units và missingness. Theo data dictionary, build-command duration bao gồm test phase; cộng hai đại lượng này sẽ đếm trùng. API build duration có scope riêng, không mặc định là service duration của từng job.[^11]

Muốn phân tích CI worker occupancy đầy đủ cần biết phase nào ngoài script chiếm worker. Không đủ thông tin thì chỉ gọi kết quả là script-phase hoặc test-phase profile. Distribution tổng thời gian CI chưa được xác nhận bởi chỉ hai hoặc ba cột log.

### 4.2. Congestion thực tế: raw hiện ghi nhận cũng chưa đủ

Header 66 cột không có bộ job-level enqueue/start/finish đầy đủ, runner/pool ID, capacity/quota lịch sử và occupancy timeline. Các trường đó không thể được khôi phục chỉ bằng sửa normalization. Cần một nguồn telemetry bổ sung hoặc pilot có kiểm soát.[^2]

Data dictionary mô tả gh_build_started_at bằng ngữ nghĩa trigger; tài liệu API lại có started_at/finished_at riêng và cảnh báo duration có thể khác hiệu hai mốc sau restart. Vì vậy timestamp mapping cần được kiểm chứng với extractor đúng phiên bản hoặc API/archive records. Không dùng gh_build_started_at + tr_duration để tuyên bố đã tái dựng chính xác thời gian chiếm worker.[^11][^12]

Nếu chỉ có build-level overlap, có thể báo cáo một proxy observational. Không đổi tên proxy thành measured agent contention. Cũng không fit trên một sample 50.000 build rời rạc rồi đếm overlap như thể đó là toàn bộ history: các build không lấy mẫu vẫn ảnh hưởng tải; cần full history hoặc cửa sổ hoàn chỉnh có boundary policy.

### 4.3. Capacity, conflict và power analysis

C từ pilot/simulator là biến cấu hình có thể biết chính xác. C_max lịch sử của Travis không thể suy ra chắc chắn từ số job lớn nhất hoặc peak overlap của một sample; demand có thể chưa chạm quota, và các job có thể không cùng worker pool.

Hunk/provenance của Merge-Bench liên quan workload và conflict, không trực tiếp cung cấp CI duration. Muốn gắn hệ số cho repository đích cần đo target CI hoặc công bố một mapping theo workload class đã kiểm định; không gán coefficient của một project Travis sang repository khác mà gọi là measured per-repository delay.

SD_d dùng trong power analysis của proposal là variability của paired throughput contrast. Nó cần outcome của cả PACT lẫn baseline trên workload ghép cặp. SD của build duration hay bootstrap nhiều job không thay thế được variability giữa các repository của contrast đó. Cần reconcile cả cách dùng thuật ngữ within-repository SD với đơn vị tổng quát hóa là repository trong proposal.[^1]

## 5. Thiết kế đánh giá và các cổng quyết định

Các cỡ mẫu, mức tải và ngưỡng dưới đây là đề xuất thiết kế, không phải chuẩn bắt buộc từ tài liệu và chưa được kiểm chứng là đủ power. Chúng cần được cố định sau pilot khả thi, trước mở holdout và trước xem thứ hạng PACT/baseline.

### Giai đoạn 0: Khóa estimand và nguồn dữ liệu

Chốt resource đầu tiên là một pool CI có policy phục vụ cố định; xác định mapping một agent -> một request trong thí nghiệm cơ sở. Các trường hợp nhiều job/agent là stress test riêng. Chốt endpoint primary là expected response time R; ghi W và S riêng để giải thích cơ chế. Cache lạnh/ấm, retry và phase boundary có nhãn rõ.

Khóa snapshot theo version/file ID/hash; restore đúng payload vào một vùng dữ liệu riêng khi triển khai được cho phép. Không cần truy cập cache hoặc worktree đang được Merge-Bench sử dụng. Ghi hash code, schema, data dictionary và mọi exclusion rule.

Đầu ra dự kiến: data_contract.md, source_manifest.json và estimand_spec.json. Cổng G0 đạt khi định nghĩa r, k, C, request unit và response unit không mâu thuẫn, và input thực sự có thể đọc/verify. Nếu payload chưa phục hồi được, chỉ tiếp tục thiết kế và analytical checks, không báo hệ số fitted.

### Giai đoạn 1: Audit toàn dump và tạo calibration views

Thực hiện streaming pass để kiểm tra header, kiểu dữ liệu, invalid UTF-8, missing, negative/zero/non-finite duration và date parsing UTC. Không silently thay invalid bytes hoặc missing bằng 0. Dựng ledger raw row -> semantic build/job/attempt -> exclusion reason.

Đối chiếu unique job IDs với tr_jobs; phân biệt exact duplicate, conflicting duplicate, retry và incomplete matrix. Kiểm tra status/project/commit/timestamp consistency theo build. Reconcile 925.897 IDs với 925.400 normalized builds bằng reason counts có tổng khớp; xác nhận riêng bộ đếm job và build.

Xuất views riêng cho API build duration, log service duration và timestamp-based elapsed nếu đủ điều kiện. Giữ các giá trị gốc, không overwrite normalized v1. Dùng eligibility theo endpoint, kiểm tra service-duration completeness theo project/language/era/analyzer/status. Với timeout/canceled, chỉ mô hình hóa right-censoring khi biết thực sự là censoring và ngưỡng; không mặc định tất cả failed/canceled đều cùng cơ chế.

Test bắt buộc gồm tám tình huống ở phụ lục, cộng boundary timestamp, restart, missing matrix members và equality giữa build dedup count với mapping ledger. Integrity checks phải chạy trên file có thật.

Đầu ra dự kiến: field_audit.json, build_reconciliation.json, calibration_jobs.parquet, calibration_builds.parquet và semantic_validation.json. G1 đạt khi mọi cột dùng có unit/scope/source, mọi excluded observation được accounting, duplicate bất đồng được quarantine, và support thực tế của mỗi endpoint được báo cáo. Không cần chờ Merge-Bench.

### Giai đoạn 2: Hiệu chuẩn service profile độc lập với scheduler

Lấy mẫu 50.000 distinct build IDs nếu population eligible cho phép, phân tầng theo project size/era theo proposal và bổ sung language/analyzer như trục kiểm tra coverage. Sample build kéo theo các job tương ứng; ghi inclusion probability, tránh matrix lớn tự động được coi là nhiều build độc lập. Chọn estimand build-weighted hoặc project-weighted trước khi tính aggregate.

Chia theo project thành train/validation/holdout, gợi ý 60/20/20; giữ tất cả job/attempt của cùng build trong cùng phần. Dùng một đánh giá riêng theo thời gian trong project để đo temporal drift. Tất cả transform, thresholds phục vụ prediction và model selection được fit trên train. Group split tránh leakage giữa record phụ thuộc; time split kiểm tra khả năng dự đoán tương lai.[^13]

Ước lượng empirical service-time distribution trước, sau đó so sánh các mô hình tham số nếu cần. Báo mean, median, P90/P95, quantile uncertainty và missingness; không dùng fit trên log scale rồi exponentiate để gọi là conditional mean mà không hiệu chỉnh. Không bắt mọi project có cùng distribution, và không coi hệ số của project chưa thấy là đã đo được.

Cần dự phòng partial pooling/workload-class profile cho các project ít mẫu, với held-out validation. Phần log analysis của TravisTorrent có trọng tâm lịch sử ở Ruby/Java; cần kiểm tra coverage của snapshot và transfer riêng sang workload Python hoặc các ngôn ngữ Merge-Bench.[^14]

Đầu ra dự kiến: sample_manifest.json, split_manifest.json, service_profiles.json và service_holdout_report.json. G2 đạt khi distribution ổn định trong precision budget đã định, có support cho profile cần dùng, và mọi claim về elapsed/service đúng scope. G2 không phải bằng chứng slope congestion.

### Giai đoạn 3: Tạo response surface bằng mô phỏng độc lập

Dùng discrete-event simulator với service samples từ G2, hữu hạn worker capacity và queue discipline được công bố. Không dùng công thức affine để sinh duration rồi fit lại affine. Không dùng PACT làm cơ chế sinh nhãn ground truth. Một pool FCFS cố định là thiết kế tham chiếu; các baseline đổi policy nội bộ cần được coi là một điều kiện khác, không fit một d(k) riêng tùy method rồi so sánh như cùng môi trường.

Simulator phải dùng virtual clock; một Environment thường khác RealtimeEnvironment gắn với wall clock. CPU chậm do replay có thể kéo dài thời gian chạy chương trình, nhưng không nên thay đổi thời gian mô phỏng khi seeds, event order và input đã cố định. Tránh stopping rule theo thời gian máy, lấy tải máy làm input ngoài kế hoạch hoặc RNG phụ thuộc thứ tự thread.[^15]

Đề xuất C={2,4,8} cho thí nghiệm mô phỏng ban đầu, tương ứng 0.5x/1x/2x với C0=4; đây là capacity thiết kế, không phải C_max đo từ Travis hoặc cấu hình máy hiện tại. Dùng k=1..64 trong mô phỏng để có adjacent load pairs cho toll. Pilot thật chỉ dùng C và k mà tài nguyên kiểm soát được.

Chạy hai nhóm tách biệt: burst với k request vào cùng lúc, thứ tự ngẫu nhiên; và sustained load với định nghĩa arrival/closed-population được ghi rõ. Profile service mix không được thay đổi có hệ thống theo k. Cache policy, service distribution và arrival bursts là các sensitivity axes; không sweep tất cả cùng lúc ngay từ vòng đầu.

Analytical checks trước khi dùng dữ liệu thực:

\[
\overline R(k;C)=\frac{s}{k}\sum_{j=1}^{k}\left\lceil\frac{j}{C}\right\rceil
\]

cho burst k job cùng thời gian phục vụ s, C worker giống nhau, không overhead và không có job đến thêm. Đây là suy dẫn từ completion times của các đợt phục vụ, không phải số đo. Với C=1, expected response của một job có vị trí ngẫu nhiên là s(k+1)/2; makespan là ks. Với C>=k, mỗi job có response s. Simulator phải tái hiện các trường hợp này trước khi đánh giá affinity.

Không suy luận rằng queueing luôn tuyến tính hoặc luôn phi tuyến theo k. M/M/1 có response trung bình 1/(mu-lambda) dưới giả định Poisson/exponential và ổn định; đây là quan hệ theo arrival rate/utilization, không phải phép chứng minh trực tiếp về agent count. Tài liệu queueing cũng cho thấy variability của interarrival/service ảnh hưởng waiting time, nên chỉ một k có thể không đủ.[^16]

Đầu ra dự kiến: simulation_contract.json, analytical_checks.json và response_surface.parquet với k, C, profile, seed, W, S, R, completion counts và censoring. G3 đạt khi simulator qua analytical checks, có độc lập giữa nhãn response và công thức ứng viên, và xác định được support của k.

### Giai đoạn 4: So sánh công thức và đánh giá toll

So sánh tối thiểu bốn ứng viên: constant baseline; affine constrained alpha,beta>=0; piecewise-affine liên tục không giảm; isotonic hoặc bảng nondecreasing. Fit riêng theo C và profile được xác định trước. Không dùng một model linh hoạt có quality cao hơn để tự động tuyên bố nó phù hợp với game: vẫn phải kiểm tra tính anonymous và resource-separable.

Đánh giá primary trên expected R của các cell được lặp. Báo raw-second MAE/RMSE, signed bias và macro-average theo project/profile để nhóm lớn không lấn át nhóm nhỏ. Kiểm tra residual theo k, C, time order, service mix, queue age và cache. R-squared cao không đủ xác nhận model; dùng residual diagnostics và held-out prediction.[^17]

Đánh giá tail riêng bằng distributional prediction/held-out simulations. d(k) là expectation, không phải P95; một model chỉ dự đoán mean không được coi là đã dự đoán P95. Timeouts phải có accounting, không loại im lặng những lượt lâu nhất.

Fit và kiểm định increments tại từng cặp k-1,k, bao gồm các tải lân cận C. Với g(k) là reference mean của response surface holdout:

\[
e_\tau(k)=(k-1)\{[\widehat d(k)-\widehat d(k-1)]-[g(k)-g(k-1)]\}.
\]

Reference g từ simulator là reference trong mô phỏng, không gọi là observed externality của thế giới thật. Với pilot, báo observed externality bằng can thiệp thêm/bớt request nếu các counterfactual đủ đồng nhất. Isotonic có thể tạo plateau và jump làm toll nhạy; lựa chọn model cần xét cả level lẫn increment.

Dùng workload/seed ghép cặp với randomness khóa theo request ID khi so sánh cấu hình, không dùng cùng seed nhưng để event order thay đổi thứ tự rút mẫu. Bootstrap ở project và independent replicate; không coi các completion trong cùng queue là mẫu độc lập hoàn toàn. CI rộng ở sparse load cells phải được báo là thiếu bằng chứng, không tự nội suy rồi gọi là validated.

Ngưỡng đề xuất để preregister sau pilot: upper 95% uncertainty bound của macro normalized delay error <=10%; absolute toll error chuẩn hóa theo reference d(1) <=10%; model-choice regret trên tập quyết định validation <=5%. P95 relative error <=20% chỉ áp dụng nếu có distribution model và đủ tail support. Đây là tolerance nghiên cứu do thiết kế đề xuất, không có ý nghĩa chuẩn ngành; nếu không phù hợp với effect size mục tiêu, phải chốt lại trước holdout. Báo thêm sensitivity với ngưỡng chặt/lỏng và không dùng percentage error khi mẫu số gần 0.

Định nghĩa trước cách aggregate: với mỗi profile và C, delay error là trung bình theo tập k đã khóa của abs(d_hat(k)-g(k))/g(k), rồi macro-average giữa các profile; toll error là trung bình abs(e_tau(k))/g(1) trên k>=2, đồng thời báo worst-load error để không che sai số ở tải cao. Nếu denominator không dương hoặc quá nhỏ so với resolution đo, dùng absolute seconds với tolerance đã khóa riêng. Report cả uncertainty của g, không coi reference mean từ hữu hạn replication là ground truth không nhiễu.

Regret đo bằng chi phí của quyết định do model chọn trừ chi phí của quyết định tốt nhất trong cùng candidate set, cả hai được đánh giá bằng reference độc lập. Không dùng cost formula đang kiểm định làm cả predictor và evaluator. Cổng G4 có ba outcome: affine đủ tốt trong miền đã công bố; affine chỉ phù hợp cục bộ nên dùng miền/knot rõ ràng; hoặc không đủ chứng cứ/model một biến bị bác bỏ. Chấp nhận kết quả âm.

### Giai đoạn 5: Pilot thời gian thực và kiểm định tính đầy đủ của k

Chọn một pilot nhỏ, gợi ý 6-10 repository/workload có CI tái lập được, có coverage workload ngắn/dài và các loại target chính. Đây là feasibility pilot, không thay thế cỡ mẫu repository cho kết luận chính. Không cần dùng Merge-Bench đã hoàn thành toàn bộ; có thể dùng CI fixtures/held-out SWE-Smith hoặc một cohort Merge-Bench đã freeze theo rule độc lập với performance.

Chạy trên máy riêng hoặc cửa sổ yên; pin commit, image digest, dependencies, worker topology và cache policy. Ghi monotonic timestamps cho duration cùng UTC cho provenance. Thực hiện random order các cell và block theo phiên/máy, warmup riêng. Repetition ban đầu 5-10 lần/cell chỉ để ước lượng variance; số lần chính thức được quyết định bằng precision budget, không dừng khi p-value vừa đẹp. Việc đo performance cần phản ánh nhiều nguồn variability, không chỉ lặp lại inner loop trong một process.[^18]

Ghi request_id, agent_id, repository, workload hash, enqueue/start/finish/attempt, pool/worker, configured C, running/queued counts, CPU/I/O/RAM pressure, cache condition, status và timeout. Thử k thấp trước; tăng lên các mức khả thi và các adjacent pairs, không cưỡng ép N=64 trên host 16 GiB.

Giữ k,C cố định rồi thay service mix hoặc queue age để kiểm tra sufficiency. So sánh shared-slope/additive-offset với task-class-by-k interaction. Proposal cho phép additive load-independent offsets nhưng không bảo đảm exact potential khi marginal sensitivity khác giữa người dùng. Nếu workload mix tạo khác biệt đáng kể, có thể định nghĩa resource classes hợp lý hoặc báo model cần thêm state; không dùng chung một alpha chỉ để giữ định lý.[^1]

Nếu một pool chỉ có FCFS queue và completion phụ thuộc mạnh vào vị trí/request age, anonymous d(k) có thể chỉ mô tả expected cost trước khi biết vị trí. Phải công bố phạm vi ex-ante đó; không đổi thành bảo đảm về realized per-agent delay của mọi schedule.

G5 đạt khi pilot xác nhận phạm vi transfer với CI và error budget đã chốt; nếu chưa chạy thì model chỉ có trạng thái simulation-calibrated. Telemetry có thể chỉ ra cần thu thập thêm fields, không phải lúc nào cũng cần model phức tạp hơn.

### Giai đoạn 6: Tích hợp PACT và Merge-Bench

Freeze một workload manifest có repository/commit, CI commands, image, resource mapping, input/output hashes và oracle. Liên kết hunk/provenance của Merge-Bench qua repository và commit, không qua CSV row order. Đo hoặc kiểm định mapping service profile sang workload đích; workload chưa đủ CI replayability phải có trạng thái riêng.

Kiểm tra algebra/telescoping trên exact model như một kiểm tra implementation; tách khỏi kiểm định externality bằng measurements. Congestion-only subexperiment có thể chạy trước khi conflict/hunk đầy đủ, nhưng không được dùng để kết luận về cơ chế hai loại giá. Cũng tránh double-count rebuild/retry giữa d và conflict penalty; định nghĩa mỗi thành phần chi phí và đơn vị quy đổi trong contract.

Paired scheduler pilot mới tạo outcome để ước lượng SD của throughput contrast, hiệu chỉnh sample-size plan. Chênh lệch PACT-baseline phải dùng cùng workload và stochastic inputs, với repository là đơn vị tổng quát hóa theo protocol. Không lấy SD(duration) thế chỗ SD(throughput difference), cũng không coi virtual replication như repository mới.[^1]

G6 là workload-level validation và release manifest cho một cohort cố định. Không cần chờ cào hết toàn bộ Merge-Bench nếu cohort được freeze có provenance/CI đủ và selection rule không dựa vào việc PACT thắng; claim chỉ giới hạn trên cohort đó. Kết luận đại diện toàn bộ benchmark vẫn cần population/coverage audit.

## 6. Chạy song song với Merge-Bench: điều kiện cụ thể

### 6.1. Được chuẩn bị ngay

Khóa data contract, thiết kế schema/validation, tìm lại snapshot, kiểm tra nguồn và chuẩn bị sample/split plan độc lập với hunk. Khi raw được phục hồi, stream normalization và fit service distribution không dùng timing của host làm observation. Mô phỏng virtual-time cũng có thể chạy song song nếu workload, seed và event ordering cố định.

Những công việc này vẫn cạnh tranh tài nguyên vật lý và có thể làm replay chậm hơn, nhưng chậm chương trình fit không đồng nghĩa CI duration trong dataset tăng. Giới hạn worker/threads và bộ nhớ, ghi output/checkpoint riêng, không dùng cache/worktree/output đang thay đổi của replay làm input calibration.

### 6.2. Không dùng mặc định làm pilot performance trên cùng host

Clone/fetch, Git checkout, decompression và hunk extraction có thể tranh disk cache, CPU và RAM với CI pilot. Khi k tăng trùng lúc replay đổi tải, slope fitted có thể chứa nhiễu của data collector. Chọn máy riêng hoặc cửa sổ dừng replay có chủ ý ở giai đoạn triển khai; báo cáo này không dừng tiến trình nào.

Nếu mục tiêu nghiên cứu là CI trong điều kiện có background replay, coi background workload B là factor được kiểm soát, với d(k;C,B), randomize/block các điều kiện và có nhóm B=0. Khi đó hệ số chỉ áp dụng cho môi trường ấy. Ghi telemetry rồi hồi quy loại ảnh hưởng không tự tạo ra một thí nghiệm sạch nếu B còn confounded với k.

### 6.3. Giới hạn thực tế của resource guard đang có

SupervisorConfig.provenance_pass() khai báo profile cho host 16 GiB: 4 logical workers, 2 active repositories, 2 Git/network slots, 2 CPU-analysis slots, 1 heavy-filesystem slot, 0 build/test slot; RAM soft/hard 12/14 GiB và disk floor 25 GiB. Đây là cấu hình trong code, chưa phải xác minh cấu hình của mọi process đang chạy.[^19]

ResourceGuard mặc định đọc RSS của process hiện tại, không phải toàn bộ RAM máy hoặc tổng các process con/Git/WSL. Vì vậy không dùng ALLOW của guard này như giấy chứng nhận còn đủ RAM cho một calibration process khác. Các semaphore nội bộ một supervisor cũng không tự phối hợp với một process độc lập.[^20]

Đề xuất khởi động xử lý offline bằng một process, 1-2 threads và memory budget ban đầu 0.5-1 GiB, sau khi kiểm tra RAM khả dụng toàn host và disk floor. Đây là giới hạn thử nghiệm bảo thủ, không phải xác nhận hiện có headroom. Theo dõi system available memory, paging, disk latency, CPU và replay progress; nếu cần điều chỉnh ưu tiên thì thực hiện trong một yêu cầu triển khai riêng. Pilot đo thời gian phải có resource contract mạnh hơn các giới hạn này.

## 7. Lịch triển khai và deliverables

Đường găng của calibration bắt đầu từ payload TravisTorrent và semantic audit, không phải tiến độ sinh hunk. Ước lượng công sức sau khi có dữ liệu: G0-G1 khoảng 1-2 ngày; G2 khoảng 1 ngày; G3-G4 khoảng 2-3 ngày; G5 khoảng 1-3 ngày tùy khả năng tái lập CI. Đây là ước lượng kế hoạch, không phải thời gian đã đo; phục hồi archive hoặc dependency cũ có thể là phần dài nhất.

Trong lúc Merge-Bench chạy, ưu tiên G0 -> G1 -> G2 -> G3 -> G4. G5 có thể chạy sớm trên tài nguyên riêng. G6 bắt đầu khi có một target cohort đủ ổn định và pilot đã xác định giới hạn của model. Kế hoạch không yêu cầu sửa hay restart pipeline Merge-Bench để làm các giai đoạn độc lập.

Bộ deliverable tối thiểu cho một release calibration gồm source/field audit, reconciliation ledger, sample và split manifests, service profiles, response surface, model coefficients kèm domain, uncertainty, toll validation, pilot environment manifest và workload-transfer report. Mỗi model cần các trường: model_id; training source hashes; r/C/profile definition; delay endpoint; alpha/beta hoặc knots; train/validated k range; units; uncertainty; validation metrics; theory assumptions; status.

Trạng thái nên phân biệt rõ: PLANNED, DATA_AUDITED, SERVICE_CALIBRATED, SIMULATION_VALIDATED, PILOT_VALIDATED và WORKLOAD_VALIDATED. Một JSON có alpha/beta nhưng thiếu provenance hoặc validation domain chưa đạt trạng thái release.

## 8. Những điều proposal cần điều chỉnh trước khi chạy chính thức

1. Đổi cam kết fit trực tiếp alpha,beta,C_max từ TravisTorrent thành quy trình có conditional branches theo độ đầy đủ của timing/load telemetry.
2. Công bố sampling unit, observed snapshot population và reconcile proposal 2.640.825 builds với file đang pin; không trộn release.
3. Định nghĩa r, k, capacity pool và quan hệ agent/job rõ ràng; tách predicted cost proxy khỏi elapsed time thật.
4. Đưa vào model comparison, kiểm định shared slope và trường hợp bác bỏ affine hoặc count-only model.
5. Ước lượng SD của paired throughput contrast từ scheduler pilot; CI-duration distribution chỉ hỗ trợ thiết kế ban đầu.
6. Tách service calibration, simulation validation và target-workload validation trong cách viết empirical claims. Giữ nguyên các điều kiện áp dụng của định lý khi thay họ hàm trễ.

## Phụ lục A. Bằng chứng kiểm tra hiện tại

Hai test có sẵn của TravisTorrentNormalizerTests đã chạy với virtualenv và Python -B: 2 tests, OK. Không chạy full normalization vì payload thiếu. Các probe bổ sung gọi normalize() với iter_csv giả lập và Parquet/file writers được mock để chỉ giữ kết quả trong bộ nhớ; không ghi lại raw, normalized hoặc cache của pipeline.

Tám tình huống độc lập và output quan sát được:

1. Hai job khác ID, cùng build duration 100: build max=100, sum=200.
2. Lặp cùng một job ID hai lần: job_count=2, không duplicate flag.
3. Build/job IDs rỗng, duration=20: jobs eligible=true, builds rỗng.
4. Duration=-5: jobs/builds eligible=true, build max=-5.
5. Timestamp 2015-not-a-date: build_year=2015, eligible=true.
6. API duration rỗng, log build duration=12: row giữ lại, eligible=false, không build aggregate.
7. Cùng build ID nhưng status passed/failed: aggregate status giữ passed ở dòng đầu.
8. Build A có 3 job rows duration=100, B có 1 row duration=20: project mean=80 thay vì distinct-build mean=60.

Các giá trị trên là synthetic evidence về hành vi code, không phải thống kê của 3.881.992 raw rows. Chưa kết luận duplicate prevalence, negative-duration prevalence hoặc nguyên nhân chênh 497 build IDs trong corpus thật.

Fingerprint các nguồn local đã đọc:

- Proposal/main.pdf: c5fefa148799de7caf56b20566ea27b93ab805ed008325be65637d262f5e378d.
- artifact/src/data/sources/travistorrent/normalize.py: b861da4ffb9330ca41a3ba46880cd8d11f61066e49ef38bd36fcdc893c609cf3.
- artifact/src/data/maintenance/validate_normalized.py: 2ba8d628225de6cac4ba98146ebb474b85cadfc6135ad5977da0bb1468831ca9.
- artifact/data/metadata/normalization_manifest.json: 2316d5afe70479da02285454c390254551141cb586c794d9718a3ab4415dedd5.

## Nguồn tham khảo

[^1]: PACT, [main.pdf](../../Proposal/main.pdf), bản proposal local: §3.1 trang 6, §3.3 trang 8, §4.2-4.4 trang 9-11, §5.1/5.4 trang 13-14, §6.2 trang 16. Xem thêm [PLAN.md](../../Proposal/PLAN.md), mục data acquisition và pipeline calibration. Nguồn thiết kế nghiên cứu, không phải kết quả đã chạy.
[^2]: PACT artifact, [raw_data_audit.json](../../artifact/data/metadata/raw_data_audit.json), phần dataset figshare:19314170: header 66 cột, population và raw integrity lịch sử. Đọc ngày 2026-09-10; payload tương ứng không có tại đường dẫn đã ghi.
[^3]: PACT artifact, [normalization_manifest.json](../../artifact/data/metadata/normalization_manifest.json), generated_at 2026-09-01T16:10:46Z: schema, row counts, source/output hashes và rule aggregation.
[^4]: Beller, M.; Gousios, G.; Zaidman, A., [TravisTorrent dataset](https://figshare.com/articles/dataset/TravisTorrent/19314170), Figshare, 2022-03-06; DOI snapshot local 10.6084/m9.figshare.19314170.v1. Nguồn lưu trữ dataset, không phải định nghĩa workload PACT.
[^5]: PACT artifact, [validation_findings.json](../../artifact/data/metadata/validation_findings.json), đối chiếu proposal với observed pinned population.
[^6]: PACT artifact, [normalize.py](../../artifact/src/data/sources/travistorrent/normalize.py), đặc biệt schema dòng 17, _project_pass dòng 138, eligibility dòng 185, mapping dòng 196, aggregation dòng 220, build output dòng 255. Bằng chứng static và synthetic probes trong phụ lục A.
[^7]: Ghaleb, T. A.; da Costa, D. A.; Zou, Y., [An Empirical Study of the Long Duration of Continuous Integration Builds](https://seal-queensu.github.io/publications/pdf/EMSE-Taher-2019.pdf), Empirical Software Engineering 24, 2102-2139, 2019, DOI 10.1007/s10664-019-09695-9. Author preprint, §3.1 trang 6 và §4.1 trang 13: phân biệt build/job và thu thập perceived duration. Population/release của nghiên cứu khác snapshot local.
[^8]: PACT artifact, [validate_normalized.py](../../artifact/src/data/maintenance/validate_normalized.py), dòng 20-48, và [normalization_audit.json](../../artifact/data/metadata/normalization_audit.json). all_checks_pass là kết quả các checks đã triển khai, không chứng nhận đủ semantics cho congestion.
[^9]: PACT artifact, [test_normalizers.py](../../artifact/tests/test_normalizers.py), TravisTorrentNormalizerTests dòng 22-30; hai test parser/era chạy lại ngày audit.
[^10]: PACT artifact, [fetch.py](../../artifact/src/data/sources/travistorrent/fetch.py), _select_csv và fetch: filename preference/fallback, article lookup và manifest recording.
[^11]: TestRoots, [TravisTorrent Data Format](https://testroots.github.io/travistorrent-site/page_dataformat/), tài liệu schema chính thức, truy cập 2026-09-10. Trang cảnh báo mô tả latest dump; field semantics phải đối chiếu version đang pin.
[^12]: Travis CI, [API V2 Reference](https://docs.travis-ci.com/api/#builds), phần Builds, truy cập 2026-09-10: started_at, finished_at, duration và restart caveat. Không dùng API version hiện hành để chứng nhận mọi giá trị lịch sử nếu chưa cross-check.
[^13]: scikit-learn, [Cross-validation: evaluating estimator performance](https://scikit-learn.org/stable/modules/cross_validation.html), phần grouped data và time series, truy cập 2026-09-10. Dùng cho nguyên tắc split; cỡ mẫu/ratio trong kế hoạch là đề xuất riêng.
[^14]: TestRoots, [TravisTorrent project overview](https://testroots.github.io/travistorrent-site/), phần current status và build-log analysis scope, truy cập 2026-09-10.
[^15]: SimPy, [Environments](https://simpy.readthedocs.io/en/stable/topical_guides/environments.html) và [Shared resource primitives](https://simpy.readthedocs.io/en/stable/api_reference/simpy.resources.html), truy cập 2026-09-10. Nguồn cơ chế virtual-time simulation và capacity resources; không xác nhận mô hình PACT đã được triển khai.
[^16]: MIT OpenCourseWare, [Queueing notes](https://ocw.mit.edu/courses/15-763j-manufacturing-system-and-supply-chain-design-spring-2005/22f4805864deb06eee85acc1601463ba_queueing_note.pdf), khóa 15.763/1.269/ESD.269, tài liệu Spring 2004 trong course Spring 2005, trang 3-6: M/M/1, variability và multiserver. Các công thức có giả định riêng; không phải mô hình được chứng minh đúng cho CI.
[^17]: NIST/SEMATECH, [How can I tell if a model fits my data?](https://www.itl.nist.gov/div898/handbook/pmd/section4/pmd44.htm), e-Handbook §4.4.4, truy cập 2026-09-10. Residual diagnostics và giới hạn của R-squared.
[^18]: Kalibera, T.; Jones, R., [Quantifying Performance Changes with Effect Size Confidence Intervals](https://www.cs.kent.ac.uk/pubs/2012/3233/), University of Kent technical report, 2012; [full text](https://www.cs.kent.ac.uk/pubs/2012/3233/content.pdf). Nguồn về nhiều cấp variability, repetition và uncertainty trong performance measurements; ngưỡng nghiệm thu của kế hoạch không được lấy từ bài này.
[^19]: PACT artifact, [supervisor.py](../../artifact/src/data/mergebench_v2/supervisor.py), SupervisorConfig.provenance_pass, profile tài nguyên cho 16 GiB host.
[^20]: PACT artifact, [resource_guard.py](../../artifact/src/data/mergebench_v2/resource_guard.py), process_rss_bytes dòng 38-43 và ResourceGuard mặc định dòng 75; phạm vi đo RSS là process hiện tại.
