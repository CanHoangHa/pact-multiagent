# Implementation Plan: Pre-Pilot P0 Closure

- Date: 2026-09-17
- Branch: `fix/pre-pilot-p0`
- Base: `feature/fetch-data@98fbfb7c`
- Scope: close reproduced code, environment, package, reproduction, and statistical-gate blockers before the registered pilot
- Status: scoped implementation complete on `fix/pre-pilot-p0`; formal code-ready/pilot-ready remain blocked by the external handoff listed in the closure report

## 1. Objective

Make the static-allocation pipeline code-ready for a registered pilot without changing or regenerating dataset content, pilot manifests, physical shards, or runlists.

The branch is code-ready only when the locked environment is reproducible, the production runner executes every primary method including HiGHS ILP, package/setup checks fail closed, one-command result reproduction works, and the pilot decision is derived from checksum-bound blinded evidence rather than operator-supplied numbers.

This plan is a delta-only closure plan. It does not replace the existing runtime, HiGHS, resume, blinding, or experiment-input design plans.

## 2. Fixed constraints

- Dataset, graph payloads, frozen pilot manifests, physical shards, and runlists are owned by other branches and are read-only here.
- Never rehash an unexplained payload merely to make a package pass.
- Do not run confirmatory cells.
- Use identical manifests, tools, budgets, environment, and common evaluator for every method.
- JSONL remains the canonical raw artifact; CSV, statistics, tables, and figures are derived artifacts.
- Solver identity, process termination, package closure, pilot provenance, and complete-grid checks fail closed.
- Smoke outputs go under `/tmp`, never into the repository.
- Each implementation task is an atomic commit. No agent pushes or merges its own topic branch.
- Existing legacy/audit packages are evidence and are not rewritten in place.

## 3. Reproduced blockers covered by this plan

1. `run_slice.py` constructs ILP without protocol cell context.
2. Solver/environment tests are red and `uv.lock` is stale.
3. The operational package fails four graph JSON checksums and setup does not validate full closure.
4. `reproduce_results.py` omits the required figure summary and figures can mix gamma values.
5. Pilot decisions accept operator-supplied power and Monte Carlo fractions.
6. Clean-reproduction evidence is insufficiently bound to inputs and outputs.
7. Production evaluator CSV lacks `method_registry_checksum`, while analysis requires it.
8. Analysis checks only observed cells, not the frozen manifest/slot/repetition universe.
9. The gate can recommend 12 seed slots, but that post-pilot decision must not silently mutate the six-slot pilot protocol or invalidate frozen pilot/candidate bindings.
10. Stale method YAMLs disagree with effective runtime defaults and are not part of the frozen runtime identity.

## 4. Non-goals

- Acquire, normalize, relabel, or regenerate datasets.
- Create frozen pilot or confirmatory manifests/runlists.
- Produce a statistical pilot `PASS` without the external frozen pilot handoff.
- Execute candidate-wide or confirmatory full-runs.
- Claim Windows verification from Linux-only evidence.
- Redesign the coordinator algorithms or common evaluator metrics.
- Add a new framework or dependency for orchestration.

## 5. Architecture decisions

1. Keep the ILP production guard. Fix the caller that drops cell context; do not weaken `IlpMethod` validation.
2. `runtime_protocol.yaml` is the source of truth for effective method configuration. Existing method YAMLs are marked legacy/non-runtime rather than maintained as a second source.
3. The package builder and validator share one exact-inventory/checksum contract. `check_setup.py` orchestrates that validator instead of duplicating partial checks.
4. Figure selection is bound to the gamma and input digests in the analysis summary; no second independent figure-gamma flag is introduced.
5. Pilot design metrics are pure functions of complete, blinded evaluator rows plus frozen configuration. The CLI cannot accept decision-driving floats.
6. Pilot and confirmatory analysis require a frozen runlist report. Candidate/builder smoke may retain the existing lightweight non-confirmatory path.
7. A method-registry/effective-config checksum is carried from protocol to runtime spec, JSONL, evaluator CSV, analysis summary, and gate report. Analysis never fills a missing checksum from the current checkout.
8. The pilot runtime remains frozen at six deterministic seed slots. A validated gate report records a 6-or-12 recommendation for the separate post-pilot confirmatory protocol freeze; this branch does not rewrite the pilot protocol to execute 12 slots.

## 6. Dependency graph

