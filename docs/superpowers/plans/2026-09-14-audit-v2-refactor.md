# Audit-v2-Aligned Repository Refactor Implementation Plan

> For agentic workers: REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (- [ ]) syntax for tracking.

**Goal:** Refactor the feature/fetch-data repository layout to the structure locked by audit-v2 while preserving current dirty-worktree work, dataset contents, extraction semantics, and frozen/deferred artifacts.

**Architecture:** artifact/ is the single research-artifact root. Python code is imported through pact_artifact. Dataset preparation, benchmark construction, allocation execution, canonical traces, derived results, configuration, tests, and manuscript outputs have separate ownership boundaries. The legacy real-agent harness and MergeBench replay remain isolated from the confirmatory allocation path.

**Tech Stack:** Python 3, pact_artifact, pytest, PowerShell/Git, JSONL canonical traces, JSON/YAML configuration, Parquet/JSON derived data, SHA-256 provenance manifests.

**Spec:** origin/audit-v2:docs/PLAN.md, origin/audit-v2:docs/HANDOFF.md, origin/audit-v2:pyproject.toml, and refactor commit 7b13957873142435452215e6851addcca0b7fdfe.

## Global Constraints

- Execute only on branch feature/fetch-data; current HEAD is 767b305d28ffd13e22b9a7cd335f43b08e74c198.
- Preserve all existing modified and untracked files. Do not use git reset, git checkout --, git clean, broad deletion, or overwrite of generated artifacts.
- Treat origin/audit-v2 as structural reference; do not merge or cherry-pick it as part of this refactor without separate approval.
- Do not run Builder, replay merges, real-agent execution, network hydration, coverage experiments, delay workloads, or full dataset rebuilds.
- Do not change extraction, branch-change, labeling, cohort, split, graph, or scoring semantics. This plan changes ownership and imports first.
- Canonical raw evidence is append-only JSONL. Derived results may be regenerated only after their source manifest is recorded.
- artifact/pact_artifact/pact/, artifact/pact_artifact/pilot/, and artifact/pact_artifact/data/mergebench_v2/ remain frozen/deferred.
- Every migration step has a focused test or read-only verification command before the next step.
- Completion requires pytest, git diff --check, import checks, source-path checks, and result-provenance checks.

## Current-State Migration Map

The current branch is a data/repository-preparation branch, not the already-refactored audit-v2 tree:

~~~text
Current source                         Target ownership
--------------------------------------------------------------------------
artifact/src/__init__.py               artifact/pact_artifact/__init__.py
artifact/src/data/common/              artifact/pact_artifact/data/common/
artifact/src/data/sources/             artifact/pact_artifact/data/sources/
artifact/src/data/benchmark/           artifact/pact_artifact/data/benchmark/
artifact/src/data/graph/               artifact/pact_artifact/data/graph/
artifact/src/interaction_graph/        artifact/pact_artifact/interaction_graph/
artifact/src/data/mergebench_v2/       artifact/pact_artifact/data/mergebench_v2/
artifact/src/delay_calibration/        artifact/pact_artifact/data/ [owner review]
artifact/data/                         artifact/data/ [data, not Python code]
artifact/mergebench_v2/                artifact/mergebench_v2/ [docs/audit, deferred]
~~~

The delay_calibration package exists on feature/fetch-data but is absent from the audit-v2 reference tree. It remains a data-workstream package and requires explicit owner review before its final subpath is frozen; it must not be silently imported by coordination code.

### Task 1: Freeze the migration boundary and inventory the dirty worktree

**Files:**
- Read: git status, git diff, git ls-files, pyproject.toml, Makefile, .gitignore
- Read: artifact/DATA.md, artifact/NORMALIZATION.md, artifact/README.md
- Reference: origin/audit-v2:docs/PLAN.md and origin/audit-v2:docs/HANDOFF.md
- No production file is modified in this task.

**Interfaces:**
- Consumes: current branch state and the audit-v2 path contract.
- Produces: current HEAD, dirty paths, source-to-target mapping, and read-only paths for migration.

- [ ] Step 1: Record exact branch and worktree state.

~~~powershell
git branch --show-current
git rev-parse HEAD
git status --short
git diff --name-status
git ls-files --others --exclude-standard
~~~

