# Deep implementation plan: N-conditioned continuous density coverage for SWE-Smith

> **Mode:** Deep/full
>
> **Scope:** plan only; no production code, dataset, manifest, or release pointer is
> changed by this plan.
>
> **Evidence mode:** GitNexus has no indexed repository in this workspace. The plan is
> therefore source-derived from the checked-out tree and the existing audit artifacts.
> The `evidence-provenance.mjs` snapshot/write helper was attempted, but cannot run on
> this Windows host (its safe writer requires Linux `/proc/self/fd` or macOS directory
> primitives; the available WSL image has no `node`). Re-anchor the evidence snapshot
> after the in-progress merge is committed before executing this plan.

## 1. Implementation context and current baseline

The active protocol is `docs/PLAN.md`, not the superseded proposal or
`docs/02_EXPERIMENT_PLAN.md`. Decision D1 fixes a static bundle model: every task has
an immutable demand `D_i`, a finite candidate placement set `A_i`, and a manifest is
the common input for every method. Decision P1 fixes
`artifact/configs/parameters.yaml` as the dimensionless parameter file.

The relevant SWE-Smith source is pinned by
`artifact/data/raw/swe_smith/ea6d7173829c7ec8fa16c22055699ff2e9188091/manifest.json`.
The normalized and Python-curated populations already exist. The frozen-64 H input
contains 25,806 valid task nodes and 826,744 task-overlap edges, where an H edge means
that two tasks in one repository share at least one `target_file`.

The existing balanced workload candidate is the chosen release basis:

- 2,999 unique tasks, exactly under the mandatory 3,000-task cap;
- 64 repositories and 64 full base revisions;
- 288 candidate episodes;
- primary N levels already represented as 4, 8, 16, 32, with 64 retained only as a
  scaling extension;
- candidate IDs equal the union of the episode task IDs;
- current artifacts are still `CANDIDATE_NOT_PROMOTED`, and the workload revision is
  not frozen.

The old implementation is structurally useful but cannot be promoted unchanged:

- `build.py` and `workload_revision/core.py` still expose absolute LOW/MEDIUM/HIGH
  tiers;
- `feasibility_frontier.py`, `overlap_calibration.py`,
  `confirmatory_adaptive.py`, and `population_sensitivity.py` contain reusable
  deterministic search/checkpoint patterns but target old absolute regions or tier
  labels;
- `artifact/configs/experiments/overlap.yaml` still declares
  `overlap_levels: [low, medium, high]`;
- existing builder-smoke manifests are unbound or labeled `builder_smoke` and cannot
  be confirmatory inputs.

The current graph evidence has the same distinction. Git-history extraction is
complete for the 64 repositories and contains COCHANGE evidence, but the frozen graph
input report still marks production G as `NOT_COMPLETE`. The graph schema and resource
type enum support IMPORT, CALL, COCHANGE, COVERAGE, and TOOL; that is only schema
capability. The current graph CLI is preparation-only and has not produced validated
IMPORT/CALL/COVERAGE evidence for the final workload.

The meaning of “density overlap threshold” in this plan is therefore a
support-aware, N-conditioned coverage rule. It must not become one universal numeric
cutoff. `actual_delta` is the continuous primary covariate; `rho`, edge count,
degree, and component structure are diagnostics. Any plot bins are descriptive
N-conditioned quantiles only.

## 2. Goal and non-goals

### Goal

Build a deterministic, auditable pipeline that takes the balanced 2,999-task
candidate universe, computes the attainable H-density lattice for each N and
repository, reports support/frontiers without interpolation, selects a pre-registered
coverage set, and emits data sufficient to build frozen production Episode Manifests.

The final artifacts must make it possible to answer, for every requested N and
coverage target:

1. what actual `delta = m/N` values are attainable;
2. which repositories and pinned revisions support each value or tolerance cell;
3. how many witnesses were searched, accepted, rejected, or proven infeasible;
4. which exact task IDs form each selected episode;
5. whether H metrics recompute from task IDs and target files;
6. whether the corresponding D1 manifest can construct valid `D_i`, `A_i`, G, and
   routable-conflict metadata.

