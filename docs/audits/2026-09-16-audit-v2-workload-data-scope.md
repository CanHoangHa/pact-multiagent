# audit-v2 workload/data scope review

Repository: `F:/Paper/pact-multiagent`. Review date: 2026-09-16.
Reviewed remote after `git fetch origin audit-v2`: `38c603068b515deeda7c08c679a61b937454408e`.
Local `audit-v2` is still `f947d5988156dfee092d89afe2fcf550dc02b065`; current branch is `feature/fetch-data`, HEAD `292f2af9e920c2bef0a0b1917e8bb00fe2eecdb2`.
No checkout, merge, cherry-pick or personal reassignment was performed.

## What changed in the commits

Commit `f947d5988` (2026-09-14, “Update handoff”) adds HANDOFF §0 for a four-person run team. It describes the submission as trace-driven static allocation, replaces coding-agent performance claims with modeled allocation quantities, and assigns disjoint manifest shards rather than methods. Each shard owner runs all six primary methods and four additional ablation arms. Suggested secondary checks are run lead, solver, provenance and results. This is experiment execution ownership, not a transfer of algorithm or graph implementation ownership.

Commit `38c603068` (2026-09-14, “freeze parameters”) explicitly changes the workload/data entry in HANDOFF §4:

- Before: “frozen task pool, delay calibration and checksums; the D1 builder already separates recent demand history from the older interaction-evidence window”.
- After: “frozen SWE-Smith task pool, H/G provenance and checksums; the static delay parameters are already decided by PLAN Decision P1”.

It removes empirical delay calibration from the static-study prerequisites and moves parameter-freeze verification to the run lead. PLAN §3.4 records dimensionless declared coefficients; TravisTorrent does not fit or justify them in this study.

## Current responsibility boundaries

- Workload/data owns the frozen SWE-Smith task pool, workload H, interaction G, provenance/checksum evidence and manifest inputs. Its package boundary is `pact_artifact/data/`. Demands, candidate placements and input closure belong to the data handoff; they are not baseline algorithms.
- Core integration owns contracts, adapter, runner, resource IDs, budgets and canonical event vocabulary under `coordination/`.
- Optimization owns solver environment/availability. The audit-v2 handoff assumes method semantics are already implemented; CBC/ILP algorithm changes are not assigned to workload/data.
- Evaluation owns applying the common analysis/rendering pipeline to completed cells. The run lead owns the final parameter binding and release/run coordination.
- During execution, shard owners run every method on their assigned frozen inputs. A suggested “solver check” or “provenance check” is a secondary role, not a method-specific shard.

The documents identify workstreams and suggested numbered people, not the current user's name or personal shard. The association of `feature/fetch-data` with workload/data is a branch/task-context inference. The current user explicitly requested G certification; this session does not assign that user CBC repair, experiment execution or every remaining data-workstream task.

## Differences between the historical handoff and current data

HANDOFF §0.1 describes a recent demand-commit window and an older disjoint cochange window for the historical D1 builder. The current SWE-Smith path constructs H from frozen task target files and G from Git history reachable from the pinned base commit. These are distinct sources, but no disjoint-window or statistical-independence claim follows automatically. The local PLAN amendment Decision P2 (2026-09-16) records Jaccard weights and ancestry-authoritative admissibility. That amendment is not present in the inspected remote audit-v2 commit and is still part of the dirty worktree.

HANDOFF §0.2 proposes four runlists. The existing confirmatory-v3 release contains eight immutable shards. This review preserves those shards and makes no assumption about which user will run which shard.

Historical HANDOFF statements about unavailable CBC and builder-smoke-only manifests describe the state of that commit, not current local readiness. The current runtime controls remain unfrozen and confirmatory execution stays NOT_RUN.

## G promotion contract

A successful promotion would certify G by a new external freeze lock referencing the existing graph bytes. The historical G report must retain `evidence_class=candidate` because confirmatory-v3 binds its exact checksum. A successful lock's `evidence_class=confirmatory` and `artifact_role=interaction_graph_input` would apply only to G; upstream task-pool/episode bookkeeping and performance traces would not be relabelled.

Audit scope is full resource/edge/weight/temporal rederivation and G binding in existing confirmatory manifests. It does not certify the whole experiment protocol, execute a method, establish H/G statistical independence or finish all D1/H/routability/statistical gates.

Sources: fetched `origin/audit-v2:docs/HANDOFF.md` §§0.1–0.2, 2.2, 3–4; `origin/audit-v2:docs/PLAN.md` §§3.4, 6.1; commit diffs `git show f947d5988 -- docs/HANDOFF.md` and `git show 38c603068 -- docs/HANDOFF.md docs/PLAN.md`; current local `docs/PLAN.md` Decision P2 and the immutable v3 freeze report.

## Actual promotion outcome

Promotion is BLOCKED_PENDING_GIT_HISTORY_POLICY. No official freeze lock was created.

The full graph audit verifies all 16,170 rows against the effective Git history used by the existing extractor. That view passes, including all 171 timestamp anomaly events. However, the `chardet/chardet` cache contains `refs/replace/0526d2e0dfd284a064868d1e865801e047c1b545`, pointing to replacement object `ead5ee99b7facfa4358ff492056632d024d2007d`. The replacement adds a parent to a root commit: effective ancestry has 385 commits, whereas the original DAG has 382. Two additional commits contribute 361 edge-evidence mentions outside raw ancestry, and 265 existing edge weights differ when reconstructed from the original DAG. Edge support itself does not disappear. This is a history/provenance policy issue, not CRLF or random-seed behavior.

The new strict reader deliberately uses `git --no-replace-objects`; the historical extractor uses Git's default replacement-aware view. The current Decision P2 does not specify replacement-ref admissibility or pin this replacement state. Therefore the raw-DAG gate fails; this review does not reinterpret effective-history validation as proof of raw ancestry. Certifying the current graph would require an explicit scientific decision to admit and freeze grafted history; reconstructing G from the original DAG would require authority to create new scientific inputs/releases. Neither decision is inferred from a request to change a candidate label.

Read-only validation of confirmatory-v3 verifies all 1,029 embedded G views and their canonical/LF checksums. Its index SHA-256 remains `9a2f12f28c7c831674e8ebe51b997ebbeaa0a8ae6c40b11815008aa346b4d18d`. All task-pool/episode/H/G/demand/candidate/parameter artifacts and candidate/confirmatory-v2/v3 release trees hashed before and after the audit were unchanged. Confirmatory execution remains NOT_RUN.

Final focused tests: 26 passed, including successful by-reference publication on synthetic input, overwrite refusal and execution-status refusal. The earlier full Windows `make test` equivalent run (before the final two freeze-publication tests were added): 3 failed, 1,056 passed, 1 skipped, 281 subtests passed. All three failures are the unchanged Merge-Bench v2 scheduler tests. A direct resource-guard diagnostic returns STOP_SCHEDULING / DISK_SAFETY_FLOOR with 10,878,795,776 free bytes against the configured 25 GiB floor. Scheduler/test files were not modified, no resource floor was bypassed, and no data was deleted.

Evidence directory: `artifact/interaction_graph_v2/workload_revision_v2/cochange_graph_official_freeze_v1_20260916/`. Despite the directory name, this is a failed promotion attempt, not an official release. It contains `graph_closure_audit.json`, `git_replacement_forensics.json` and `confirmatory_g_binding_audit.json`.