- [ ] Step 2: Classify each path as source-code, test, config, dataset, raw-run, derived-result, documentation, cache, or unrelated. Existing audit outputs and active process outputs stay outside refactor writes.

- [ ] Step 3: Verify the target contract without changing refs.

~~~powershell
git show origin/audit-v2:docs/PLAN.md | Select-String -Pattern 'Repository contract|Path ownership|Frozen work'
git show origin/audit-v2:docs/HANDOFF.md | Select-String -Pattern 'Package ownership|Raw traces|real-agent harness'
~~~

- [ ] Step 4: Confirm that no dirty path will be overwritten or deleted by later git mv operations. Stop if a path belongs to the active audit process.

- [ ] Step 5: Do not commit this inventory during the planning turn. A later implementation may commit it only after explicit approval.

### Task 2: Establish the pact_artifact package boundary

**Files:**
- Create: artifact/pact_artifact/__init__.py
- Move/update: artifact/src/__init__.py and active Python modules under artifact/src/
- Modify: pyproject.toml, Makefile, artifact/.gitignore, test imports
- Test: artifact/tests/test_import_strategy.py

**Interfaces:**
- Consumes: current artifact/src modules and public CLI entry points.
- Produces: one active import root, pact_artifact, with no confirmatory import from src.

- [ ] Step 1: Add tests asserting that pact_artifact imports from artifact, src is not used by confirmatory modules, and pact_artifact.pact is not imported by coordination or data-build modules.

- [ ] Step 2: Configure pyproject.toml with artifact as the package root, pact_artifact as the package, and artifact/tests as pytest discovery.

- [ ] Step 3: Move tracked Python files with explicit git mv operations. Do not move generated data or repository caches. Update imports in the same commit.

- [ ] Step 4: Replace PYTHONPATH=src and artifact.src references in Makefile, CLIs, tests, and documentation.

- [ ] Step 5: Run focused import checks.

~~~powershell
python -m pytest artifact/tests/test_import_strategy.py -q
python -c "import pact_artifact; print(pact_artifact.__file__)"
~~~

- [ ] Step 6: Commit only this namespace boundary.

~~~powershell
git add pyproject.toml Makefile artifact/pact_artifact artifact/tests/test_import_strategy.py
git commit -m "refactor: establish pact_artifact package boundary"
~~~

### Task 3: Adopt the audit-v2 core package boundary without semantic changes

**Files:**
- Add from reviewed audit-v2 tree: artifact/pact_artifact/game/
- Add from reviewed audit-v2 tree: artifact/pact_artifact/coordination/
- Keep isolated: artifact/pact_artifact/pact/ and artifact/pact_artifact/pilot/
- Test: artifact/tests/game/, artifact/tests/coordination/, import-strategy tests

**Interfaces:**
- Consumes: exact audit-v2 package tree at f947d5988156dfee092d89afe2fcf550dc02b065.
- Produces: the confirmatory allocation package boundary expected by the active plan.

- [ ] Step 1: Compare the audit-v2 package file list before copying.

~~~powershell
git ls-tree -r --name-only origin/audit-v2 -- artifact/pact_artifact/game artifact/pact_artifact/coordination
~~~

- [ ] Step 2: Add the core package as a reviewed integration unit. Do not rewrite formulas, method semantics, event schemas, candidate construction, or evaluator behavior during path migration.

- [ ] Step 3: Add negative import tests rejecting pact_artifact.pact, MergeBench replay, network clients, and generated result directories from game and coordination.

- [ ] Step 4: Run core tests.

~~~powershell
python -m pytest artifact/tests/game artifact/tests/coordination -q
~~~

- [ ] Step 5: Commit the reviewed core boundary.

~~~powershell
git add artifact/pact_artifact/game artifact/pact_artifact/coordination artifact/tests
git commit -m "refactor: align confirmatory package boundary with audit-v2"
~~~

### Task 4: Refactor dataset code and preserve dataset artifacts