### Non-goals

- Do not fit or calibrate `alpha`, `beta`, or `gamma` from TravisTorrent or delay
  pilots.
- Do not run coding agents, real CI, merge-conflict replay, or semantic conflict
  validation as part of density construction.
- Do not use method outcomes to select tasks, targets, thresholds, or repositories.
- Do not revive global LOW/MEDIUM/HIGH labels.
- Do not replace the balanced 2,999-task candidate with the 3,090-task source pool.
- Do not silently add a sixth N level to the confirmatory set; N=64 is scaling only.
- Do not claim that H density is real conflict, retry, or elapsed-time evidence.

## 3. Frozen protocol decisions to encode before implementation

Create one canonical density protocol configuration, preferably by replacing the
contents of `artifact/configs/experiments/overlap.yaml` with a versioned schema rather
than leaving two competing configs. The configuration must include at least:

```yaml
protocol:
  version: swesmith-density-coverage/v1
  candidate_design_id: <balanced-workload-revision-design-id>
  candidate_task_budget: 3000
  candidate_task_count: 2999
  metric_primary: actual_delta
  metric_secondary: rho
  n_primary: [4, 8, 16, 32]
  n_scaling_extension: [64]
  repository_assignment: frozen_64_before_h_construction
  use_global_overlap_tiers: false
  target_rule: n_conditioned_attainable_lattice
  target_selection: pre_registered_quantile_anchors
  non_attainable_target_policy: retain_as_unsupported
  interpolation: forbidden
  outcome_adaptation: forbidden
  seed_namespace: pact.swesmith.density-coverage.v1
```

**Decision DENSITY-1 (final for this release):** density is split only for workload
coverage, using five N-conditioned rank bands with boundaries
`q=[0.00,0.20,0.40,0.60,0.80,1.00]` and band centers
`q=[0.10,0.30,0.50,0.70,0.90]`. These bands are named `Q20_0`, `Q20_1`, ...,
`Q20_4`; they are descriptive construction labels, not LOW/MEDIUM/HIGH and not
levels in the statistical claim. The confirmatory analysis uses the numeric
`actual_delta` value, not the band label.

The boundaries and centers are calculated separately for each N from a deterministic
structural discovery panel generated from the frozen 2,999-task candidate universe.
The current 288 balanced episodes are not used to define the boundaries because they
were selected under the old tier protocol and would make the new threshold
self-referential. The discovery panel uses the fixed repository assignment, an
explicit seed namespace, and a fixed bounded witness generator; it has no method or
outcome input. Each repository contributes equally to the N-specific empirical CDF
among repositories with valid discovery support, so large repositories do not define
the thresholds by having more tasks.

For each center, first obtain the requested `delta` from the discovery CDF, then map
it to the nearest attainable integer `m/N` for that N. Ties choose the smaller m.
The requested CDF value, mapped m, achieved delta, and mapping distance are all
stored. Duplicate mapped centers at small N are merged into one attainable cell; no
artificial intermediate value is created. A mapped value with no validated witness is
`UNSUPPORTED`, not silently replaced by a nearby value.

The support gates are also fixed here. A primary N must have at least 20 distinct
Frozen-64 repositories contributing to its supported discovery range. A Q20 band is
confirmatory-supported only when at least 10 distinct repositories have a validated
witness in that band; otherwise the band remains explicitly unsupported/exploratory.
These are coverage feasibility gates, not claims that 10 or 20 is a statistical power
calculation. They are not applied by selecting replacement repositories after density
is observed.

For each N, convert an anchor to an attainable integer overlap count `m` only through
the declared N-conditioned rule. Store both the requested anchor and the achieved
`m/N`; never overwrite the request with the achieved value. For small N, the lattice
is coarse and several anchors may map to the same cell. Preserve those cells and
report the collision rather than inventing precision.

