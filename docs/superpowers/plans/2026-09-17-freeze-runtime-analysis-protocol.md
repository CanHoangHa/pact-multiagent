# Runtime and Analysis Protocol Freeze Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans (or superpowers:subagent-driven-development) to implement this plan task-by-task with verification checkpoints. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Freeze one explicit, hashed runtime and statistical-analysis protocol so every audit shard uses identical runtime controls, method semantics, evaluator rules, and analysis settings without operationally reading `manifest.seed` or `manifest.activation_order`.

**Architecture:** Add a small checked-in protocol document and a pure loader/validator. `RuntimeRunSpec` will be constructed only from that protocol plus an episode/method identity; the runner will record both protocol identity and construction provenance while never using the latter as a fallback. The common evaluator and analysis entry point will reject rows/configurations that do not carry the same protocol identity, while the existing `parameters.yaml`, task pool, episodes, H, G, D_i/A_i, and confirmatory-v3 remain untouched.

**Tech Stack:** Python 3, frozen dataclasses, YAML/JSON canonical serialization, SHA-256, pytest, existing `RuntimeRunSpec`, canonical JSONL trace writer, common evaluator, and `artifact/scripts/analyze.py`.

**Spec:** `docs/superpowers/specs/2026-09-16-graph-release-rebind-labels-validator-ilp-design.md`, `docs/03_IMPLEMENTATION_BLUEPRINT.md`, and the runtime/analysis contract in `origin/audit-v2:docs/HANDOFF.md`.

## Global Constraints

- Do not modify or regenerate the task pool, episodes, H, G, D_i/A_i, `artifact/configs/parameters.yaml`, candidate historical reports, or confirmatory-v3.
- Keep `manifest.seed` and `manifest.activation_order` as construction provenance only; production runtime controls must come from the explicit protocol and `RuntimeRunSpec`.
- Any manifest-based compatibility behavior must be selected by an explicit `--compatibility legacy-manifest` mode and must be rejected by the confirmatory preflight; no silent fallback is allowed.
- Use the same manifest, candidates, graph, parameters, budget, environment, method registry, and common evaluator for every method.
- Keep Agent, Coordinator, Environment, and Evaluator responsibilities separate; JSONL events remain the canonical raw artifact and headline metrics come only from the common evaluator.
- G remains COCHANGE-only; no IMPORT/CALL/COVERAGE behavior is added.
- Use these frozen protocol values unless an explicit protocol-review decision changes the protocol before implementation: protocol version `runtime-confirmatory-v1`, seed namespace `pact/runtime/confirmatory-v1`, seed slots `0..5`, six repetitions per `(episode, method, gamma cell)`, deterministic hash-shuffle activation order derived from `(namespace, episode_id, seed_slot, "activation")`, independent-choice tie resolution derived from `(runtime seed, task_id)`, gamma primary `1.0`, gamma sensitivity `[0.25, 1.0, 4.0]`, CBC backend `cbc`, internal solver limit `1.0` second, process limit `2.0` seconds, threads `1`, and relative gap `0.0`. These two CBC limits are the explicit engineering defaults to freeze; changing them requires changing the protocol artifact and its checksum before implementation, never tuning from performance results.
- The method registry is exactly six primary methods (`independent_choice`, `fixed_order_greedy`, `conflict_aware_greedy`, `central_greedy`, `ilp`, `pact`) and four ablations (`pact_no_prices`, `pact_congestion_only`, `pact_conflict_only`, `pact_log_linear`); registry order and names are hashed.
- Never run allocation on confirmatory-v3 during implementation or validation. All probes use synthetic or candidate/sensitivity N=4 inputs only.
- Every behavior change starts with a failing focused test. Before any commit, run the repository Makefile test equivalent and `git diff --check`; preserve unrelated pre-existing failures rather than hiding them.

---

### Task 1: Add the versioned protocol artifact and pure loader

**Files:**
- Create: `artifact/configs/runtime_protocol.yaml`
- Create: `artifact/pact_artifact/coordination/protocol.py`
- Test: `artifact/tests/coordination/test_runtime_protocol_contract.py`