```text
Task 0: freeze statistical and identity contracts
  ├── Agent D: environment + solver correctness ──┐
  ├── Agent C: result reproduction                │
  ├── Agent E: pure pilot metrics/provenance ──┐  │
  └── Agent B: package closure validator       │  │
                                               │  │
Agent D + Task 0 ──> Agent A: runner/ILP binding + identity propagation
Agent E + Agent A ──> Agent E: runlist-bound complete-grid analysis
Agent B + Agent D + Agent E ──> Agent B: check_setup + clean Docker preflight
External dataset handoff ──> coordinator-only package metadata finalization
All workstreams ──> integration checkpoints ──> code-ready
External frozen pilot handoff + code-ready ──> pilot-ready
```

## 7. Exclusive ownership

| Agent | Exclusive production ownership | Must not touch |
|---|---|---|
| A — runtime integrator | `run_slice.py`, runtime/evaluator identity propagation, runner tests | solver process implementation, package builder, pilot statistics |
| B — package/preflight | package builder/validator, `check_setup.py`, Docker files/tests | `ilp.py`, analysis/gate code, dataset payloads |
| C — reproduction | `reproduce_results.py`, `render_figures.py`, reproduction E2E test | analysis statistics, runtime, package files |
| D — environment/solver | `pyproject.toml`, `uv.lock`, `ilp.py`, solver tests | runner factory, package, pilot analysis |
| E — protocol/gate/analysis | runtime protocol contract, pilot gate, analysis grid, their tests | solver supervision, package, Docker, reproduction renderer |
| Integration lead | plan/HANDOFF updates and final package metadata after handoff | dataset contents and frozen manifests/runlists |

If a task requires a file owned by another agent, it records an interface requirement and stops. It does not edit across the boundary.

## 8. Task plan

### Task 0 — Freeze the statistical and runtime identity contracts

**Owner:** Integration lead with statistical-owner approval  
**Dependencies:** None  
**Scope:** S; configuration/design only

Decisions to record before gate implementation:

- Paired repository-level effect and conservative power formula for the registered 10% effect at `alpha=0.05`.
- Repository bootstrap unit, samples, seed, confidence interval, and unstable-variance rule.
- Stochastic Monte Carlo variance and its fraction of between-repository variance, including the zero-denominator rule.
- Pilot uses the six slots already registered in its frozen runtime protocol. The gate may recommend 6 or 12 slots for the later confirmatory protocol freeze, but does not change the pilot runtime.
- Exact checksum fields carried in runtime rows and clean-reproduction records.
- Pilot/confirmatory analysis must bind a frozen runlist report and expected grid.

**Acceptance criteria:**

- No decision-driving formula remains implicit in Python code or CLI input.
- The distinction between pilot design power and the paper's final confidence-interval claim is explicit.
- The contract does not require changing dataset or manifest bytes.

**Checkpoint:** Human/statistical-owner approval is required before Task E1 is merged.

### Task D1 — Restore a reproducible locked environment

**Owner:** Agent D  
**Files:** `pyproject.toml`, `uv.lock`  
**Dependencies:** None  
**Scope:** S, one atomic dependency commit

Work:

- Pin `duckdb==1.5.5`, `psutil==7.2.2`, and `pyarrow==25.0.1` in the data extra.
- Retain `pulp==3.2.1` and `highspy==1.15.1` in the solver extra.
- Regenerate `uv.lock` from `pyproject.toml`.
- Use `artifact/requirements-data.txt` only as a consistency reference; do not create another dependency source.

**Acceptance criteria:**

- `uv lock --check` passes.
- `uv sync --all-extras --locked` succeeds.
- `duckdb`, `psutil`, `pyarrow`, `pulp`, `highspy`, and `hypothesis` import in the locked environment.

**Verification:**

```bash
rtk env UV_CACHE_DIR=/tmp/pact-uv-cache uv lock --check
rtk env UV_CACHE_DIR=/tmp/pact-uv-cache uv sync --all-extras --locked
rtk uv run python -c "import duckdb, psutil, pyarrow, pulp, highspy, hypothesis"
```

### Task D2 — Make solver identity and process supervision correct

**Owner:** Agent D  
**Files:** `artifact/pact_artifact/coordination/methods/ilp.py`, `artifact/tests/coordination/test_ilp_runtime_config.py`  
**Dependencies:** D1  
**Scope:** M, one solver-correctness commit

Work:

- Select the approved HiGHS identity by platform.
- Preserve explicitly supplied solver identity diagnostics when a local probe fails.
- Capture POSIX process-group identity before the child disappears.
- Report `process_gone=True` only after verified termination/orphan absence.
- Preserve fail-closed treatment of unverified incumbents and exactness claims.