Repository assignment is fixed before density search. H construction may restrict the
2,999-task universe to the already selected repository/full-revision pairs, but it
must not select or drop repositories after inspecting density support. Empty or
unsupported repository/N cells remain explicit rows.

## 4. Architecture and ownership boundaries

Use four layers with no cross-layer re-derivation:

1. **Population/input layer.** Reads pinned SWE-Smith metadata, H nodes/edges, the
   balanced task pool, selected repositories, and full revisions. It verifies hashes
   and membership only.
2. **Density layer.** Builds induced H subgraphs, computes `m`, `actual_delta`, `rho`,
   degree/component diagnostics, target support, and deterministic witness search.
   It has no method, outcome, CI, or parameter-fitting dependency.
3. **Manifest layer.** Converts selected tasks to immutable `TaskDemand` values,
   generates `A_i` through the frozen placement generator, loads the production G
   evidence, computes routable conflict share, and binds the parameter-file checksum.
4. **Runner/evaluator layer.** Loads a validated manifest through
   `coordination/adapter.py`; it does not rebuild H/G, task pools, thresholds, or
   parameters.

Keep H and G separate. H uses task target-file overlap to construct episodes. G must
come from the declared evidence class and provenance. If production G has only
target-file overlap, record the circularity and downgrade the claim about density as
an independent factor; do not hide this by renaming H edges as G evidence.

## 5. Data contracts and invariants

### 5.1 Input contract

The density command accepts only:

- the immutable SWE-Smith revision/checksum;
- selected repository table with `repository_id` and `base_commit_full`;
- H nodes with `instance_id`, repository, full base revision, and normalized
  `target_files`;
- H edges or a reproducible edge builder;
- the balanced `task_pool_candidate.parquet` and balanced episode candidate;
- the versioned density protocol config.

Reject inputs when any of the following occurs: task ID not in H nodes, repository or
full revision mismatch, duplicate task IDs, task pool count other than 2,999, task
pool not equal to the union of selected episode task IDs, target files missing or
non-normalized, H edge asymmetry/duplicates, or checksum mismatch.

### 5.2 Metric contract

For an episode of N tasks:

```text
m       = number of tasks with at least one induced H neighbor
delta   = m / N
rho     = 2 * |E(H[E])| / (N * (N - 1))
```

The implementation must recompute these from the task IDs and canonical target-file
sets. Persisted candidate metrics are evidence to compare, not an authority. The
row must also carry edge count, average/max degree, connected component count and
largest-component fraction, plus the exact induced edge evidence or its checksum.

### 5.3 Density support contract

Each `(repository_id, full_revision, N, target_cell)` gets one explicit support row
with statuses such as `SUPPORTED`, `UNSUPPORTED_LATTICE`, `SEARCH_EXHAUSTED`,
`PROVEN_INFEASIBLE`, or `INPUT_INVALID`. A zero witness count is valid information and
must not be converted to a missing row or a nearby target.

A support row must distinguish:

- requested target/quantile;
- attainable lattice count/value;
- tolerance, if any;
- witnesses evaluated and accepted;
- supporting repositories;
- search budget and termination reason;
- proof status versus empirical non-discovery.

No target may be called “infeasible” solely because a bounded randomized search found
no witness. Reserve `PROVEN_INFEASIBLE` for a checkable certificate such as task
population size, an impossible lattice count, or a valid graph bound.

### 5.4 Manifest contract

Use the existing D1 types in `coordination/workload/`:

- `TaskDemand` is D_i: repository resources at one frozen granularity and required
  tests;
- `CandidateGeneration` and `generate_candidates` define A_i;
- `AbstractInteraction` and `RoutableConflictReport` encode G and routability;
- `EpisodeManifest` is the common frozen input.