**Interfaces:**
- `RuntimeProtocol` frozen dataclass with `protocol_version`, `seed_namespace`, `seed_slots`, `repetitions`, `activation_order_policy`, `tie_breaking_policy`, `primary_gamma`, `gamma_sweep`, `primary_methods`, `ablation_methods`, `ilp`, and `analysis` fields.
- `load_runtime_protocol(path: str | Path = DEFAULT_RUNTIME_PROTOCOL_PATH) -> RuntimeProtocol`.
- `RuntimeProtocol.file_checksum` and `RuntimeProtocol.checksum` properties.
- `RuntimeProtocol.seed_for(episode_id: str, seed_slot: int, purpose: str, method_id: str | None = None) -> int`.
- `RuntimeProtocol.activation_order(episode_id: str, task_ids: Sequence[str], seed_slot: int) -> tuple[str, ...]`.
- `RuntimeProtocol.validate_method(method_id: str) -> None` and `RuntimeProtocol.validate_gamma(gamma: float) -> None`.

- [ ] **Step 1: Write failing contract tests.** Verify the exact six primary and four ablation method registries and their order, six slots, six repetitions, gamma values, namespace/version, canonical checksum stability under mapping order, rejection of an unknown method/gamma/slot, and deterministic order that is a permutation of supplied task IDs.

  ```python
  protocol = load_runtime_protocol()
  assert protocol.primary_methods == (
      "independent_choice", "fixed_order_greedy", "conflict_aware_greedy",
      "central_greedy", "ilp", "pact",
  )
  assert protocol.ablation_methods == (
      "pact_no_prices", "pact_congestion_only", "pact_conflict_only",
      "pact_log_linear",
  )
  assert protocol.seed_slots == (0, 1, 2, 3, 4, 5)
  assert protocol.repetitions == 6
  assert protocol.activation_order("episode", ("a", "b", "c"), 0) == protocol.activation_order("episode", ("a", "b", "c"), 0)
  assert set(protocol.activation_order("episode", ("a", "b", "c"), 0)) == {"a", "b", "c"}
  ```

- [ ] **Step 2: Run the focused test and verify it fails.**

  Run: `python -m pytest artifact/tests/coordination/test_runtime_protocol_contract.py -q`

  Expected: FAIL because the protocol artifact and loader do not exist.

- [ ] **Step 3: Add the YAML protocol artifact.** Store this exact protocol payload, with YAML map ordering treated as irrelevant by the loader:

  ```yaml
  protocol_version: runtime-confirmatory-v1
  seed_namespace: pact/runtime/confirmatory-v1
  seed_slots: [0, 1, 2, 3, 4, 5]
  repetitions: 6
  activation_order_policy: hash_shuffle_v1
  tie_breaking_policy: task_local_sha256_v1
  primary_gamma: 1.0
  gamma_sweep: [0.25, 1.0, 4.0]
  primary_methods: [independent_choice, fixed_order_greedy, conflict_aware_greedy, central_greedy, ilp, pact]
  ablation_methods: [pact_no_prices, pact_congestion_only, pact_conflict_only, pact_log_linear]
  ilp:
    backend: cbc
    solver_time_limit_seconds: 1.0
    process_time_limit_seconds: 2.0
    threads: 1
    relative_gap: 0.0
    logical_solver_seed_policy: sha256_episode_slot_v1
  analysis:
    bootstrap_samples: 10000
    bootstrap_seed: 2027
    confidence_level: 0.95
    unit: repository
    primary_reference: independent_choice
    exact_reference_status: optimal
    exact_reference_requires_verified_proof: true
  ```

  Do not copy legacy `seeds`, `overlap_levels`, or timeout fields from `artifact/configs/experiments/main.yaml`.

