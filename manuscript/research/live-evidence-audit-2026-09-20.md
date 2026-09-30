# Live-evidence audit — 2026-09-20

## Verdict

The scoped static-allocation implementation and its protocol are present, but the
checkout is **not confirmatory-ready** and contains no reportable empirical result.
The manuscript is safe only in its current result-free form. All observed execution
artifacts are `builder_smoke`, `candidate`, `pilot`, or `audit_only`; no live artifact
with both `evidence_class=confirmatory` and `reportable=true` was found.

This was a read-only audit. No confirmatory cell, pilot shard, compiler, or input
manifest was run or changed.

Status vocabulary: `verified live` means checked in this checkout (code, test, or
machine-readable artifact); `specified only` means registered in a plan/config but not
executed; `blocked` means an explicit gate or implementation gap prevents the claim;
`absent` means the required artifact is not present.

## Claim-to-evidence matrix

| Claim / protocol item | Evidence path(s) | Status | Safe manuscript wording |
|---|---|---|---|
| Study object is trace-driven static allocation, not an end-to-end coding-agent benchmark | `docs/PLAN.md:135-147`; `docs/DATA_FLOW_FINAL_CONFIRMATORY_V2.md:95-97` | verified live | “The study evaluates oracle-footprint, trace-driven static allocation.” Do not claim patch correctness, throughput, latency, or productivity. |
| D1 bundle model and functional-demand equivalence `pi_i(a_i)=D_i` | `docs/PLAN.md:158-180, 280-290`; `artifact/results/d1_closure/d1_closure_report.json` | verified live (builder smoke only) | “The builder-smoke closure structurally checks equivalence.” Do not call the two smoke manifests confirmatory workloads. |
| Common harness, evaluator, canonical JSONL provenance | `docs/PLAN.md:120-129`; `artifact/pact_artifact/coordination/{runner.py,evaluator.py,trace/}` | verified live | “Methods share the coordination contract and common evaluator.” This is implementation evidence, not a method-effect result. |
| Six primary methods: `independent_choice`, `fixed_order_greedy`, `conflict_aware_greedy`, `central_greedy`, `ilp`, `pact` | `artifact/pact_artifact/coordination/methods/__init__.py`; `artifact/configs/runtime_protocol_v5.yaml` | verified live | “Six primary methods are implemented and registered.” No ranking or outcome claim is supported. |
| Four ablations: `pact_no_prices`, `pact_congestion_only`, `pact_conflict_only`, `pact_log_linear` | same registry; `artifact/pact_artifact/coordination/methods/pact.py:209-255` | verified live | “Four pre-specified ablations are implemented and registered.” Their empirical comparisons remain unrun. |
| Frozen cost convention uses one unordered-pair enumeration weighted by `2 gamma` | `docs/PLAN.md:292-312`; `docs/THEORY_IMPLEMENTATION_MAP.md:24`; `artifact/pact_artifact/coordination/evaluator.py`; ILP objective in `methods/ilp.py` | verified live (code/tests) | “The implementation uses the registered normalized modeled-cost convention.” Do not infer a physical time unit. |
| Theorem-to-implementation mapping and theory gates | `docs/THEORY_IMPLEMENTATION_MAP.md`; `artifact/tests/game/`; `artifact/tests/coordination/test_methods.py` | blocked for full gate | 68 game tests plus 265 subtests and 82 coordination/protocol/analysis tests passed in this environment; the Hypothesis property gate could not collect because `hypothesis` is unavailable. Say “mapped and partially executable-tested,” not “all theorem gates pass.” |
| Gamma, seeds, repetitions, and runtime v5 | `artifact/configs/runtime_protocol_v5.yaml`; file SHA-256 `673e434128dd87ed280b8dcadce41aa0bb49e5bda963a0a486b97df222cfef1f`; effective protocol checksum `3880dd9444ea1d641f31d3ee240febe167530bfe05c46b86353226a1b88e13b3` | verified live (spec only) | “Runtime v5 registers `gamma=1.0`, sensitivity `{0.25,4.0}`, six seed slots, and six repetitions.” No executed v5 results exist. |
| Cell counts 181 / 325 / 648 / 973 | `manuscript/plans/2026-09-19-runtime-v5-manuscript.vi.md:66-69`; `artifact/pact_artifact/coordination/protocol.py:611-653`; `artifact/tests/coordination/test_ilp_compact.py:122-140` | mixed: 973 verified live; 181/325/648 specified only and blocked | A live v5 probe and tests produce 973 total cells with one ILP cell. The 181 pilot, 325 primary, and 648 sensitivity counts are registered formulas, not completed run counts. The lock materializer has no `--methods primary|all` selector, so the subset locks are not yet executable as specified. |
| Primary estimand and 10% SESOI | `docs/PLAN.md:513-517, 739-750`; `docs/DATA_FLOW_FINAL_CONFIRMATORY_V2.md:89-94` | specified only | “The registered estimand is PACT versus IndependentChoice at `gamma=1.0`; the 10% threshold is pre-registered.” Do not report an observed effect. |
| Repository-level bootstrap, 10,000 samples, seed 2027, 95% interval | `artifact/configs/runtime_protocol_v5.yaml:19-25`; `docs/PLAN.md:751-762` | specified only | “Inference will use the registered repository-level bootstrap.” No bootstrap summary or interval is available. |
| ILP exact-reference policy | `artifact/configs/runtime_protocol_v5.yaml`; `artifact/interaction_graph_v3/workload_revision_v3/runtime-confirmatory-v4_budget_calibration_20260918/decision.json`; `docs/DATA_FLOW_FINAL_CONFIRMATORY_V2.md:99-113` | verified live (policy/audit smoke only) | “Exact-reference analysis admits only `N<=16` rows with verified `OPTIMAL` proof and reportable allocation; `N=32` is budgeted diagnostic evidence.” The smoke is not a method outcome. |
| Candidate manifests, checksums, H/G release | `artifact/interaction_graph_v3/workload_revision_v3/benchmark_package_highs_v1_20260917/package_manifest.json`; `release/manifest_index.parquet`; `runlists/report.json` | verified live (candidate/audit) | “A checksummed 9,261-manifest candidate package and disjoint audit runlists exist.” Do not promote candidate manifests to confirmatory. |
| Confirmatory manifest freeze and compiler output | `docs/DATA_FLOW_FINAL_CONFIRMATORY_V2.md:167-184`; `artifact/interaction_graph_v3/.../package_manifest.json` (`confirmatory_execution=NOT_RUN`) | blocked / absent | “Confirmatory compilation and execution remain pending.” A new `freeze_lock.json`, confirmatory index, sealed gate inputs, and confirmatory shards were not found in this checkout. |
| Pilot readiness and gate | `docs/protocol/static_allocation_v1/PILOT_EXECUTION_READINESS.json`; `artifact/interaction_graph_v3/workload_revision_v3/runtime-confirmatory-v3_resource_smoke_20260918/{decision,handoff,resource_smoke_report}.json` | blocked | Readiness is `BLOCKED_POST_MERGE_REVALIDATION_REQUIRED`; latest resource smoke is explicitly pre-merge/provisional, and the pilot gate is not run. Do not call pilot output confirmatory or reportable. |
| Evidence-class/reportable guard | `artifact/pact_artifact/analysis.py:698-717`; `artifact/configs/runtime_protocol_v5.yaml`; live reports above | verified live (guard), absent (eligible rows) | “Only rows with `evidence_class=confirmatory` and `reportable=true` may populate tables/figures.” No such result rows were found. |
| Results and generated manuscript artifacts | `artifact/results/` contains only `d1_closure/d1_closure_report.json` plus two builder-smoke manifests; `artifact/results/{episode_level,statistics,final}` are empty; `manuscript/generated/` and `manuscript/figures/generated/` are absent | absent | Keep Results schema-only/result-free. Do not insert smoke, pilot, projected, or illustrative values. |
| Current manuscript claim boundary | `manuscript/main.tex:246-280, 292-307` | verified live (safe scaffold) | The current text correctly states the v5 design, exact-reference restriction, evidence gate, and result-free Results section. It must remain result-free until sealed confirmatory descendants exist. |