The production manifest bridge must add density metadata to `notes` or bump the
manifest schema if the fields are semantically required. At minimum record
`actual_delta`, `rho`, N, H checksum, H construction protocol, candidate-task-pool
checksum, G evidence class/checksum/provenance, capacity topology, seed, activation
order, `parameters_file_checksum`, code/protocol commit, and
`evidence_class: confirmatory`.

For confirmatory manifests, `parameters_file_checksum` must equal the canonical
SHA-256 of `artifact/configs/parameters.yaml`. `builder_smoke` is the only permitted
unbound class and must never enter final result paths.

## 6. Implementation sequence

### Step 0 — Merge and clean-state gate

Before editing implementation files, finish the current `audit-v2` merge in
`feature/fetch-data`, preserve the resolved staged changes, and create a merge commit
only under the user's merge workflow. Re-run the plan's source inventory after the
commit because the current HEAD is `e8be6e6...` with `MERGE_HEAD=38c6030...` and a
dirty index. Do not freeze data from this intermediate state.

Acceptance:

- no unmerged paths;
- merge commit and protocol commit are recorded;
- `git diff --check` is clean;
- the worktree state used for all subsequent hashes is documented.

### Step 1 — Define the density protocol schema and config loader

Files:

- `artifact/configs/experiments/overlap.yaml`;
- add a focused loader, e.g.
  `artifact/pact_artifact/data/benchmark/concurrent_swe/density_protocol.py`;
- add/update config tests under `artifact/tests/`.

Implement typed validation for N levels, target anchors, lattice conversion,
non-attainable policy, seed namespace, candidate design ID, fixed repository policy,
and the explicit ban on legacy tier names. The loader should compute a canonical
config digest and reject unknown keys that could silently alter selection.

Required behaviors:

- `N=4,8,16,32` are primary; N=64 is marked scaling;
- requested targets and achieved lattice targets are separate fields;
- target order is deterministic;
- no `low`, `medium`, or `high` value is accepted as a density condition;
- no method result, CI field, or wall-clock parameter can be loaded by this layer.

### Step 2 — Build a candidate-universe adapter

Files:

- add
  `artifact/pact_artifact/data/benchmark/concurrent_swe/density_population.py`;
- reuse validation helpers in
  `workload_revision/core.py` and `workload_revision/audit.py` where semantics match;
- add `artifact/tests/test_density_population.py`.

The adapter loads the balanced 2,999 task pool, joins it to H nodes, validates the
64 frozen repository/full-commit identities, and emits a canonical in-memory mapping
`task_id -> {repository_id, base_commit_full, target_files, test_evidence}`. It must
recompute the pool checksum and H input checksum. It must retain the source 3,090-task
count only as an audit comparison, never as an implicit fallback.

Add a command/report that shows exact membership differences. Any difference is a
hard stop; do not repair by taking the 3,090-task source union.

### Step 3 — Extract a pure N-conditioned density engine

Files:

- add `artifact/pact_artifact/data/benchmark/concurrent_swe/density_coverage.py`;
- optionally move only genuinely generic helpers out of
  `feasibility_frontier.py`/`overlap_calibration.py`; keep compatibility wrappers if
  existing audits depend on them;
- add `artifact/tests/test_density_coverage.py`.

Expose pure functions with no filesystem or method dependency, for example:

```python
induced_metrics(task_ids, target_files, h_edges) -> DensityMetrics
attainable_target(n, requested, rule) -> TargetCell
support_summary(witnesses, protocol) -> list[SupportRow]
coverage_selection(witnesses, protocol) -> list[EpisodeWitness]
```

`induced_metrics` must use the same normalized target-file definition as H building,
canonicalize edge ordering, and return exact `m`, `delta`, `rho`, degrees and
components. `attainable_target` must fail or mark unsupported according to config;
it must never silently round a target. `coverage_selection` must be deterministic
under the declared seed and preserve repository assignment.

Keep the algorithm independent from `absolute_tier`, `quantile_tier`, and all old
LOW/MEDIUM/HIGH helpers. Existing tier functions can remain for historical audit
reproduction, but the production density path must not call them.