- [ ] **Step 4: Implement canonical loading and validation.** Normalize only YAML-to-canonical-object representation for the protocol checksum. Reject duplicate methods, overlap between primary and ablation registries, a primary gamma absent from `parameters.yaml`'s declared sweep, invalid slot/repetition values, and solver limits where process time is not greater than internal solver time. Derive order with the existing SHA-256 seed derivation and a local `random.Random`; do not inspect a manifest in this module.

- [ ] **Step 5: Run the focused contract tests.** Expected: PASS, with a stable `file_checksum` and `checksum` printed by a temporary test assertion; no workload or release files are written.

### Task 2: Make `RuntimeRunSpec` construction protocol-driven

**Files:**
- Modify: `artifact/pact_artifact/coordination/runtime.py`
- Modify: `artifact/pact_artifact/coordination/adapter.py`
- Modify: `artifact/pact_artifact/coordination/runner.py`
- Modify: `artifact/pact_artifact/coordination/trace/events.py`
- Modify: `artifact/pact_artifact/coordination/trace/schema.py`
- Test: `artifact/tests/coordination/test_runtime_protocol.py`
- Test: `artifact/tests/coordination/trace/test_canonical_trace.py`

**Interfaces:**
- Add `RuntimeRunSpec.from_protocol(protocol: RuntimeProtocol, *, episode_id: str, task_ids: Sequence[str], method_id: str, gamma: float, seed_slot: int, solver_config: Mapping[str, Any] | None = None) -> RuntimeRunSpec`.
- Add `protocol_checksum` and `repetition_index` to `RuntimeRunSpec` and to `RunIdentity`.
- Keep `RuntimeRunSpec.to_json()`/`from_json()` backward-compatible only for explicitly versioned `runtime-v1`; production protocol loading requires `runtime-confirmatory-v1`.

- [ ] **Step 1: Add failing tests for construction.** Assert `from_protocol()` derives the seed and order from protocol inputs, sets the method/gamma/solver controls, rejects a slot outside `0..5`, rejects an unregistered gamma, and never reads or accepts a manifest seed/order argument.

- [ ] **Step 2: Add failing trace-identity tests.** Assert every first event carries protocol checksum/version, seed namespace, seed slot, repetition index, runtime order checksum, and the separate construction seed/order checksum; assert two different protocol checksums cannot be merged into one trace identity.

- [ ] **Step 3: Implement the factory and immutable fields.** Keep the existing `RuntimeRunSpec` validation for order/gamma/ILP fields. Copy solver settings into an immutable mapping. Set `effective_seed` from `protocol.seed_for(..., "method", method_id)` and `activation_order` from `protocol.activation_order(...)`. Preserve `manifest.seed` and `manifest.activation_order` only when `AllocationRunner.identity_for()` records provenance.

- [ ] **Step 4: Make adapter and runner enforce the boundary.** `adapt()` must require an explicit `RuntimeRunSpec` for the production path. `AllocationRunner` must reject a protocol mismatch, method mismatch, repetition mismatch, or gamma mismatch before invoking a method. Keep `adapt_legacy()` as the only explicit compatibility entrypoint and make its protocol label `legacy-compatibility-v1`.

- [ ] **Step 5: Update canonical trace schema and tests.** Preserve existing event schema fields, add protocol identity fields as required metadata, and ensure evaluator readers reject missing fields for `runtime-confirmatory-v1` while still parsing historical traces under their recorded schema version.

- [ ] **Step 6: Run focused tests.**

  Run: `python -m pytest artifact/tests/coordination/test_runtime_protocol.py artifact/tests/coordination/trace/test_canonical_trace.py -q`

  Expected: PASS; no confirmatory manifest is loaded by the tests.

### Task 3: Freeze method registry, tie-breaking, gamma cells, and repetitions at the runner boundary

**Files:**
- Modify: `artifact/pact_artifact/coordination/methods/__init__.py`
- Modify: `artifact/pact_artifact/coordination/methods/independent_choice.py`
- Modify: `artifact/pact_artifact/coordination/methods/greedy.py`
- Modify: `artifact/pact_artifact/pact.py`
- Modify: `artifact/pact_artifact/coordination/adapter.py`
- Test: `artifact/tests/coordination/test_method_registry_protocol.py`
- Test: `artifact/tests/coordination/test_methods.py`