**Files:**
- Move/update: artifact/src/data/common/ -> artifact/pact_artifact/data/common/
- Move/update: artifact/src/data/sources/ -> artifact/pact_artifact/data/sources/
- Move/update: artifact/src/data/pipeline/ -> artifact/pact_artifact/data/pipeline/
- Move/update: artifact/src/data/maintenance/ -> artifact/pact_artifact/data/maintenance/
- Move/update: artifact/src/data/legacy/ -> artifact/pact_artifact/data/legacy/
- Keep data artifacts: artifact/data/raw/, normalized/, curated/, repos/, metadata/, manifests/, processed/
- Modify: artifact/DATA.md, artifact/NORMALIZATION.md, data CLI imports
- Test: data-common, normalizer, clone and validation tests

**Interfaces:**
- Consumes: fetch, normalize, curate, hash, and validation modules.
- Produces: data code under pact_artifact.data and data artifacts under artifact/data.

- [ ] Step 1: Add path-independent tests using temporary source and output paths. They must not depend on artifact/src.

- [ ] Step 2: Move only Python package files. Keep downloaded repositories, caches, manifests, and generated reports in their current locations until hashes and consumers are inventoried.

- [ ] Step 3: Normalize provenance records so source_path, artifact_path, package_path, and sha256 are separate fields.

- [ ] Step 4: Keep data/legacy available only to explicit legacy/maintenance commands. Active workload preparation imports data.sources, data.pipeline, data.benchmark, and data.graph.

- [ ] Step 5: Run focused data tests without fetching or rebuilding.

~~~powershell
python -m pytest artifact/tests/test_data_common.py artifact/tests/test_normalizers.py -q
python -m pytest artifact/tests/test_clone_plan.py -q
~~~

- [ ] Step 6: Commit the data-code boundary.

~~~powershell
git add artifact/pact_artifact/data artifact/tests artifact/DATA.md artifact/NORMALIZATION.md
git commit -m "refactor: separate dataset code from data artifacts"
~~~

### Task 5: Separate benchmark construction from interaction-graph extraction

**Files:**
- Move/update: artifact/src/data/benchmark/ -> artifact/pact_artifact/data/benchmark/
- Move/update: artifact/src/data/graph/ -> artifact/pact_artifact/data/graph/
- Move/update: artifact/src/interaction_graph/ -> artifact/pact_artifact/interaction_graph/
- Keep/update: artifact/data/processed/interaction_graphs/
- Modify: graph and benchmark CLIs, schemas, validators
- Test: sampling, graph-cache, Git-history, overlap and constructability tests

**Interfaces:**
- Consumes: normalized repository/task data and existing Git/cache metadata.
- Produces: workload-design graph H, interaction graph G, graph provenance, and validated manifests without mixing evidence windows.

- [ ] Step 1: Add tests asserting that benchmark sampling consumes H inputs, interaction pricing consumes G inputs, and both builders record source windows independently.

- [ ] Step 2: Keep repository sampling, task overlap, constructability, feasibility, and episode-manifest code under pact_artifact.data.benchmark.concurrent_swe.

- [ ] Step 3: Keep cache/common/Git-history extraction under pact_artifact.interaction_graph; keep workload graph helpers under pact_artifact.data.graph.

- [ ] Step 4: Do not rebuild the graph. Compare existing output hashes, repository IDs, edge counts, and schema versions after import updates.

- [ ] Step 5: Run read-only graph validators.

~~~powershell
python -m pytest artifact/tests/test_build_concurrent_sampling.py artifact/tests/test_interaction_graph_cache.py artifact/tests/test_interaction_graph_git_history.py -q
~~~

- [ ] Step 6: Commit the benchmark/graph boundary.

~~~powershell
git add artifact/pact_artifact/data/benchmark artifact/pact_artifact/data/graph artifact/pact_artifact/interaction_graph artifact/tests
git commit -m "refactor: separate workload and interaction graph packages"
~~~

### Task 6: Isolate MergeBench and delay-calibration paths

**Files:**
- Keep/freeze: artifact/pact_artifact/data/mergebench_v2/
- Keep/freeze: artifact/mergebench_v2/
- Review/move: artifact/src/delay_calibration/ under artifact/pact_artifact/data/
- Modify: artifact/README.md, artifact/DATA.md, import-boundary tests
- Test: MergeBench and delay-calibration unit tests only

