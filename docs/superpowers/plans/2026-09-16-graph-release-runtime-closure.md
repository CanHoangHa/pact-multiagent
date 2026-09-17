# Graph Release Rebinding, Labels, Closure Validation, and ILP Runtime Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task with verification checkpoints.

**Goal:** Rebind the mutable candidate-v3 manifests to the official raw-DAG G, standardize active artifact labels, close the full H/G/D_i/A_i validation surface, harden ILP/CBC truthfulness and supervision, and create four disjoint execution runlists without touching confirmatory-v3.

**Architecture:** Keep data construction immutable and separate from release materialization. A candidate-only rebind builder will rewrite candidate-v3 transactionally after capturing old checksums; a read-only validator will independently recompute H/G/D_i/A_i and manifest closure. Runtime status handling remains inside the ILP method/trace boundary, while runlist generation only partitions manifest paths and never invokes allocation.

**Tech Stack:** Python 3, dataclasses, pathlib, JSON/JSONL, Parquet/pyarrow, PuLP/CBC, pytest, existing `pact_artifact` coordination and benchmark modules.

**Spec:** `docs/superpowers/specs/2026-09-16-graph-release-rebind-labels-validator-ilp-design.md`

## Global Constraints

- Do not modify or regenerate the task pool, episodes, H, G, D_i/A_i, or `artifact/configs/parameters.yaml`.
- Candidate-v3 may be rebound only after an old/new checksum audit is captured; confirmatory-v3 files, index, shards, checksums, and `NOT_RUN` status are immutable.
- Keep manifest schema v2, retain `manifest.seed` and `manifest.activation_order` as construction provenance, and use explicit `RuntimeRunSpec` controls operationally.
- G remains `COCHANGE-only`; IMPORT/CALL/COVERAGE are not added.
- Do not run an allocation method on confirmatory-v3 or on the rebound candidate release during construction/validation.
- JSONL events remain canonical raw artifacts; headline metrics come from the common evaluator.
- Every production-code behavior change starts with a failing focused test and is verified before refactoring.
- Before any commit, run the repository's pytest-equivalent `make test` command and `git diff --check`; do not reset or checkout away dirty worktree changes.

### Task 1: Add a candidate-only graph rebind builder

**Files:**
- Create: `artifact/pact_artifact/data/benchmark/concurrent_swe/rebind_manifest_graph.py`
- Create: `artifact/scripts/rebind_candidate_manifest_graph.py`
- Modify: `artifact/pact_artifact/data/benchmark/concurrent_swe/validate_manifest_release.py`
- Test: `artifact/tests/test_manifest_graph_rebind.py`

**Interfaces:**
- `rebind_candidate_release(source_dir: Path, target_graph_dir: Path, output_dir: Path, *, audit_path: Path) -> dict[str, object]`
- `rebind_manifest(manifest: EpisodeManifest, graph: Mapping[str, float], *, graph_provenance: str) -> EpisodeManifest`
- `assert_candidate_target(path: Path) -> None`, which raises before any write when the target is confirmatory-v3.

- [ ] **Step 1: Write the failing tests.** Assert that a candidate manifest keeps episode ID, task IDs, topology, demands, candidates, construction seed/order, and parameters checksum while replacing the embedded interaction provenance/weights. Assert that confirmatory-v3 is rejected before writing. Assert that the report contains old/new checksums and old/new G references.
- [ ] **Step 2: Run the focused tests and verify the expected failure.**

  Run: `python -m pytest artifact/tests/test_manifest_graph_rebind.py -q`

  Expected: FAIL because the rebind interfaces do not yet exist.
- [ ] **Step 3: Implement the pure manifest rebind.** Load the official raw-DAG graph release and resolve the episode-local interaction view without changing task selection or topology. Preserve construction provenance separately from runtime controls. Use canonical LF serialization for new checksums.
- [ ] **Step 4: Implement transactional candidate materialization.** Capture the current candidate index and file checksums first, write the rebound release into a staging directory, validate every new manifest, write a new index/shard report, then replace only the candidate-v3 files. Refuse any confirmatory-v3 target. Preserve the historical validation report and write a separate rebind audit.
- [ ] **Step 5: Run focused tests and a dry-run against candidate-v3.**

  Run: `python -m pytest artifact/tests/test_manifest_graph_rebind.py artifact/tests/test_manifest_checksum_views.py -q`

  Then run the script with `--dry-run` against `artifact/interaction_graph_v2/workload_revision_v2/episode_manifests_candidate_v3_20260916` and the official G directory. Expected: tests PASS, dry-run reports all source files and no confirmatory target.