**Interfaces:**
- Add `method_registry_checksum(protocol: RuntimeProtocol) -> str`.
- Add `iter_protocol_cells(protocol: RuntimeProtocol, *, episode_id: str) -> Iterator[ProtocolCell]`, where `ProtocolCell` contains method ID, gamma, seed slot, repetition index, and derived runtime seed.
- Keep all allocation implementations consuming the same `CoordinationInstance`; no method may read protocol YAML or filesystem state directly.

- [ ] **Step 1: Write failing registry/cell tests.** Assert the six primary names `independent_choice`, `fixed_order_greedy`, `conflict_aware_greedy`, `central_greedy`, `ilp`, `pact`; the four ablation names `pact_no_prices`, `pact_congestion_only`, `pact_conflict_only`, `pact_log_linear`; six slots; six repetitions; gamma primary/sensitivity separation; stable cell IDs; no duplicate `(episode, method, gamma, slot, repetition)`; and method registry checksum changes when registry order or name changes.

- [ ] **Step 2: Write failing tie-breaking tests.** Use equal-cost synthetic candidates to assert independent choice uses the task-local runtime seed, fixed-order uses the protocol order, central greedy uses weighted degree then task ID, and no method uses dictionary insertion order or manifest order implicitly.

- [ ] **Step 3: Implement the registry checksum and cell iterator.** Resolve method names only through `RUNNABLE_METHODS`; validate the registry against the protocol before a run starts. Generate `repetition_index` independently from `seed_slot` so repetitions cannot silently reuse an identical runtime identity.

- [ ] **Step 4: Route tie-breaking through runtime controls.** Keep game cost pure. Pass the runtime activation order into `CoordinationInstance`; pass the derived task-local seed into `IndependentChoice`; retain deterministic secondary keys for greedy methods. Do not change H/G/D_i/A_i or candidate generation.

- [ ] **Step 5: Run focused method tests and the synthetic cell matrix.** Expected: every synthetic method receives one identical instance/budget and produces a trace identity containing the same protocol checksum but method-specific cell identity.

### Task 4: Bind ILP controls and exact-reference semantics to the protocol

**Files:**
- Modify: `artifact/pact_artifact/coordination/methods/ilp.py`
- Modify: `artifact/pact_artifact/coordination/evaluator.py`
- Modify: `artifact/scripts/check_setup.py`
- Test: `artifact/tests/coordination/test_ilp_runtime_config.py`
- Test: `artifact/tests/coordination/test_evaluator.py`

**Interfaces:**
- Add `validate_solver_protocol(protocol: RuntimeProtocol, solver_identity: Mapping[str, Any]) -> None`.
- Add `solver_identity_checksum(identity: Mapping[str, Any]) -> str`.
- Preserve `solver_allocation_is_reportable()` as the gate for exact/reference use; a timeout incumbent is never an exact reference.

- [ ] **Step 1: Write failing tests.** Assert the ILP method receives only protocol-provided backend/time/threads/gap/seed settings, rejects ad-hoc CLI overrides, records protocol and solver identity checksums, and exposes exact-reference eligibility only for `solver_status == optimal` with verified proof.

- [ ] **Step 2: Implement protocol-to-`SolverConfig` conversion.** Build the existing explicit solver config from the protocol cell; keep process timeout greater than internal timeout. Do not read `artifact/configs/experiments/main.yaml`.

- [ ] **Step 3: Make evaluator semantics explicit.** Keep timeout rows with incumbents reportable as allocations but exclude them from optimality-reference statistics; exclude `TIMEOUT_NO_SOLUTION`, `UNAVAILABLE`, and unverified rows from exact-gap analyses. Record the exclusion reason in analysis input diagnostics.

- [ ] **Step 4: Extend setup preflight.** Require the protocol checksum, parameters file checksum, approved PuLP/CBC identity, and the assigned manifest-list binding. Reject imported PuLP/CBC identity mismatch rather than allowing a shard to run with an ambiguous environment.

