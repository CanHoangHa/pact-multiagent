# Plan: raw-DAG G release, H/D_i/A_i closure, and artifact labels

> **For the implementer:** Execute this plan task-by-task. Keep all existing task-pool, episode, H, G, D_i/A_i, parameter, candidate-v3, and confirmatory-v3 bytes immutable. Do not invoke an allocation method.

**Goal:** Follow the static trace-driven allocation scope recorded by `origin/audit-v2` at `38c603068b515deeda7c08c679a61b937454408e`, publish a new COCHANGE-only G release reconstructed from the original Git DAG, independently close H/D_i/A_i audits, and define a migration path for one artifact-label vocabulary.

**Design:** Add raw-DAG extraction as an explicit mode to the existing temporal extractor, materialize into a new versioned release directory, and validate the produced rows from the original DAG before writing the PASS/FROZEN release report. Add a read-only workload-input closure auditor that recomputes H from target files and D_i/A_i from the frozen node/demand definitions. Record the label standardization as a plan and contract; do not rewrite historical reports or frozen release bytes.

**Reference contract:** `origin/audit-v2` remains the protocol reference for trace-driven static allocation, common manifests/evaluator, and disjoint manifest shards. The current data scope is 2,999 SWE-Smith tasks, 64 repositories, 1,029 episodes, and G=COCHANGE-only over file resources. IMPORT/CALL/COVERAGE remain future extensions.

## Task 1: Add tested raw-DAG extraction and build the new G release

**Files:**
- Modify: `artifact/pact_artifact/data/benchmark/concurrent_swe/reextract_cochange_temporal.py`
- Add: `artifact/tests/test_raw_dag_graph_release.py`
- Add: `artifact/scripts/build_raw_dag_cochange_release.py`
- Add: `artifact/interaction_graph_v3/workload_revision_v3/cochange_graph_production_v3_dag_20260916/`

1. Write unit tests proving the extractor passes `--no-replace-objects` in raw-DAG mode, preserves the existing replacement-aware default, and computes the expected edge/marginal/Jaccard values on a temporary Git repository.
2. Add an explicit `git_history_policy` argument. Its raw-DAG value must be visible in the report and must never silently fall back to replacement-aware history.
3. Build the new release from the immutable episode/H scope and extraction manifest. Store temporal evidence, edge rows, resource inventory, repository support, and a report under the new v3 directory. Set `G=COCHANGE-only`, raw DAG policy, ancestry-zero future evidence, `status=PASS`, `evidence_class=official`, `freeze_status=FROZEN`, and `execution_status=NOT_RUN` only after independent row-level audit passes.
4. State in the report that existing candidate/confirmatory v2/v3 manifests remain bound to their original G and are not rewritten. The new G is a released graph input for a future manifest release, not a request to execute confirmatory-v3.
5. Test the release report and output checksums, and verify the old G and v3 manifest checksums are byte-identical before and after the build.

## Task 2: Independently audit H, D_i, and A_i

**Files:**
- Add: `artifact/pact_artifact/data/benchmark/concurrent_swe/audit_workload_inputs.py`
- Add: `artifact/scripts/audit_workload_inputs.py`
- Add: `artifact/tests/test_workload_input_audit.py`
- Add: `artifact/interaction_graph_v3/workload_revision_v3/workload_input_closure_audit_v1_20260916/`

1. Write pure-function tests for H node identity, H edge reconstruction, episode metric reconstruction, D_i derivation, and A_i topology/product closure, including mutation fixtures that must fail.
2. Recompute episode H from normalized target-file sets, including edge set, `m/q/delta/rho`, degree/component metrics, task/repository/base identity, and duplicate/missing task checks.
3. Recompute D_i from the H node source (`target_files`, `FAIL_TO_PASS`, `PASS_TO_PASS`) and compare every stored demand, including counts and demand hash.
4. Recompute A_i using the declared workspace replicas, worker multipliers, rounding rule, and lexicographic product. Compare every candidate row’s topology, count, generation metadata, placement list, and demand hash.
5. Write a read-only closure report with per-domain PASS/FAIL, exact input checksums, failure samples, and no execution status change. Do not relabel or regenerate the candidate source artifacts.

## Task 3: Standardize artifact labels by plan and contract

**Files:**
- Add: `docs/plans/2026-09-16-artifact-label-standardization.md`
- Later implementation (separate approved task): `artifact/pact_artifact/data/benchmark/...` label normalizer and schema tests.

1. Inventory current uses of `schema`, `evidence_class`, `status`, `freeze_status`, `execution_status`, `artifact_role`, and supersession fields across task pool, episodes, H, G, D_i/A_i, manifests, audits, and pilot outputs.
2. Define one vocabulary with orthogonal axes: `artifact_role`, `evidence_class`, `validation_status`, `freeze_status`, `execution_status`, and `supersedes`. Explicitly map legacy values such as `FROZEN_CANDIDATE`, `candidate`, `confirmatory`, `audit_only`, and `builder_smoke` without rewriting immutable historical files.
3. Require every future report to carry label schema/version, input/output checksums, provenance policy, and execution status. Reject ambiguous combinations such as `status=PASS` without a validation axis or a frozen artifact marked executable.
4. Use sidecar normalized metadata plus a supersession map for existing artifacts. The migration must not mutate release v3 bytes/checksums and must not silently reinterpret `manifest.seed` or `manifest.activation_order` as runtime controls.
5. Add acceptance tests and a migration checklist; implementation and any relabeling remain a separate change after this plan is reviewed.

## Verification

- Run focused raw-DAG and workload-audit tests.
- Run the relevant existing graph/manifest tests without confirmatory execution.
- Run `make test` and record any pre-existing environment failures separately.
- Run `git diff --check` before handoff.
- Confirm no allocation method was called and confirmatory-v3 remains `NOT_RUN`.

## Execution record (2026-09-16)

- Task 1 completed: raw-DAG G release is at `artifact/interaction_graph_v3/workload_revision_v3/cochange_graph_production_v3_dag_20260916/`; it reports 1,135 resources, 16,170 edges, 64 repositories, `future_ancestry_events=0`, `evidence_class=official`, `freeze_status=FROZEN`, and `execution_status=NOT_RUN`.
- Task 2 completed: `workload_input_closure_audit.json` reports PASS for H (25,806 source nodes, 826,744 edges, 1,029 episode closures), D_i (2,952 tasks), and A_i (122,184 rows).
- Task 3 completed as a plan: `docs/plans/2026-09-16-artifact-label-standardization.md`; historical reports and release bytes were not rewritten.
- Focused graph/input tests: PASS.
- Full equivalent of Make target (`python -m pytest`): 1,067 passed, 1 skipped, 3 pre-existing Merge-Bench disk-safety failures.