- [ ] **Step 6: Materialize candidate-v3 only after the dry-run report is inspected.** Write the old/new checksum audit and verify confirmatory-v3 index/file hashes are unchanged.

### Task 2: Introduce the canonical artifact-label contract

**Files:**
- Create: `artifact/pact_artifact/data/benchmark/concurrent_swe/artifact_labels.py`
- Create: `artifact/scripts/audit_artifact_labels.py`
- Modify: `artifact/scripts/build_raw_dag_cochange_release.py`
- Modify: `artifact/pact_artifact/data/benchmark/concurrent_swe/audit_workload_inputs.py`
- Test: `artifact/tests/test_artifact_labels.py`

**Interfaces:**
- `ArtifactLabels(artifact_role: str, evidence_class: str, validation_status: str, freeze_status: str, execution_status: str, supersedes: str | None)`
- `validate_labels(labels: ArtifactLabels) -> None`
- `canonical_labels(payload: Mapping[str, object]) -> ArtifactLabels`
- `audit_label_inventory(root: Path) -> dict[str, object]`

- [ ] **Step 1: Write failing tests** for valid official frozen graph labels, valid frozen confirmatory input labels with `NOT_RUN`, invalid `confirmatory` plus `UNFROZEN` combinations, and deterministic legacy mappings such as `FROZEN_CANDIDATE -> evidence_class=candidate, freeze_status=FROZEN`.
- [ ] **Step 2: Run `python -m pytest artifact/tests/test_artifact_labels.py -q` and verify it fails.**
- [ ] **Step 3: Implement the label dataclass, vocabulary validation, and legacy mapping without rewriting historical artifact files.**
- [ ] **Step 4: Update newly generated reports and the rebind report to emit canonical labels.** Keep old reports byte-identical; write a migration inventory sidecar.
- [ ] **Step 5: Run focused label/audit tests and the label inventory script.** Expected: no ambiguous labels in active v3 artifacts and historical files are reported as mapped, not mutated.

### Task 3: Add the top-level H/G/D_i/A_i and release closure validator

**Files:**
- Create: `artifact/pact_artifact/data/benchmark/concurrent_swe/validate_pipeline_closure.py`
- Create: `artifact/scripts/validate_pipeline_closure.py`
- Modify: `artifact/pact_artifact/data/benchmark/concurrent_swe/validate_manifest_release.py`
- Test: `artifact/tests/test_pipeline_closure_validator.py`

**Interfaces:**
- `validate_h_closure(inputs: WorkloadInputs) -> DomainValidation`
- `validate_g_closure(inputs: GraphInputs) -> DomainValidation`
- `validate_demand_closure(inputs: WorkloadInputs) -> DomainValidation`
- `validate_candidate_closure(inputs: WorkloadInputs) -> DomainValidation`
- `validate_manifest_release(inputs: ReleaseInputs) -> DomainValidation`
- `validate_pipeline(inputs: PipelineInputs) -> dict[str, object]`

- [ ] **Step 1: Write mutation-fixture tests** for one broken H edge, one missing G endpoint, one future ancestry event, one D_i task mismatch, one A_i topology mismatch, one routability mismatch, one duplicate manifest checksum, and one cross-shard duplicate.
- [ ] **Step 2: Run `python -m pytest artifact/tests/test_pipeline_closure_validator.py -q` and verify the fixtures fail against the missing orchestrator.**
- [ ] **Step 3: Implement H closure from the frozen task/episode inputs:** node identity, edge uniqueness/symmetry, counts, episode membership, and reconstructed metrics.
- [ ] **Step 4: Implement G closure:** resource endpoint membership, canonical edge order, no self-loop, finite/nonnegative weight, source shard completeness, raw-DAG ancestry policy, and future ancestry count.
- [ ] **Step 5: Implement D_i/A_i closure:** task membership, demand identity, topology product, candidate projection, candidate uniqueness, and routability recomputation.
- [ ] **Step 6: Implement manifest/release closure:** index/file/canonical checksum views, exhaustive/disjoint shards, parameter checksum, G binding, label consistency, and source episode/task identity.
- [ ] **Step 7: Run the validator read-only against the rebound candidate release and existing confirmatory-v3 inputs.** It may inspect confirmatory-v3 but must not execute allocation or modify it. Expected: structured domain results and independent `execution_status=NOT_RUN`.

### Task 4: Complete ILP/CBC status, supervision, identity, and trace semantics