- [ ] **Step 5: Run ILP/evaluator focused tests only on synthetic/candidate N=4.** No confirmatory allocation, no timing-based protocol tuning, and no changes to `parameters.yaml`.

### Task 5: Make CLI and runlist execution consume the frozen protocol

**Files:**
- Modify: `artifact/scripts/run_slice.py`
- Modify: `artifact/scripts/check_setup.py`
- Modify: `artifact/scripts/materialize_audit_v2_runlists.py`
- Create: `artifact/scripts/validate_runtime_protocol.py`
- Test: `artifact/tests/test_run_slice_protocol.py`
- Test: `artifact/tests/test_audit_v2_runlists.py`

**Interfaces:**
- Add required production CLI option `--protocol artifact/configs/runtime_protocol.yaml` to `run_slice.py` and `check_setup.py`.
- Add `--compatibility legacy-manifest` only for historical smoke runs; reject that mode when any input is confirmatory or when the caller requests reportable results.
- Add `validate_protocol_preflight(protocol_path: Path, manifest_paths: Sequence[Path], *, parameters_path: Path, runlist_path: Path | None) -> dict[str, object]`.

- [ ] **Step 1: Write failing CLI tests.** Assert production mode refuses missing protocol, refuses implicit `adapt_legacy`, refuses unregistered gamma/repetition/method cells, and fails before creating traces when protocol/parameters/manifest bindings disagree.

- [ ] **Step 2: Implement preflight before any runner invocation.** Load protocol, parameters, every manifest, and every planned output path; validate all cells before writing. Include protocol checksum, method registry checksum, parameters file/effective checksum, manifest checksum, release evidence class, and runlist checksum in the preflight JSON.

- [ ] **Step 3: Update runlist validation.** Keep the approved `00+04`, `01+05`, `02+06`, `03+07` physical-shard mapping, but require the runlist to declare which non-confirmatory/approved release it targets. Reject the current state where a runlist silently points at confirmatory-v3 with the old G binding.

- [ ] **Step 4: Add a dry-run command.** `python artifact/scripts/validate_runtime_protocol.py --protocol artifact/configs/runtime_protocol.yaml --parameters artifact/configs/parameters.yaml --manifest-list docs/runlists/shard-01.txt` prints a structured report and writes no trace. It must be the only preflight used before shard execution.

- [ ] **Step 5: Run CLI tests and dry-run against synthetic/candidate manifests.** Do not invoke `run_slice.py` with confirmatory-v3.

### Task 6: Freeze common analysis and statistical protocol

**Files:**
- Modify: `artifact/pact_artifact/analysis.py`
- Modify: `artifact/scripts/analyze.py`
- Modify: `artifact/scripts/render_results.py`
- Modify: `artifact/scripts/render_figures.py`
- Create: `artifact/scripts/validate_analysis_protocol.py`
- Test: `artifact/tests/test_analysis_protocol.py`

**Interfaces:**
- Add `AnalysisProtocol` frozen dataclass or the analysis section of `RuntimeProtocol` with `gamma_primary`, `gamma_sweep`, `bootstrap_samples`, `bootstrap_seed`, `confidence_level`, `unit`, `primary_reference`, and exclusion rules.
- Add `validate_analysis_inputs(rows: Sequence[Mapping[str, str]], protocol: RuntimeProtocol) -> None`.
- Add `analysis_protocol_checksum` to every summary/table/figure metadata object.

- [ ] **Step 1: Write failing tests.** Assert analysis rejects mixed protocol checksums, mixed parameters checksums, mixed method registries, non-confirmatory evidence for inferential mode, gamma outside the registered sweep, and exact-gap claims containing non-optimal ILP rows. Assert the bootstrap seed/sample count/confidence level are emitted exactly.