### Step 4 — Implement deterministic witness search with resumable checkpoints

Files:

- add `artifact/pact_artifact/data/benchmark/concurrent_swe/density_search.py`;
- adapt checkpoint discipline from `confirmatory_adaptive.py` only where it does not
  inherit absolute regions;
- add `artifact/tests/test_density_search.py`.

Search per fixed `(repository, full_revision, N, target_cell)` using a seed derived
from protocol version, candidate design ID, repository, full revision, N, target
cell, and restart number. Search order must be stable and independent of worker count.
Checkpoint identity must include input/config/code digests and reject incompatible
resume files.

Use bounded strategies in a fixed order:

1. exact enumeration for populations small enough to complete;
2. deterministic constructive witnesses using H file postings;
3. bounded local swaps/restarts;
4. a proof/certificate check for impossible counts or population bounds.

Each accepted witness is validated by recomputing metrics from source task IDs. Keep
multiple structurally distinct witnesses when the protocol requests diversity, but do
not alter the requested target or select by method outcome. Record all termination
reasons and distinguish exact, heuristic, and exhausted search.

### Step 5 — Produce support/frontier and threshold-decision reports

Files:

- add report generation under
  `artifact/pact_artifact/data/benchmark/concurrent_swe/density_report.py`;
- extend or replace the density-specific parts of
  `workload_revision/analysis.py` and `workload_revision/report.py`;
- add `artifact/tests/test_density_report.py`.

Reports must include:

- attainable `actual_delta` support per N and repository;
- global descriptive distribution by N, with no natural categories;
- repository-conditioned support matrix;
- target-to-achieved lattice mapping;
- `rho` and structural diagnostic distributions;
- common-support intersection across the repositories used in a comparison;
- explicit empty/unsupported cells and reasons;
- candidate-pool and H/G provenance checks;
- a decision record stating whether the requested coverage rule is supported.

The “threshold” output is a support frontier or admissibility boundary, not a claim
that one delta value has the same meaning for every N. Do not collapse repository
variation into a single cutoff. Do not infer a continuous value between lattice
points. Quantile bands may be used in figures only if labeled as N-conditioned
descriptive bins.

### Step 6 — Reconcile the balanced candidate with the new density protocol

Files:

- add `artifact/pact_artifact/data/benchmark/concurrent_swe/candidate_reconcile.py`;
- add `artifact/tests/test_candidate_reconcile.py`;
- retain the existing balanced candidate under its immutable design ID.

Recompute every one of the 288 candidate episodes using the new engine. Produce a
reconciliation report containing:

- old persisted `delta/rho` versus recomputed values;
- legacy tier labels, if present, explicitly marked `legacy_diagnostic`;
- new actual-delta target cell/quantile metadata;
- repository/N support status;
- task membership and reuse statistics;
- whether the 2,999 pool remains exactly the selected union.

Do not re-optimize the task pool merely to make density cells look balanced. If the
new coverage rule cannot be met with the balanced pool, report the unsupported cells
and stop for a protocol decision. The default release decision remains the 2,999
candidate, because the 3,000-task cap is mandatory.

### Step 6a — Quarantine and migrate legacy absolute-tier data

Files:

- add `artifact/pact_artifact/data/benchmark/concurrent_swe/legacy_tier_migration.py`;
- add `artifact/tests/test_legacy_tier_migration.py`;
- update the density report and reconciliation outputs, not the raw historical files.

Treat every old `LOW`, `MEDIUM`, and `HIGH` value as a historical annotation with
`evidence_class=legacy_structural_audit`. Raw parquet/JSON and old reports remain
immutable for provenance. They must not be deleted or rewritten to look continuous.

Create a derived migration view with separate fields:

```text
legacy_tier          = original LOW/MEDIUM/HIGH value, if present
legacy_tier_status   = QUARANTINED_LEGACY
actual_delta         = recomputed m/N from H
rho                  = recomputed H diagnostic
density_band         = new N-conditioned Q20 band, only after discovery
production_eligible  = false until all new gates pass
```

