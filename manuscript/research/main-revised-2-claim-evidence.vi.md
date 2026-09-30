# Ma trận claim--evidence: `main_revised_2`

Nguồn kết quả được phép: summary có `evidence_classes=["confirmatory"]`, `reportable=true`, đúng protocol runtime-v5 và khớp checksum CSV. Artifact manifest của renderer là cổng cuối cho mọi table, figure và finding.

| Claim | Estimand / population | Nguồn chính xác | Trạng thái / cách viết |
|---|---|---|---|
| PACT giảm modeled cost so với Independent Choice | Trung bình paired relative difference, repository-weighted; PRIMARY | `confirmatory-v6-active-v5-r2-primary.json:primary`; `primary_results.tex`; `primary_effect.pdf` | Supported. Nêu 95% repository-bootstrap CI, ngưỡng SESOI và đồng thời cho thấy boundary với Centralized Greedy. |
| PACT gần exact optimum trên instance đủ điều kiện | Relative gap so với ILP được xác minh optimal; chỉ manifest và cell exact-eligible | `confirmatory-v6-active-v5-r2-primary.json:optimality_gaps`; `exclusions.exact_reference`; T3 và `optimality_gap.pdf` | Supported trong exact-eligible population. Không suy rộng sang timeout hoặc instance quá giới hạn. |
| Hai price components đều cần thiết để tạo gain thực nghiệm | Paired contrasts so với full PACT; common core cohort | `confirmatory-v6-active-v5-r2-core-ablation.json:ablations`; T4; `ablation.pdf` | Must weaken. Kết quả hiện tại là null/boundary; giữ alignment theorem, không claim empirical necessity. |
| Log-linear response tái lập kết quả trên cùng cohort | Paired contrast trên log-linear cohort | `confirmatory-v6-active-v5-r2-log-linear.json:ablations` | Không được gộp với core cohort. Báo cohort riêng và nêu budget-exhausted rule của analysis đã đăng ký. |
| Kết quả bền vững với workload factors | Slices theo task count, interaction density, validation capacity; repository-level intervals | Summary PRIMARY và raw paired rows; `density_tradeoff.pdf`; `scaling.pdf`; leave-one-repository-out trong `statistics_summary.tex` | Chỉ supported cho các factor/slice có trong PRIMARY output. Nêu điều kiện gần Centralized Greedy như boundary. |
| Kết quả đã kiểm tra gamma, workspace-topology và activation-order sensitivity | Các sensitivity population ngoài primary gamma/topology | Protocol v5 đăng ký factor; các CSV confirmatory hiện tại chỉ chứa primary gamma và topology đã materialize | Must remove as empirical claim. Mô tả là registered nhưng chưa được kiểm tra trong kết quả này. |
| PACT cải thiện latency, merge success, patch correctness hoặc developer productivity | Không có outcome/estimand tương ứng | Không có artifact confirmatory | Remove. Ngoài phạm vi static allocation. |

## Invariants cần giữ

- Repository là đơn vị generalization; episode/cell chỉ là paired observations.
- Exact reference cần solver status optimal cùng solution/proof được xác minh; timeout/incumbent không phải optimum.
- Log-linear budget-exhausted outcome chỉ được giữ trong analysis đã đăng ký và phải tách cohort.
- `H` mô tả overlap để dựng workload; `G` là interaction signal độc lập.
- `pi_i(a_i)=D_i`, pair cost dùng quy ước (2\gamma), và các claim chỉ nói về modeled static allocation.
