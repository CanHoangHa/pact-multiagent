# Candidate workload/G v4 report

## Status

`CANDIDATE_NOT_FROZEN`. Không có PACT/baseline outcome được chạy hoặc đọc trong
quá trình tạo artifact này. Candidate v3 không phải confirmatory benchmark input.

## Frozen64 sampling frame

- source usable population: 129 repositories;
- Frozen64 selection: deterministic stratified sampling without replacement;
- selection seed: `20260905`;
- strata: 21 SMALL, 21 MEDIUM, 22 LARGE;
- current selected-repository artifact SHA-256:
  `f27b7ff56f14fdb878083f517571347c2016a3de641d4317f10b34d813ee7b9d`;
- common support for primary `N <= 32`: 60 repositories;
- candidate split: 5 pilot, 20 initial confirmatory, 35 reserve.

Repository paths written to v4 artifacts are repository-relative; no workstation
absolute path is part of the candidate bundle.

## Workload candidate results

- target fractions used to probe within-repository support: `{0.2,0.5,0.8}`;
- candidate workload count: 298;
- unique selected tasks: 2,856;
- pilot workload count: 60;
- initial-confirmatory workload count: 238;
- candidate capacity/seed rows: 5,364;
- `DISTINCT_DELTA_SUPPORT`: 78/100 repository/N cases, producing 234 workload rows;
- `DENSITY_SUPPORT_COLLAPSED`: 22/100 repository/N cases, producing 64 workload rows;
- projected repository resources: 584;
- `rho` selection role: diagnostic only;
- tie-break after delta distance: canonical task tuple, never `rho`.

The three target fractions are candidate probes, not LOW/MEDIUM/HIGH labels and not
a frozen final workload count.

## Search-stability evidence

The method-blind audit covers four budgets and three audit seeds for every common-
support repository/N pair: 2,880 rows total.

| Budget | Collapsed rows / 720 | Mean observed delta span | Range unchanged from previous | Selected deltas unchanged from previous |
|---:|---:|---:|---:|---:|
| 128 | 149 | 0.5638 | n/a | n/a |
| 256 | 136 | 0.5767 | 85.14% | 79.86% |
| 512 | 118 | 0.5894 | 86.81% | 80.00% |
| 1024 | 112 | 0.5978 | 88.61% | 86.25% |

Verdict: `NEEDS_MORE_EVIDENCE`; budget 128 is only a starting budget and no
plateau/final budget has been frozen.

## Projected co-change G candidate

- ordinary commits scanned: 71,776;
- merge commits excluded from primary and counted: 9,149;
- commits over 100 changed files retained and reported: 107;
- projected `cochange_jaccard` edges: 10,809;
- episode rows with an independent G edge: 4,734 / 5,364;
- no-independent-G-edge workload count: 35;
- corresponding episode rows: 630.

These 35 workloads are not automatically zero-interaction controls. The compiler
must label them `collision_only_no_independent_g_evidence` when positive direct
same-resource collision exists, and `zero_interaction_control` only when it verifies
that no positive direct collision and no independent edge remain.

## Remaining blockers

1. Extend or otherwise adjudicate the search-stability audit and freeze a final
   search budget/workload count.
2. Audit and freeze G lookback, cutoff, merge, large-commit and rename policies.
3. Run pilot-only feasibility/variance checks and apply the preregistered power and
   Monte Carlo expansion rules.
4. Freeze exact episode IDs, G specification and analysis plan.
5. Run the confirmatory compiler to create `freeze_lock.json` and four shards.