**Interfaces:**
- Consumes: branch-change/replay and delay-calibration modules.
- Produces: explicit deferred/frozen namespaces that cannot enter confirmatory allocation silently.

- [ ] Step 1: Keep branch-change, replay, hydration, and cache code under the MergeBench namespace. Do not rename it into the confirmatory benchmark namespace.

- [ ] Step 2: Add a forbidden-import test that fails if coordination imports MergeBench replay, pact_artifact.pact, or real-agent pilot modules.

- [ ] Step 3: Place delay-calibration code under the data workstream only after its public import path is reviewed. The audit-v2 reference tree has no dedicated delay-calibration package, so do not invent a confirmatory API or claim calibrated parameters.

- [ ] Step 4: Validate without executing workloads.

~~~powershell
python -m pytest artifact/tests/test_delay_calibration_*.py -q
python -m pytest artifact/tests/test_mergebench_v2.py -q
~~~

- [ ] Step 5: Commit the frozen-path boundary.

~~~powershell
git add artifact/pact_artifact/data/mergebench_v2 artifact/mergebench_v2 artifact/README.md artifact/DATA.md artifact/tests
git commit -m "refactor: isolate deferred replay and calibration paths"
~~~

### Task 7: Standardize logs, benchmark runs, and result ownership

**Files:**
- Create/update: artifact/runs/<run_id>/events.jsonl, run_manifest.json, setup.json, stdout.log, stderr.log, failure.json
- Keep: artifact/runs/failed/
- Keep/update: artifact/results/episode_level/, statistics/, aggregated/, final/
- Modify: artifact/scripts/run_slice.py, analyze.py, reproduce_results.py, render_results.py, render_figures.py
- Test: trace-writer, evaluator, and result-regeneration tests

**Interfaces:**
- Consumes: frozen manifest, parameters, method output, and canonical events.
- Produces: append-only raw evidence and derived results with a one-way provenance chain.

- [ ] Step 1: Define the run-directory contract. events.jsonl is canonical; runtime logs are diagnostic; run_manifest.json binds run ID, commit, seed, manifest checksum, parameter checksum, and evidence class.

- [ ] Step 2: Prevent raw-trace overwrite. A collision fails before any method starts and never deletes an existing trace.

- [ ] Step 3: Keep episode_level as evaluator output, statistics as analysis output, aggregated as declared aggregation, and final as publishable output after evidence gates.

- [ ] Step 4: Require each result row to trace to event file, manifest, parameters, and source hashes. Runtime timestamps must not enter canonical data hashes.

- [ ] Step 5: Run synthetic-only verification.

~~~powershell
python -m pytest artifact/tests/coordination/trace artifact/tests/coordination/test_vertical_slice.py -q
python -m pytest artifact/tests/test_result_regeneration.py -q
~~~

Use only existing synthetic or builder-smoke inputs; do not run production replay or rebuild data.

- [ ] Step 6: Commit the evidence/result boundary.

~~~powershell
git add artifact/runs artifact/results artifact/scripts artifact/tests
git commit -m "refactor: separate canonical runs from derived results"
~~~

### Task 8: Align configurations, scripts, and documentation

**Files:**
- Move/update: config/ and root configuration files -> artifact/configs/
- Modify: artifact/configs/datasets/, experiments/, methods/, models/
- Keep canonical: docs/PLAN.md, docs/HANDOFF.md, docs/03_IMPLEMENTATION_BLUEPRINT.md, docs/THEORY_IMPLEMENTATION_MAP.md
- Mark superseded: docs/02_EXPERIMENT_PLAN.md
- Keep historical: docs/archive/, docs/proposal/
- Modify: README.md, artifact/README.md, artifact/DATA.md
- Test: path-integrity and command-discovery tests

**Interfaces:**
- Consumes: existing configs, commands, and protocol documents.
- Produces: one documented command path whose config, code, data, and output locations agree.

- [ ] Step 1: Move dataset, experiment, model, method, and pilot configuration under artifact/configs. Scripts resolve paths from repository root or explicit CLI arguments.

- [ ] Step 2: Add a visible superseded notice to docs/02_EXPERIMENT_PLAN.md pointing to docs/PLAN.md; do not delete it.