- [ ] **Step 2: Implement input validation before any statistic is computed.** Require all six primary methods and four ablations for the declared cell set, enforce paired episode identities, preserve repository-level clustering, and filter exact ILP comparisons by verified `solver_status == "optimal"`.

- [ ] **Step 3: Make `analyze.py` load protocol instead of accepting independent protocol values.** Keep `--allow-nonconfirmatory` as smoke-only and make its output non-reportable. A CLI gamma override may select only one value from the protocol sweep; it may not add a new value.

- [ ] **Step 4: Bind rendered tables/figures to the same summary metadata.** Include protocol checksum, parameters checksum, input CSV checksums, evidence class, method registry checksum, and exclusion counts. Do not present projected or placeholder values.

- [ ] **Step 5: Run analysis tests on synthetic rows and verify refusal paths.** No benchmark result is generated or quoted.

### Task 7: Documentation, protocol review, and verification gate

**Files:**
- Modify: `docs/superpowers/specs/2026-09-16-graph-release-rebind-labels-validator-ilp-design.md`
- Modify: `docs/03_IMPLEMENTATION_BLUEPRINT.md` only if the frozen runtime boundary is missing from the existing milestone text
- Modify: `docs/HANDOFF.md` only in the working branch if the protocol contract needs to be synchronized with `origin/audit-v2`
- Create: `artifact/interaction_graph_v3/workload_revision_v3/runtime_protocol_freeze_audit_20260917.json`
- Test: `artifact/tests/test_protocol_freeze_audit.py`

- [ ] **Step 1: Write the freeze-audit test.** Require the audit report to contain protocol file/effective checksum, parameters checksum, method registry checksum, the exact six primary names `independent_choice`, `fixed_order_greedy`, `conflict_aware_greedy`, `central_greedy`, `ilp`, `pact`, the exact four ablation names `pact_no_prices`, `pact_congestion_only`, `pact_conflict_only`, `pact_log_linear`, slot/repetition counts, gamma cells, activation/tie-breaking policies, solver identity/settings, analysis settings, and `execution_status: NOT_RUN`.

- [ ] **Step 2: Implement the read-only freeze-audit script.** Recompute all checksums, compare the protocol against `parameters.yaml`, inspect only candidate/synthetic manifests, and explicitly assert confirmatory-v3 remains `NOT_RUN` without opening a runner.

- [ ] **Step 3: Review the protocol against the handoff.** Confirm every method sees identical manifest/tools/budget/environment/evaluator; confirm exact comparisons filter on solver status; confirm JSONL is canonical; confirm no legacy `main.yaml` field is operationally consumed.

- [ ] **Step 4: Run the verification matrix.**

  ```powershell
  python -m pytest artifact/tests/coordination/test_runtime_protocol_contract.py artifact/tests/coordination/test_runtime_protocol.py artifact/tests/coordination/test_method_registry_protocol.py artifact/tests/coordination/test_ilp_runtime_config.py artifact/tests/test_run_slice_protocol.py artifact/tests/test_analysis_protocol.py artifact/tests/test_protocol_freeze_audit.py -q --basetemp .pytest-temp-protocol
  & 'C:\Users\votie\AppData\Local\Programs\GNU Make\bin\make.exe' test
  git diff --check
  git status --short
  ```

  Record existing unrelated MergeBench failures separately; do not call the protocol freeze complete unless the focused suite and freeze-audit report pass.

- [ ] **Step 5: Stop before benchmark execution.** The deliverable of this plan is a reviewed, hashed protocol and a passing preflight. It does not run any confirmatory allocation and does not create benchmark result CSVs.

## Self-review checklist

- Protocol construction, runtime controls, method registry, solver controls, evaluator, analysis, CLI preflight, and documentation each have an explicit task.
- No task modifies `parameters.yaml`, frozen workloads, H/G/D_i/A_i, or confirmatory-v3.
- Legacy compatibility is explicit and isolated.
- Tie-breaking, gamma, repetitions, exact-status filters, bootstrap settings, and environment identity are all hashed and carried into canonical evidence.
- The plan contains no step that uses performance results to choose protocol values.
