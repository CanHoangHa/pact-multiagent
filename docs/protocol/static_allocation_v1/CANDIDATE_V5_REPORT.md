# Candidate workload/G v5 report

## Status

`CANDIDATE_NOT_FROZEN`. Không có PACT/baseline outcome được chạy hoặc đọc khi tạo
artifact. Phiên bản này hiện thực policy đề xuất ngày 2026-09-16 nhưng chưa thay thế
pilot, phê duyệt nhóm hoặc confirmatory freeze.

## Population và workload

- sampling frame: Frozen64 từ 129 usable repositories;
- common support `N={4,8,16,32}`: 60 repositories;
- split: 5 pilot, 20 initial confirmatory, 35 reserve;
- production search hard cap: 4.096 candidate draw mỗi `(repository,N)`;
- audit budgets: `{128,256,512,1024,2048,4096}` trên ba seed, 4.320 audit rows;
- target fraction: `{0.2,0.5,0.8}` trong observed feasible delta range của từng
  `(repository,N)`, không phải absolute delta tier;
- workload: 276, gồm 60 pilot và 216 initial confirmatory;
- capacity/seed rows: 4.968, gồm 1.080 pilot và 3.888 initial confirmatory;
- unique selected tasks: 2.696;
- projected resources: 569;
- 88/100 repository/N có đủ ba distinct-delta workload, tạo 264 workload rows;
- 12/100 repository/N collapsed, mỗi trường hợp chỉ giữ một workload;
- `rho` chỉ là diagnostic; tie-break dùng canonical task tuple.

## Search-stability evidence

| Budget | Collapsed / 720 | Mean delta span | Range unchanged | Selected delta unchanged | Exact task-set digest unchanged |
|---:|---:|---:|---:|---:|---:|
| 128 | 111 | 0,5638 | n/a | n/a | n/a |
| 256 | 105 | 0,5767 | 85,14% | 81,11% | 28,89% |
| 512 | 97 | 0,5894 | 86,81% | 80,42% | 27,92% |
| 1.024 | 97 | 0,5978 | 88,61% | 86,39% | 30,42% |
| 2.048 | 97 | 0,6041 | 91,67% | 88,19% | 28,61% |
| 4.096 | 96 | 0,6094 | 92,08% | 88,89% | 29,17% |

Kết luận: 4.096 là **predeclared compute hard cap**, không phải plateau. Coverage
vẫn cải thiện nhẹ và exact task composition còn thay đổi. Không tiếp tục tăng budget
sau khi xem method outcome; limitation này phải được báo trong bài.

## Projected co-change G v5

Primary policy:

- `cochange_jaccard`, độc lập với H;
- 365 ngày trước pinned repository base commit, base commit bị loại;
- ordinary commits; merge bị loại và đếm diagnostic;
- commit thay đổi trên 100 file bị loại trong primary;
- rename được lần ngược về frozen resource path với similarity 50%;
- resource universe là union target files của candidate workload.

Kết quả:

- 25 active repositories, 569 projected resources;
- 71.776 ordinary commits scanned;
- 9.149 merge commits excluded;
- 107 large commits quan sát trong full ancestor scan, 11 nằm trong primary window
  và bị loại;
- 336 relevant rename paths được lần ngược;
- primary 365-day G: 2.373 edges;
- 730-day sensitivity: 4.783 edges, 4.140/4.968 episode rows có independent G
  edge và 46 workload là declared control;
- 365-day include-large sensitivity: 4.930 edges, 2.988/4.968 episode rows có
  independent G edge và 110 workload là declared control;
- 2.934/4.968 episode rows có ít nhất một independent G edge;
- 113 workload, tương ứng 2.034 episode rows, là declared-control candidate.

Declared-control candidate không tự động là zero interaction. Compiler vẫn phải
phân biệt `collision_only_no_independent_g_evidence` và
`zero_interaction_control` từ direct collision thực tế.

## Artifact locations

- workload/audit: `artifact/data/confirmatory_inputs_v5_candidate/`;
- G primary/sensitivity: `artifact/data/confirmatory_g_v5_candidate/`;
- compiled pilot metadata: `artifact/data/pilot_manifests_v5/` (1.080
  `evidence_class=pilot` manifests, 4 disjoint shards, no freeze lock);
  manifest payloads are distributed separately in
  `pilot_manifests_v5_bundle.zip`, with its SHA-256 tracked in Git;
- machine-readable policy: `docs/protocol/static_allocation_v1/decision_record.json`;
- full rationale/flow: `docs/DATA_FLOW_FINAL.md`.

## Remaining gates

1. Nhóm review policy và báo cáo v5.
2. Dùng bốn pilot shard đã compile để chạy năm pilot repositories, chỉ xuất
   method-blinded variance/power/Monte Carlo summary.
3. Chạy `pilot_gate.py` đúng một lần để quyết định 20/40 repositories và 6/12 seed.
4. Freeze exact membership, episode IDs, G, parameters và analysis plan.
5. Chạy compiler để tạo final manifests, `freeze_lock.json` và bốn shard.