**Acceptance criteria:**

- Focused solver suite passes in the locked Linux environment.
- A deadline-exceeding child leaves no verified live process tree.
- Missing or unverifiable cleanup never becomes success by default.
- Windows constants remain distinct; the report states Windows is not live-verified here.

**Verification:**

```bash
rtk uv run pytest artifact/tests/coordination/test_ilp_runtime_config.py -q
rtk git diff --check
```

### Task B1 — Make package building and closure validation fail closed

**Owner:** Agent B  
**Files:** `artifact/scripts/package_highs_benchmark.py`, `artifact/pact_artifact/data/benchmark/concurrent_swe/package_release.py`, `artifact/tests/test_package_highs_benchmark.py`  
**Dependencies:** None  
**Scope:** M

Work:

- Make the builder importable and directly runnable from the repository root.
- Require safe relative paths, no duplicates, exact manifest/checksum/filesystem inventory agreement, and no path escape.
- Hash text as declared canonical LF bytes and binary files as raw bytes.
- Reject missing, extra, or modified files.
- Remove any path that silently canonicalizes an already-modified package into a valid release.
- Build only from declared canonical inputs into a new destination such as `/tmp`.

**Acceptance criteria:**

- A clean fixture package passes.
- One-byte tamper, missing file, extra file, duplicate path, and path escape each fail.
- The stale operational package is rejected with the four mismatching paths identified.
- No dataset, graph payload, generated package, or checksum file is edited by this task.

**Verification:**

```bash
rtk python artifact/scripts/package_highs_benchmark.py --help
rtk python -m pytest artifact/tests/test_package_highs_benchmark.py -q
```

### Task C1 — Repair one-command result reproduction

**Owner:** Agent C  
**Files:** `artifact/scripts/reproduce_results.py`, `artifact/scripts/render_figures.py`, new `artifact/tests/test_reproduce_results_pipeline.py`  
**Dependencies:** None  
**Scope:** M

Work:

- Pass the required summary to the figure renderer.
- Treat the summary gamma as the only figure selection source.
- Filter rows to that gamma and reject a missing or unregistered gamma.
- Bind figure metadata to selected row count, input digests, summary digest, and gamma.
- Preserve the blinded-pilot stop before tables/figures.

**Acceptance criteria:**

- A fixture completes CSV → summary → table → figures with one command.
- Adding rows for another gamma does not change the selected-gamma figure artifact.
- Summary/input digest mismatch and summary gamma absent from rows fail closed.

**Verification:**

```bash
rtk python -m pytest artifact/tests/test_reproduce_results_pipeline.py -q
rtk python artifact/scripts/reproduce_results.py --help
rtk git diff --check
```

### Task E1 — Freeze effective method configuration and pilot formulas

**Owner:** Agent E  
**Files:** `artifact/configs/runtime_protocol.yaml`, `artifact/configs/pilot_gate.yaml`, `artifact/pact_artifact/coordination/protocol.py`, new `artifact/tests/coordination/test_method_config_freeze.py`  
**Dependencies:** Task 0  
**Scope:** M

Work:

- Preserve the six deterministic seed slots in the pilot runtime protocol; register the allowed confirmatory recommendation values 6 and 12 in the pilot-gate contract.
- Freeze effective PACT and ablation parameters in the runtime protocol.
- Keep the existing ILP section as the solver source of truth.
- Include method order, implementation identity, and resolved effective configuration in the method-registry checksum.
- Mark existing method YAMLs as legacy/non-runtime documentation rather than synchronizing two sources.
- Encode the approved pilot power/variance/MC formulas and constants in `pilot_gate.yaml`.

**Acceptance criteria:**

- Changing an effective method parameter changes the protocol/method-registry checksum.
- Runtime defaults that disagree with frozen effective configuration are rejected.
- No method reads the stale method YAMLs at execution time.
- The pilot runtime still accepts exactly its frozen six slots; the gate emits only the registered recommendation value 6 or 12.

**Verification:**

```bash
rtk python -m pytest artifact/tests/coordination/test_method_config_freeze.py artifact/tests/coordination/test_runtime_protocol_contract.py -q
```

### Task A1 — Add the failing production ILP construction test

**Owner:** Agent A  
**File:** `artifact/tests/test_run_slice_protocol.py`  
**Dependencies:** E1 interface frozen  
**Scope:** S

