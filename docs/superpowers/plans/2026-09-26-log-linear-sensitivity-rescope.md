# Log-linear sensitivity rescope: implementation and release plan

## Status

`IMPLEMENTED_PENDING_OPERATOR_GATES`

Source implementation and focused tests are complete. Canonical release remains
gated on the operator-run Python 3.12 Docker suite, real 3,888-manifest
selection, two release materializations, eight preflights, immutable image and
handoff checksums, and independent review. No benchmark was dispatched by this
implementation task.

This plan implements the advisor's direction to retain `pact_log_linear`, reduce
its empirical scope, and assign the bounded run to one operator.  No canonical
release may be materialized until the team accepts the exact sampling fraction,
strata, seed slots, repetitions, analysis label, and handling of the existing
partial ablation-r1 output described below.

## Objective

Supersede the five-method full-grid ablation-r1 release with two isolated
execution families:

1. a full-grid core ablation for deterministic price attribution; and
2. a bounded exploratory sensitivity comparing deterministic PACT with
   stochastic log-linear PACT on a pre-outcome, reproducible manifest subset.

The rescope must preserve the frozen confirmatory dataset, method
implementations, objective, graph, evaluator, parameters, primary results, and
primary claims.  It must reduce only the empirical coverage and stochastic grid
of the log-linear comparison.

## Non-goals

- Do not rerun or rematerialize primary-r2.
- Do not add the proposed external/published baselines in this branch.
- Do not change PACT, any ablation algorithm, the HiGHS watchdog, or resume
  behavior.
- Do not change `runtime_protocol_v5.yaml`, `parameters.yaml`, the frozen
  confirmatory manifests, Production G, or the evaluator.
- Do not import rows from the partial ablation-r1 run into the new releases.
- Do not delete raw, journal, CSV, release, or lock files from any previous run.
- Do not broaden historical release compatibility beyond retaining validation
  of the already-existing `primary_ablation` family.

## Phase 0: scientific policy signoff

Record one protocol amendment, signed before any log-linear outcomes are
opened, with all of the following decisions:

1. The original full `primary_ablation` grid is superseded for operational
   feasibility; it is not silently reinterpreted.
2. The three deterministic price ablations remain confirmatory and run on the
   complete frozen manifest set.
3. The log-linear comparison is labelled `EXPLORATORY_SENSITIVITY`; it does not
   support a confirmatory RQ3 claim.
4. The subset is exactly 25% of the 3,888 frozen manifests: 972 manifests total,
   243 selected from each existing source shard.
5. Selection uses only frozen pre-outcome metadata.  It must never read method
   output, cost, solver outcome, trace size, runtime, or completion state.
6. Selection is stratified within each source shard by
   `(repository_id, N, interaction_control_class)` and is deterministic under
   the algorithm below.
7. Log-linear sensitivity uses seed slots `{0, 2, 4}` and repetitions `{0, 1}`.
8. One operator runs all four sensitivity shards sequentially.  This is an
   assignment choice, not permission to collapse provenance across shards.
9. Existing partial ablation-r1 output is retained as superseded operational
   evidence and excluded from inferential analysis.

If the team changes any number above, update this plan and its tests before
implementation.  Do not encode a different choice only in a runbook command.

## Frozen execution design

### Core ablation

Cell-plan family: `primary_ablation_core`

```text
methods:
  pact
  pact_no_prices
  pact_congestion_only
  pact_conflict_only
gamma: 1.0
seed slots: 0, 1, 2, 3, 4, 5
repetitions: 0, 1, 2, 3, 4, 5
manifests: 972 per shard, 3,888 total
cells: 139,968 per shard, 559,872 total
```

Count per shard: `972 * 4 methods * 6 slots * 6 repetitions = 139,968`.

### Log-linear sensitivity

Cell-plan family: `log_linear_exploratory`