The migration validator must prove that removing `tier` from the production selection
key does not change task IDs, repository/full-revision identity, N, seed, or candidate
pool membership. It must also prove that the old tier was not used to compute the new
percentile boundaries. A production code path that reads `absolute_tier`,
`quantile_tier`, or a legacy `tier` field for selection must fail validation.

The 288 current balanced episodes may be retained as `legacy_episode_manifest` for
reconciliation, but they are not the discovery distribution and are not allowed to
define threshold values. Each row must be revalidated from task IDs and target files;
stale persisted density or tier values are reported, not silently corrected in place.

The migrated production record must only use `actual_delta`, N-conditioned support,
repository assignment, and the declared structural diagnostics. If a production G
edge is available only as COCHANGE, record `evidence_class=cochange` and the historical
cutoff/provenance. Do not fill missing IMPORT, CALL, or COVERAGE columns with empty
placeholders and do not claim those edge types were measured.

### Step 7 — Build the production Episode Manifest bridge

Files:

- add
  `artifact/pact_artifact/data/benchmark/concurrent_swe/production_manifest.py`;
- if necessary, extend
  `artifact/pact_artifact/coordination/workload/manifest.py` with a versioned density
  metadata field instead of overloading `notes`;
- use existing `demand.py`, `placement.py`, `routable.py`, and `adapter.py`;
- add `artifact/tests/coordination/workload/test_production_manifest.py`.

For each selected episode:

1. resolve each task to its pinned repository snapshot and required test evidence;
2. construct `TaskDemand` at one declared granularity;
3. generate `A_i` with the frozen workspace/worker topology;
4. independently validate candidate-demand equivalence;
5. load only declared production G evidence and reject dangling/future edges;
6. compute and store routable conflict share and its diagnostics;
7. store H metrics and H checksum separately from G provenance;
8. bind `artifact/configs/parameters.yaml` checksum;
9. assign deterministic seed and activation order;
10. set `evidence_class=confirmatory` only after all gates pass.

Use `build_manifest` and `EpisodeManifest.validate` as the final structural gate.
Do not make the runner infer `D_i`, `A_i`, H, G, density, or parameters from raw
parquet. A parameter mismatch must fail in `require_parameters_binding`/`adapt`.

### Step 8 — Add freeze, shard, and release gates

Files:

- add `artifact/pact_artifact/data/benchmark/concurrent_swe/freeze_density.py`;
- add `artifact/tests/test_density_freeze.py`;
- update the reproduction documentation, likely
  `artifact/interaction_graph_v1/workload_revision_v1/<design-id>/REPRODUCE.md`
  generation rather than hand-editing an output;
- update `Makefile` only if a stable top-level command is needed.

The freeze command must write a new immutable output directory containing:

- canonical protocol/config and its checksum;
- candidate task pool and checksum;
- H inputs/induced edges and checksum;
- G evidence, provenance and checksum;
- one JSON manifest per episode or a canonical JSONL manifest index;
- manifest checksums;
- support/frontier/reconciliation reports;
- validation report;
- disjoint shard lists;
- code/protocol commit and runtime inventory.

Freeze only when every gate passes:

1. pinned source and candidate pool identities match;
2. exactly 2,999 unique candidate tasks are used;
3. every episode has unique task IDs and correct N;
4. H metrics recompute exactly within the declared numeric tolerance;
5. unsupported cells are represented, not interpolated;
6. target selection is seed/restart deterministic;
7. repository assignment and full revisions did not change after support inspection;
8. all D1 equivalence checks pass;
9. G evidence is valid, routed, and free of future leakage;
10. routable conflict share recomputes;
11. parameter checksum matches `parameters.yaml`;
12. every final manifest is `confirmatory` and every smoke artifact is excluded;
13. shard lists are disjoint and cover the intended manifest set exactly.