The test must exercise the production resumable loop and prove that:

- ILP receives the loaded runtime protocol, episode ID, seed slot, and repetition index.
- Non-ILP methods retain zero-argument construction.
- Resume of a valid cell does not reconstruct or rerun the method.
- Compatibility enumeration semantics remain unchanged.

**Acceptance criteria:** The new test fails on `98fbfb7c` for the reproduced missing-context error.

### Task A2 — Fix method construction and propagate runtime identity

**Owner:** Agent A  
**Files:** `artifact/scripts/run_slice.py`, the smallest existing runtime/evaluator files required to carry identity, `artifact/tests/test_run_slice_protocol.py`  
**Dependencies:** A1, D2, E1  
**Scope:** M; split into two commits if identity propagation exceeds five files

Work:

- Add one small internal method-construction helper at the production boundary.
- For ILP only, pass `runtime_spec.loaded_protocol`, episode ID, seed slot, and repetition index.
- Do not duplicate backend, timeout, or seed configuration already carried by `RuntimeRunSpec → AllocationRunner → RunBudget`.
- Carry method-registry/effective-config checksum through runtime metadata, JSONL, evaluator CSV, and resume validation.
- Keep pilot execution on its frozen six-slot runtime; do not add an arbitrary runtime slot-count CLI.

**Acceptance criteria:**

- No weakening of the ILP production guard.
- Every production CSV row contains the same method-registry checksum as its trace/runtime protocol.
- Resume rejects identity drift and does not call the solver for a valid completed cell.
- Candidate ILP-only smoke creates 36 rows; primary smoke creates 216 rows.

**Verification:**

```bash
rtk uv run pytest artifact/tests/test_run_slice_protocol.py artifact/tests/coordination/test_vertical_slice.py artifact/tests/coordination/test_ilp_runtime_config.py -q
rtk git diff --check
```

Live smoke uses one candidate manifest, writes only under `/tmp`, and is repeated with `--resume`.

### Task E2 — Derive pilot design metrics and bind provenance

**Owner:** Agent E  
**Files:** `artifact/pact_artifact/pilot_gate.py`, `artifact/scripts/run_pilot_gate.py`, `artifact/scripts/unblind_pilot.py`, new `artifact/tests/test_pilot_gate_contract.py`  
**Dependencies:** E1  
**Scope:** M

Work:

- Remove CLI inputs for conservative power and stochastic MC fraction.
- Compute both from validated blinded rows and frozen formulas.
- Require finite/non-negative metrics and the registered unstable-variance rule.
- Bind clean reproduction to clean commit state, protocol/config/method checksums, runlist report, ordered input digests, expected/observed row counts, blinded-summary digest, output digests, and evaluator verification.
- Derive a deterministic decision ID.
- Refuse overwriting an existing immutable gate report.
- Require unblinding to verify the gate, blinded summary, raw-summary commitment, configuration, runlist, and input digests.

**Acceptance criteria:**

- No operator-supplied decision-driving float remains.
- All four 20/40 × 6/12 decisions are tested.
- Engineering smoke cannot produce a statistical PASS.
- Any one-byte change to summary, clean record, runlist report, or input digest blocks the gate/unblind path.
- Serialized blinded artifacts and stdout contain no method names, status ranking, or method-specific outcomes.

**Verification:**

```bash
rtk python -m pytest artifact/tests/test_pilot_gate_contract.py -q
rtk python artifact/scripts/run_pilot_gate.py --help
rtk python artifact/scripts/unblind_pilot.py --help
```

### Task E3 — Enforce the frozen complete grid

**Owner:** Agent E  
**Files:** new `artifact/pact_artifact/analysis_grid.py`, `artifact/pact_artifact/analysis.py`, `artifact/scripts/analyze.py`, new `artifact/tests/test_analysis_grid_contract.py`  
**Dependencies:** A2, E2  
**Scope:** M

Work:

- Accept a frozen runlist report for pilot/confirmatory analysis.
- Verify report status, exhaustive/disjoint flags, runlist checksums/counts, and resolved safe paths.
- Build the expected manifest × method × selected-slot × repetition grid.
- Require observed manifests and cells to equal the expected universe exactly.
- Bind semantic manifest identity, repository, evidence class, expected/observed row count, and runlist-universe digest in the summary.
- Require the pilot grid to contain its frozen six slots. Record the gate-selected 20/40 repositories and 6/12 recommendation for the later confirmatory protocol; do not present it as an executed pilot grid.
- Keep the explicitly non-confirmatory candidate/builder-smoke path lightweight.