**Files:**
- Modify: `artifact/pact_artifact/coordination/methods/ilp.py`
- Modify: `artifact/pact_artifact/coordination/trace/events.py`
- Modify: `artifact/pact_artifact/coordination/trace/schema.py`
- Modify: `artifact/pact_artifact/coordination/trace/writer.py`
- Modify: `artifact/pact_artifact/coordination/evaluator.py`
- Test: `artifact/tests/coordination/test_ilp_runtime_config.py`
- Test: `artifact/tests/coordination/test_runtime_protocol.py`
- Test: `artifact/tests/coordination/trace/test_canonical_trace.py`

**Interfaces:**
- `map_cbc_result(*, raw_status: str, timed_out: bool, incumbent_objective: float | None, bound: float | None, solution_verified: bool) -> SolverResult`
- `supervise_process(process: subprocess.Popen[bytes], *, deadline: float, kill_tree: bool = True) -> ProcessOutcome`
- `cbc_identity(solver: pulp.LpSolver) -> SolverIdentity`
- `solver_allocation_is_reportable(result: SolverResult) -> bool`

- [ ] **Step 1: Write failing status tests** for optimal with proof, timeout with verified incumbent, timeout without incumbent, infeasible, unbounded, unavailable, and error. Assert timeout incumbent is never optimal and no-incumbent timeout is non-reportable.
- [ ] **Step 2: Run the focused ILP tests and verify the new status tests fail.**
- [ ] **Step 3: Implement status/solution separation and conservative bound/gap derivation.** Only proven optimality may produce `OPTIMAL` or set an optimal best bound.
- [ ] **Step 4: Write failing supervision tests** for process-tree termination, `process_gone`, taskkill exception handling, and orphan detection; then implement the smallest process-tree supervisor.
- [ ] **Step 5: Write failing identity/trace tests** requiring PuLP distribution/module versions, CBC path/version/SHA, limits, seeds, threads, gap, raw/canonical statuses, termination source, objective/bound/gap, and solver/process times; implement fields through the existing canonical JSONL event path.
- [ ] **Step 6: Run only focused tests and the smallest candidate/synthetic N=4 integration probe.** Do not run confirmatory-v3 and do not use performance outcomes to change protocol parameters.

### Task 5: Generate and validate four two-physical-shard runlists

**Files:**
- Create: `artifact/scripts/materialize_audit_v2_runlists.py`
- Create: `docs/runlists/shard-01.txt`
- Create: `docs/runlists/shard-02.txt`
- Create: `docs/runlists/shard-03.txt`
- Create: `docs/runlists/shard-04.txt`
- Create: `artifact/interaction_graph_v3/workload_revision_v3/runlist_audit_v1_20260916/runlist_report.json`
- Test: `artifact/tests/test_audit_v2_runlists.py`

**Interfaces:**
- `build_runlists(physical_shards: Sequence[Path], output_dir: Path) -> dict[str, object]`
- `validate_runlists(runlists: Sequence[Path], *, expected_count: int) -> dict[str, object]`

- [ ] **Step 1: Write failing tests** for the deterministic mapping `00+04`, `01+05`, `02+06`, `03+07`, expected counts `258,257,257,257`, individual manifest paths, exhaustive union, and no duplicate manifest IDs/checksums.
- [ ] **Step 2: Run `python -m pytest artifact/tests/test_audit_v2_runlists.py -q` and verify it fails.**
- [ ] **Step 3: Implement path extraction from each physical shard's JSONL records.** Do not treat a physical shard file itself as one manifest; write one path per non-comment line in each runlist using UTF-8 LF bytes.
- [ ] **Step 4: Emit the runlist report with source shard checksums, manifest counts, union/disjoint checks, and release/index checksum binding.**
- [ ] **Step 5: Run the focused runlist tests and `check_setup.py --manifest-list` in read-only preflight mode.** Do not call `run_slice.py`.

### Task 6: Verification checkpoint

- [ ] Run focused tests for Tasks 1–5 with a workspace-local pytest base directory.
- [ ] Run the complete test command represented by the repository Makefile (`python -m pytest` in this Windows environment); record only real test outcomes and preserve unrelated pre-existing failures.
- [ ] Run `git diff --check` and inspect `git status --short`.
- [ ] Verify old candidate historical reports and all confirmatory-v3 files/index checksums are unchanged except for explicitly allowed candidate-v3 rebind outputs.
- [ ] Do not commit until the user reviews the generated release/report paths and the verification output.