The freeze command must fail closed if the repository is still in a merge, if the
parameter file changed, or if an existing frozen pointer would be overwritten.

## 7. Test and verification plan

### Unit/property cases

Add tests for:

- exact H recomputation from target files and canonical edge ordering;
- `delta=0` episodes with isolated tasks;
- N-dependent lattice values, including rejection/unsupported status for
  non-attainable requests;
- target collisions at small N without fabricated intermediate values;
- deterministic seeds, restart order, worker-count-independent output, and checkpoint
  resume;
- distinction between proven infeasibility and bounded search exhaustion;
- fixed repository/full-revision assignment;
- exact balanced pool membership and 2,999 budget enforcement;
- no production-path call to legacy tier labels;
- candidate-demand equivalence for every A_i;
- required parameter binding for confirmatory manifests;
- G dangling edge and future-cutoff rejection;
- routable-conflict share recomputation;
- activation-order permutation and disjoint shard coverage.

Retain the old overlap tests as historical compatibility tests, but change/add
assertions so they clearly state that their absolute regions are diagnostic legacy
artifacts, not confirmatory density conditions.

### End-to-end checks

From a clean post-merge worktree, run in this order:

```powershell
python -m pytest
make test
git diff --check
```

Then run the density audit/search/reconcile/freeze commands with the exact pinned
config and record their output directory and hashes. Run validation again from the
frozen output only; the runner must not read raw SWE-Smith or regenerate density.

The final verification must include a negative test that changes one byte in
`parameters.yaml` or one H/G input and confirms the run fails with a checksum or
identity error. Restore the test copy; never mutate the canonical parameter file.

## 8. Expected output layout

Create a new versioned design directory under
`artifact/interaction_graph_v1/workload_revision_v1/<new-design-id>/`, never modify
the existing design directory or `CURRENT` during candidate development. A suggested
layout is:

```text
inputs/
  protocol.yaml
  input_inventory.json
  candidate_pool.parquet
  h_nodes.parquet
  h_edges.parquet
  g_provenance.json
data/
  density_witnesses.parquet
  density_support_by_repo_N.csv
  density_frontier.csv
  candidate_reconciliation.parquet
  episode_manifests/*.json
  shard_lists/*.jsonl
reports/
  density_coverage_report.json
  threshold_decision.json
  d1_manifest_validation.json
  freeze_validation.json
runtime/
  commands.json
  code_hashes.json
```

Every path in the manifest must be relative to the immutable design directory or be
represented by a content checksum and a stable provenance reference. A report may
point back to the raw artifact, but a production runner must not need to rediscover
it.

## 9. Risks and explicit handling

| Risk | Detection | Required response |
|---|---|---|
| Small-N delta lattice is too coarse | target-to-achieved mapping and duplicate cells | retain exact lattice values; report coarse support; do not interpolate |
| Candidate pool cannot cover all requested cells | repository/N support matrix | keep unsupported rows; revise coverage rule only before freeze and record new protocol version |
| Search exhaustion is mistaken for infeasibility | termination/proof fields | label `SEARCH_EXHAUSTED`, never `PROVEN_INFEASIBLE` |
| Density-driven repository reselection | compare selected repository table/hash before and after search | hard fail; assignments are frozen before H support analysis |
| Legacy tier leaks into production | config/schema validation and tests | reject tier fields in production selection; retain only as legacy diagnostics |
| H and G collapse into the same signal | evidence class/source comparison | use independent co-change/call/import evidence if validated; otherwise narrow claims and record threat |
| Future leakage in G | cutoff check on every historical edge | reject the edge, do not merely warn |
| D_i/A_i is under-specified | manifest validation and materialized candidate checks | fail before confirmatory labeling; use F1 if candidate space is degenerate |
| Parameter drift | file checksum and negative mutation test | create a new protocol/design/run ID; never patch a frozen run |
| Merge-state provenance is unstable | `MERGE_HEAD`, unmerged status, source snapshot | finish merge and re-anchor all hashes before execution |
| 2,999 selection loses diversity | existing reuse/Jaccard/diversity report plus reconciliation | report as a design tradeoff; do not exceed budget or tune after method results |