**Acceptance criteria:**

- Missing shard, manifest, slot, repetition, or method fails.
- Duplicate row, extra manifest, repository mismatch, evidence mismatch, or modified runlist report fails.
- Ten methods present for only one cell no longer passes as a complete run.
- Analysis rejects missing/mismatched method-registry checksums rather than filling them from the checkout.

**Verification:**

```bash
rtk python -m pytest artifact/tests/test_analysis_grid_contract.py artifact/tests/test_analysis_protocol.py -q
rtk python artifact/scripts/analyze.py --help
```

### Task B2 — Integrate package closure into setup preflight

**Owner:** Agent B  
**Files:** `artifact/scripts/check_setup.py`, `artifact/tests/test_check_setup.py`  
**Dependencies:** B1, D2, E2 interface frozen  
**Scope:** M

Work:

- Validate package closure before the external candidate/pilot release.
- Require requested manifests to belong to the verified index with matching checksum.
- Without `--require-solver`, report solver as `not_requested` and do not make PuLP absence fatal.
- With `--require-solver`, fail on missing/unavailable/mismatched solver identity.
- Require a valid immutable statistical gate report only for confirmatory launch; `--allow-pilot` never implies gate passage.

**Acceptance criteria:**

- Stale package fails clearly.
- Clean fixture package plus external release passes data preflight without solver installation.
- Solver-required preflight records measured and approved identity/checksum.
- Fake/minimal pilot PASS report cannot unlock confirmatory execution.

**Verification:**

```bash
rtk uv run pytest artifact/tests/test_check_setup.py -q
rtk python artifact/scripts/check_setup.py --protocol artifact/configs/runtime_protocol.yaml
```

### Task B3 — Make Docker preflight clean and executable

**Owner:** Agent B  
**Files:** `.dockerignore`, `docker/Dockerfile.benchmark`, `docker/docker-compose.benchmark.yml`, `artifact/tests/integration/test_docker_benchmark.py`  
**Dependencies:** D1, B2; final acceptance also depends on valid package metadata  
**Scope:** M

Work:

- Stop bind-mounting the whole host repository as the execution environment.
- Build code/config/bounded package metadata into the image.
- Mount the large external candidate/pilot payload read-only at one canonical path.
- Install locked data, test, and solver dependencies needed by preflight.
- Select a sample through the current runlist/package contract, not a removed legacy path.

**Acceptance criteria:**

- Compose config is valid.
- With Docker integration enabled, the test does not skip when daemon and payload are present.
- Container `check_setup --require-solver --package-manifest --manifest` passes using measured Linux HiGHS identity.
- Container does not depend on untracked host source or a writable dataset mount.

**Verification:**

```bash
rtk docker compose -f docker/docker-compose.benchmark.yml config
rtk docker compose -f docker/docker-compose.benchmark.yml build --no-cache benchmark
rtk env PACT_RUN_DOCKER_INTEGRATION=1 uv run pytest artifact/tests/integration/test_docker_benchmark.py -q
```

### Task I1 — Coordinator-only package finalization after data handoff

**Owner:** Integration lead  
**Files:** only the new operational package metadata/checksum files proven necessary by deterministic build  
**Dependencies:** B1, external canonical dataset handoff  
**Scope:** S; no blind rehash

Procedure:

1. Build a new package under `/tmp` from declared canonical inputs.
2. Validate exact package closure there.
3. Compare every payload byte with the operational tree.
4. If a payload differs, stop and return the mismatch to the dataset owner.
5. Update/promote metadata only when all payload bytes have a declared canonical source.

**Acceptance criteria:**

- `sha256sum -c checksums.sha256` passes from the operational package root.
- Package validator and `check_setup` both pass.
- Legacy audit package remains unchanged.

## 9. Agent execution waves

### Wave 1 — Safe parallel work

- Agent D: D1, then D2.
- Agent B: B1 only.
- Agent C: C1.
- Agent E: E1 after Task 0 approval, then E2.

Each agent works in an isolated worktree/topic branch created from `fix/pre-pilot-p0@98fbfb7c`. Agents commit only their owned files and report commit SHA, changed-file list, focused tests, and `git diff --check`.

### Wave 2 — Shared-contract integration

- Cherry-pick D1/D2 and E1 into the integration branch.
- Agent A implements A1/A2 against those frozen interfaces.
- Agent B implements B2 after B1 and the E2 gate schema are stable.