```text
methods:
  pact
  pact_log_linear
gamma: 1.0
seed slots: 0, 2, 4
repetitions: 0, 1
selected manifests: 243 per shard, 972 total
cells: 2,916 per shard, 11,664 total
expensive log-linear cells: 1,458 per shard, 5,832 total
```

Including `pact` in this release is required.  It provides an in-family paired
reference with the same manifests, seed slots, repetitions, release identity,
and execution image.  Do not borrow PACT rows from primary-r2 or the core
ablation during sensitivity analysis.

PACT is expected to add little runtime compared with log-linear.  The expensive
work remains the 5,832 log-linear cells, approximately 24 times fewer than the
original 139,968 log-linear cells.

## Deterministic subset algorithm

Implement the selector as pure code in:

`artifact/pact_artifact/data/confirmatory/log_linear_subset.py`

Expose a thin CLI in:

`artifact/scripts/materialize_log_linear_subset.py`

Inputs:

- frozen `manifest_index.jsonl`;
- the four canonical full runlists;
- requested total `972`;
- requested per-shard count `243`;
- selection namespace `pact/confirmatory/v6/log-linear-sensitivity-r1`.

For each source shard:

1. Resolve every runlist path to exactly one row in the frozen manifest index.
2. Fail on duplicate, missing, foreign, or cross-shard manifests.
3. Group rows by `(repository_id, N, interaction_control_class)`.
4. Assign a quota to every non-empty stratum.  Give each non-empty stratum one
   row first, then distribute remaining capacity proportionally with the
   largest-remainder method.  Break quota ties by canonical UTF-8 stratum key.
5. Within a stratum, sort by:

   ```text
   SHA256(
     "pact/confirmatory/v6/log-linear-sensitivity-r1\0" +
     episode_id + "\0" + manifest_checksum
   )
   ```

6. Select the first `quota` rows and serialize them in canonical
   `(repository_id, N, interaction_control_class, episode_id)` order.
7. Require exactly 243 selected manifests for the shard and 972 overall.

The selector must emit:

- `runlists/shard-01.txt` through `shard-04.txt`;
- `selection_manifest.jsonl`, containing source identity and stratum metadata;
- `selection_report.json`, containing policy, counts, coverage, source hashes,
  output hashes, and selector revision;
- `selection_lock.json`, containing the canonical selection identity and the
  SHA-256 of every selector output.

Atomicity requirements:

- write to a staging directory on the same volume;
- validate all outputs before finalization;
- atomically rename into a destination that must not already exist;
- never overwrite the original full runlists or a previous selection.

## Implementation sequence

### 1. Record supersession without deleting evidence

Add an entry to the existing supersession mechanism for
`confirmatory_v6_active_v5_ablation_r1`:

- reason: approved log-linear feasibility rescope;
- status: `SUPERSEDED_INCOMPLETE_NOT_FOR_ANALYSIS`;
- replacement releases: core-r2 and log-linear-sensitivity-r1;
- explicitly retain partial output and its checksums.

Stopping a running r1 container is an operator action.  The implementation must
not delete, rewrite, migrate, or mark partial rows as belonging to a new release.

### 2. Implement and test the subset selector

Add the pure selector and CLI described above.  Keep file I/O and canonical
serialization outside the allocation function so quota behavior can be tested
without the 3,888-manifest dataset.

Tests belong in:

`artifact/tests/confirmatory/test_log_linear_subset.py`

They must cover:

- input-order independence;
- exact 243-per-shard and 972-total counts;
- exact source-shard membership;
- repository, N, and interaction-class coverage report;
- deterministic quota and hash tie-breaking;
- duplicate/missing/foreign manifest rejection;
- changed source checksum rejection;
- one-byte output tamper rejection;
- proof that no outcome/runtime field is accepted as a selector input.

### 3. Add two active cell-plan families

Add `primary_ablation_core` and `log_linear_exploratory` to the shared family
validation and serialization seams, including at least:

- `artifact/pact_artifact/coordination/provenance.py`;
- `artifact/pact_artifact/coordination/release_contract.py`;
- `artifact/pact_artifact/coordination/trace/schema.py`;
- `artifact/pact_artifact/coordination/execution_context.py`;
- `artifact/scripts/check_setup.py`;
- `artifact/scripts/run_slice.py`;
- `artifact/scripts/materialize_cell_plan_lock.py`;
- analysis/reproduction CLI family choices.

Keep the old `primary_ablation` family readable so r1 evidence remains
verifiable, but it must not be an accepted target for the new active
materializer.

Centralize exact family semantics in one module/helper:

```text
primary_ablation_core:
  methods = pact + three deterministic price ablations
  slots = all protocol slots
  repetitions = all protocol repetitions
  manifests = complete source runlist

log_linear_exploratory:
  methods = pact + pact_log_linear
  slots = 0, 2, 4
  repetitions = 0, 1
  manifests = locked selected runlist
```

Validators must reject extra or missing methods, slots, repetitions, manifests,
gammas, and mixed family identities.

### 4. Extend release materialization with explicit scopes

Extend `artifact/scripts/materialize_confirmatory_active_v5_release.py` with
explicit required scopes:

```text
--scope primary
--scope ablation-core
--scope log-linear-sensitivity
```

Do not retain `--scope ablation` as an active release target; if retained for
historical verification, it must fail with a clear superseded message during
new materialization.

For `ablation-core`, use the four complete canonical source runlists and emit:

```text
release root: confirmatory_v6_active_v5_ablation_core_r2
run id: confirmatory-v6-active-v5-ablation-core-r2-shard-NN
family: primary_ablation_core
```

For `log-linear-sensitivity`, require and verify `selection_lock.json`, use only
the four selected runlists, and emit:

```text
release root: confirmatory_v6_active_v5_log_linear_sensitivity_r1
run id: confirmatory-v6-active-v5-log-linear-sensitivity-r1-shard-NN
family: log_linear_exploratory
```

Both scopes must use new namespaces and must refuse existing output roots.
Release descriptors must bind the frozen dataset, source full runlists,
selection lock when applicable, method set, slots, repetitions, cell count,
source revision/tree, image ID, protocol checksum, parameters checksum, and
method-registry checksum.

### 5. Add exact runner aliases

Add aliases:

```text
--methods ablation-core
--methods log-linear-sensitivity
```

They must resolve in registry order to their exact method sets.  Active release
execution must compare the resolved methods with the lock and fail closed.
Neither alias may resolve to `ilp` or any primary baseline.

Retain `ablation-study` only to verify superseded r1 evidence.  New runbooks
must not dispatch it.

### 6. Split analysis scopes

Add two non-mixing analysis scopes:

`ABLATION_CORE`

- require exactly PACT plus the three deterministic price variants;
- require one `primary_ablation_core` identity;
- emit exactly three paired contrasts against PACT;
- define each effect as `(variant_cost - pact_cost) / pact_cost`, so positive
  values favor PACT and negative values favor the variant;
- apply Holm adjustment across the three core contrasts;
- keep the frozen repository aggregation, missing-data rule, bootstrap count,
  bootstrap seed, and confidence level.

`LOG_LINEAR_EXPLORATORY`

- require exactly PACT and `pact_log_linear`;
- require one `log_linear_exploratory` identity and one selection lock;
- emit one paired contrast on the selected manifests;
- report coverage by repository, N, and interaction-control class;
- label every table/JSON/figure as exploratory;
- bind `inference_class=exploratory_sensitivity` and the selection identity to
  the release, lock, execution context, trace, result row, and analysis;
- set `reportable=false`; `evidence_class=confirmatory` describes the frozen
  input source and does not promote this sensitivity to confirmatory inference;
- do not emit a confirmatory decision or merge raw rows with another family.