- [ ] Step 3: Document the active artifact flow.

~~~text
data sources -> normalized/curated data -> manifests -> runs/events.jsonl
-> episode_level -> statistics/aggregated -> manuscript/generated
~~~

- [ ] Step 4: Verify that documented commands reference existing paths and that no active command references artifact/src or root configs/.

- [ ] Step 5: Commit configuration/documentation alignment.

~~~powershell
git add README.md artifact/README.md artifact/DATA.md docs artifact/configs pyproject.toml Makefile
git commit -m "docs: align paths with audit-v2 artifact contract"
~~~

### Task 9: Reorganize tests and enforce ownership boundaries

**Files:**
- Move/update: current artifact/tests/test_*.py into data/, coordination/, interaction_graph/, pilot/, and integration/ where ownership is clear
- Create/update: artifact/tests/test_import_strategy.py
- Modify: pyproject.toml test paths and test imports

**Interfaces:**
- Consumes: migrated package paths and test fixtures.
- Produces: test layout mirroring package ownership and catching cross-boundary imports.

- [ ] Step 1: Move tests by responsibility. Data normalization stays with data; graph/cache tests stay with interaction_graph; trace/method/runner tests stay with coordination; real-agent P0 tests stay exploratory.

- [ ] Step 2: Add negative import tests rejecting legacy real-agent packages, MergeBench replay, generated artifacts, and network clients from confirmatory code.

- [ ] Step 3: Run focused suites.

~~~powershell
python -m pytest artifact/tests/data artifact/tests/interaction_graph artifact/tests/coordination -q
~~~

- [ ] Step 4: Run the full suite and whitespace check.

~~~powershell
python -m pytest
git diff --check
~~~

- [ ] Step 5: Commit test ownership changes.

~~~powershell
git add artifact/tests pyproject.toml
git commit -m "test: enforce audit-v2 package ownership"
~~~

### Task 10: Final migration gate and rollback evidence

**Files:**
- Read/verify: migrated source, configs, tests, manifests, run paths, and result paths
- Generate only if approved: a non-production migration checksum report under artifact/reports/

**Interfaces:**
- Consumes: migrated package tree and pre-migration inventory.
- Produces: evidence that the refactor changed paths/imports only and did not change data or experiment semantics.

- [ ] Step 1: Compare hashes for every moved source file. For existing dataset/result artifacts, compare SHA-256 and row/schema counts; do not regenerate missing artifacts to make comparisons pass.

- [ ] Step 2: Search for artifact/src, root configs, root data, root results, PYTHONPATH=src, and imports from src. Remaining matches must be historical references or be removed.

- [ ] Step 3: Verify that MergeBench replay, branch-change extraction, real-agent pilot, source repositories, caches, freezes, and canonical results were not modified.

- [ ] Step 4: Run final verification.

~~~powershell
python -m pytest
git diff --check
git status --short
~~~

The final status must distinguish the plan file, intentional refactor changes, and pre-existing dirty-worktree changes.

- [ ] Step 5: Stop at the migration gate. Do not run confirmatory cells, Builder, replay, fetch/clone, coverage, delay workloads, or Layer 2 real-agent execution.

## Expected Completion Criteria

- pact_artifact is the only active Python package root.
- Dataset code, dataset artifacts, benchmark construction, graph extraction, runs, results, configs, docs, and tests have distinct ownership.
- Canonical run evidence is append-only and separate from diagnostic logs and derived results.
- Existing artifact contents and hashes are preserved unless a separate data task explicitly changes them.
- audit-v2 frozen/deferred zones remain isolated.
- The old E2E experiment plan is visibly historical and cannot be mistaken for the active protocol.
- Full tests, import checks, path checks, and git diff --check pass.
- No production benchmark or dataset execution was triggered by the refactor.

## Out of Scope

- Implementing the Interaction Graph formula R,E,w.
- Rebuilding branch-change v3 or MergeBench outputs.
- Running discovery fit, held-out evaluation, production replay, Builder, coverage, or delay experiments.
- Implementing real coding-agent Layer 2.
- Changing dataset cohort, repository population, split, labels, extraction policy, or scoring semantics.