## Runtime and protocol consistency blockers

1. `runtime_protocol_v5.yaml` is present and loadable, but the checked-in benchmark
   package is an older candidate/audit package whose embedded report uses
   `runtime-confirmatory-v2`; package metadata says `confirmatory_execution=NOT_RUN`.
   These are different evidence generations and must not be merged in prose.
2. The v5 config sets `sample_size_adaptation.k_max: 80`, while the active data-flow
   and decision record specify repository expansion `20 -> 40` only. The discrepancy
   needs a protocol/governance decision before freezing v5 inputs.
3. `docs/protocol/static_allocation_v1/decision_record.json` remains
   `PROPOSED_FOR_TEAM_FREEZE`; `docs/DATA_FLOW_FINAL_CONFIRMATORY_V2.md` is a proposed
   freeze candidate. They do not open the confirmatory execution gate.
4. The v5 cell-plan materializer currently enumerates all ten methods and exposes no
   `--methods primary|all` selector. Consequently, the registered 181-cell pilot
   lock and 325/648 confirmatory locks have not been materialized.
5. Full theorem-property execution is blocked in this environment by the missing
   `hypothesis` dependency; no claim of a complete theory-gate pass is safe.

## Audit verdict for manuscript v1

**Scoped implementation/specification: supported.** **Pilot-ready: blocked.**
**Confirmatory-ready: no.** **Reportable empirical results: none.**

Safe content is limited to the static-allocation model, registered methods/ablations,
implementation contract, theorem map with the stated test limitation, and the frozen
analysis policy. The primary effect, bootstrap interval, method comparison, ILP
optimality-gap distribution, and any generated table/figure remain unavailable.