For both scopes, compute paired cell effects only when both method rows are
valid. Average cell effects within manifest and then within repository; the
bootstrap resamples repositories. Do not impute missing costs or manufacture
solver/objective values. A protocol-authorized `pact_log_linear`
budget-exhausted row is an observed fixed-budget result, not missing data.

Update `analysis.py`, `analyze.py`, `validate_analysis_protocol.py`,
`reproduce_results.py`, and `render_results.py` only as needed for these exact
scopes.  Existing primary analysis must remain byte-for-byte unaffected for the
same inputs.

### 7. Production-count and isolation tests

Extend focused tests to prove:

1. Core has exactly four methods and no log-linear or ILP.
2. Core has 139,968 cells per shard and 559,872 total.
3. Sensitivity has exactly PACT plus log-linear and no other method.
4. Sensitivity has 2,916 cells per shard and 11,664 total.
5. Exactly 5,832 of the sensitivity cells are log-linear.
6. Core manifests are 3,888 disjoint/exhaustive frozen manifests.
7. Sensitivity manifests exactly match the 972-row selection lock.
8. Wrong methods, slots, repetitions, manifest, gamma, selection hash, release,
   or image identity fail closed.
9. Core analysis emits exactly three contrasts.
10. Exploratory analysis emits exactly one labelled contrast.
11. Cross-family row mixing fails.
12. Existing primary-r2 validation and analysis tests still pass.
13. No ablation path spawns ILP.

Use small fixtures for logic tests plus one production-data count test against
the frozen manifest index.  Do not require benchmark execution in unit tests.

### 8. Image, release, and independent review

Because runner/validator code accepts new families, build a new uniquely tagged
runtime image.  Do not retag or replace the primary image.  Before release:

1. Verify method implementation file hashes are unchanged from the canonical
   ablation-r1 execution revision.
2. Run focused tests and `git diff --check`.
3. Have the operator run the full Python 3.12 Docker suite.
4. Build and record immutable image ID, source revision, and tracked-tree hash.
5. Materialize the selector package first.
6. Materialize core-r2 and log-linear-sensitivity-r1 from that image.
7. Run image-contained preflight for all eight release/shard pairs.
8. Generate separate ZIPs, SHA-256 inventories, runbooks, and handoff manifests.
9. Obtain independent contract, scientific, and operational review.

No benchmark is dispatched from the implementation task.

## Focused test command

The implementer should keep this list narrow and add exact new test paths as
they are created:

```powershell
uv run --all-extras --locked pytest -q `
  artifact/tests/confirmatory/test_log_linear_subset.py `
  artifact/tests/coordination/test_materialize_cell_plan_lock.py `
  artifact/tests/coordination/test_materialize_confirmatory_active_v5_release.py `
  artifact/tests/test_run_slice_protocol.py `
  artifact/tests/test_analysis_protocol.py `
  artifact/tests/test_render_results.py

git diff --check
```

Full Docker tests, real 3,888-manifest selection, release materialization,
preflight, image export, and benchmark execution are operator-run heavy steps.
The implementation agent must provide exact commands but must not run or dispatch
them without a separate request.

## Suggested commits

1. `docs: record log-linear exploratory rescope contract`
2. `feat: add deterministic log-linear manifest selector`
3. `refactor: split core and log-linear cell-plan families`
4. `feat: materialize scoped ablation releases`
5. `feat: validate scoped ablation analysis`
6. `docs: add core and log-linear operator runbooks`

Each commit must leave focused tests for its layer green.  Do not combine image
artifacts, generated releases, or benchmark output with source commits.

## Acceptance criteria

Implementation is ready for release review only when:

- the signed amendment matches this plan exactly;
- the selector is deterministic and checksum-bound;
- all production counts and method sets match the frozen design;
- primary source inputs and primary outputs are unchanged;
- method implementation hashes are unchanged;
- focused tests and full Docker suite pass;
- all eight preflights return `errors: []`;
- new image and release provenance are complete;
- ablation-r1 is recorded as superseded without deleting its evidence;
- no benchmark has been dispatched by the implementation task.