## 10. Files expected to change

Likely new files:

- `artifact/pact_artifact/data/benchmark/concurrent_swe/density_protocol.py`
- `artifact/pact_artifact/data/benchmark/concurrent_swe/density_population.py`
- `artifact/pact_artifact/data/benchmark/concurrent_swe/density_coverage.py`
- `artifact/pact_artifact/data/benchmark/concurrent_swe/density_search.py`
- `artifact/pact_artifact/data/benchmark/concurrent_swe/density_report.py`
- `artifact/pact_artifact/data/benchmark/concurrent_swe/candidate_reconcile.py`
- `artifact/pact_artifact/data/benchmark/concurrent_swe/production_manifest.py`
- `artifact/pact_artifact/data/benchmark/concurrent_swe/freeze_density.py`
- corresponding tests under `artifact/tests/` and
  `artifact/tests/coordination/workload/`.

Likely modified files:

- `artifact/configs/experiments/overlap.yaml` — replace the old tier config with the
  versioned density protocol;
- `artifact/pact_artifact/data/benchmark/concurrent_swe/workload_revision/core.py` —
  only to expose shared metric/reproducibility helpers without making legacy tiers
  part of the new path;
- `workload_revision/analysis.py`, `report.py`, and `__main__.py` — route new stages
  and report types, while preserving historical audit commands;
- `artifact/pact_artifact/coordination/workload/manifest.py` — only if schema-level
  density/H/G metadata is needed;
- `Makefile` — only for a stable density pipeline command;
- documentation for reproduction and data-status interpretation.

Do not edit raw SWE-Smith bytes, existing frozen-64 source artifacts, old deferred
Merge-Bench/TravisTorrent artifacts, or the existing candidate output in place.

## 11. Definition of done

This work is ready for supervisor/release review when a clean checkout can:

1. verify the immutable SWE-Smith source and the balanced 2,999-task candidate;
2. run the density pipeline deterministically from the versioned config;
3. reproduce H `delta`/`rho` from task IDs and target files;
4. show N-conditioned support/frontiers and unsupported cells without interpolation;
5. prove repository assignment was fixed before density selection;
6. distinguish exact/proven/heuristic/search-exhausted statuses;
7. build and validate every production Episode Manifest with D_i, A_i, H/G
   provenance, routable conflict share, capacity, seed/order, and parameter checksum;
8. fail closed on stale inputs, future G evidence, missing candidates, or parameter
   mismatch;
9. freeze manifests and disjoint shards with code/config/artifact checksums;
10. pass `python -m pytest`, `make test`, and `git diff --check`.

Until all ten hold, the output remains `candidate`, `exploratory`, or `blocked`; it
must not be labeled confirmatory.

## 12. Execution order after approval

Execute the steps in order: merge gate, protocol/config, population adapter, pure
metric engine, deterministic search, support reports, candidate reconciliation,
production manifest bridge, then freeze/shards. At each boundary, keep a validation
report and stop on mismatch. Do not start method runs between the reconciliation and
freeze stages.

The first implementation checkpoint should be the config plus pure metric engine and
its tests. The second should be the full 2,999-task support report. The third should
be one real repository's D1 manifest validation. Only after these checkpoints pass
should the full 64-repository manifest build run.

## 13. Handoff choice

This document is the implementation-ready plan. The next action can be either:

- execute the plan step-by-step in the current worktree after the merge commit; or
- review/adjust the exact quantile-anchor and support-floor values first, then create
  a new protocol version before implementation.

The 2,999-task candidate and the continuous N-conditioned density design are already
fixed by the user's release decision; only the explicit coverage-anchor/support
parameters remain to be approved before they become confirmatory protocol values.