### Wave 3 — Analysis and hermetic preflight

- Agent E implements E3 after A2 emits complete runtime identity.
- Agent B implements B3 after D1 and B2.
- Integration lead cherry-picks C1 and resolves documentation only.

### Wave 4 — External handoff

- Integrate the separately owned frozen pilot inputs.
- Run I1; do not modify payloads to satisfy checksums.
- Run the code-ready and pilot-ready checkpoints below.

## 10. Integration and rollback rules

- Agents do not merge, rebase, or push shared branches.
- Integration lead cherry-picks in dependency order: D1 → D2 → E1 → A1/A2 → C1 → E2 → E3 → B1/B2/B3.
- If two commits modify the same non-documentation file, stop and reassign ownership; do not resolve behavior conflicts opportunistically.
- `uv.lock` is a standalone commit.
- Generated data/results never enter implementation commits.
- Roll back with `git revert <sha>`; do not use destructive reset.
- Documentation is updated once by the integration lead after behavior stabilizes.

## 11. Checkpoints

### Checkpoint A — Per-agent

- Changed files stay inside ownership.
- Focused tests pass.
- `git diff --check` passes.
- No dataset, manifest, runlist, graph payload, or result artifact is committed.
- Commit message describes one logical change.

### Checkpoint B — Solver and production runner

```bash
rtk env UV_CACHE_DIR=/tmp/pact-uv-cache uv lock --check
rtk uv run pytest artifact/tests/coordination/test_ilp_runtime_config.py artifact/tests/test_run_slice_protocol.py -q
```

Then run one candidate N=4 manifest through ILP and all six primary methods under `/tmp`:

- ILP: 36 rows.
- Primary: 216 rows.
- Re-run with `--resume`: no completed cell is recomputed.
- Every trace/row has matching protocol, parameters, method-registry, slot, repetition, and solver identity.

### Checkpoint C — Reproduction, analysis, and gate

```bash
rtk uv run pytest artifact/tests/test_reproduce_results_pipeline.py artifact/tests/test_pilot_gate_contract.py artifact/tests/test_analysis_grid_contract.py artifact/tests/test_analysis_protocol.py -q
```

Run a synthetic fixture of at least five pilot repositories with 10 methods × 6 slots × 6 repetitions. It must pass the blinded design pipeline. Deleting one cell or changing one digest must make it fail. Synthetic output is test evidence only, never a pilot result.

### Checkpoint D — Package and clean environment

- Before external handoff, the stale operational package must fail for the known four paths.
- After handoff/finalization, package inventory/checksums, runlist union/disjointness, manifest membership, protocol/parameter bindings, and solver identity must pass.
- Docker preflight must use the locked environment and read-only external payload.

### Checkpoint E — Whole branch

```bash
rtk env UV_CACHE_DIR=/tmp/pact-uv-cache uv sync --all-extras --locked
rtk uv run make test
rtk uv run python -m compileall -q artifact/pact_artifact artifact/scripts artifact/tests
rtk git diff --check
```

No confirmatory cells are executed.

## 12. Definition of done

### Code-ready

- Locked environment installs and full tests pass.
- Production runner executes ILP and all primary methods with frozen runtime identity.
- Package builder/validator and setup preflight fail closed.
- Result reproduction is gamma-consistent and end-to-end.
- Pilot design metrics are computed from blinded complete-grid evidence, not entered by an operator.
- Clean reproduction and unblinding are checksum-bound.
- No dataset/manifests/runlists were changed.

### Pilot-ready

Requires code-ready plus the external handoff:

- Frozen pilot manifests/runlists are integrated without relabeling.
- Operational package closure passes from declared canonical inputs.
- Clean Docker/HiGHS preflight passes.
- Candidate 216-row primary smoke and resume check pass.
- The registered pilot command is ready to run.

Pilot-ready does not mean the pilot gate has passed. A statistical `PASS` exists only after the real frozen pilot cohort is executed, reproduced cleanly, and frozen without unblinding leakage.

## 13. External dependencies and stop conditions

- Stop package finalization if the dataset handoff does not identify canonical graph bytes.
- Stop pilot execution if frozen pilot runlists/manifests are absent or their checksums fail.
- Stop gate implementation if Task 0 statistical formulas are not approved.
- Stop integration on unexpected cross-owner file conflicts.
- Stop readiness claims if full tests, clean Docker preflight, package closure, or 216-row production smoke is not green.
