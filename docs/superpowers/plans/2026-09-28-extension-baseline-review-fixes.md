# ALNS/DGLS confirmatory-extension review fixes

## Status

`IMPLEMENTED_RELEASE_IMAGE_BUILT_PENDING_READINESS_SAMPLE`

Replacement image built and archive-verified from commit `7990e196`:
`pact-multiagent:extension-baselines-7990e196`, image ID
`sha256:38f34dd501bc2ad78e6ee1e7f20057eeec4954f1ae9495855bc1ecb18ea4a60c`,
TAR SHA-256
`11ff3818e76dedde02bfd985a8ef602db9592b77339f06fba83d0af125731657`.
The bounded readiness sample and final dispatch preflight remain pending.

Three of four team members accepted the scientific policy below on 2026-09-28.
The code and focused tests now implement the policy. The confirmatory
ALNS/DGLS extension has not started. The existing
`1ad6c899` image, sidecar and TAR are historical handoff material and must be
superseded before any confirmatory extension dispatch.

## Objective

Produce a new confirmatory-extension revision in which:

1. ALNS completes exactly 64 iterations in every production cell;
2. ALNS repair scores an insertion by its exact incremental marginal against
   tasks already assigned in the partial state;
3. ALNS acceptance and the returned incumbent are checked with the canonical
   full-allocation evaluator;
4. candidate evaluations, completed iterations and full-objective evaluations
   are recorded as separate diagnostics and are never described as equivalent
   effort to DGLS rounds or candidate evaluations;
5. an active confirmatory release accepts exactly the ordered method tuple
   `pact,alns,dgls`;
6. DGLS excludes unary local modifier updates from network-message counts; and
7. the runbook loads, assigns, validates and records one immutable image ID.

This is a new scientific implementation identity.  No result produced by an
older ALNS implementation may be relabelled as a result of this revision.

## Frozen decisions

### ALNS repair score

For a partial assignment `S`, task `i` and candidate `c`, define:

```text
incremental_marginal(i, c | S)
  = unary(i, c)
  + sum(pair(i, c, j, S[j]) for j in assigned tasks S)
```

The unary and pair factors come from the validated affine PACT objective
factorization.  Their sum is exactly the increase in that objective when
`i -> c` is added to the current partial assignment.  Unassigned tasks have no
temporary placement and their candidate lists are not read while scoring `i`.

This quantity is exact for the current partial assignment.  It is not a claim
that the insertion is globally optimal after later tasks are repaired.

Greedy insertion chooses the smallest marginal, then the frozen placement sort
key.  Regret-2 recomputes every remaining task's options after each insertion,
uses the difference between its two smallest marginals as regret, and retains
the existing deterministic task and placement tie rules.

### ALNS stopping and accounting

- Production target: `max_iterations = 64` completed ALNS iterations.
- `MaxIterations` is the search stop rule.  Candidate or full-objective
  evaluation counters must not interrupt a repair or terminate a production
  run.
- `CoordinationResult.decisions` is the number of completed iterations.
- `decision_unit` is `completed_iterations`.
- A run that reaches all 64 iterations terminates as `completed`.
- A caller-supplied `RunBudget.max_decisions < 64` may bound a test or
  non-confirmatory run to fewer iterations; production runner construction
  must make 64 available and tests must prove that production-sized instances
  complete 64.
- `candidate_evaluations` counts candidate marginal scores.
- `full_objective_evaluations` counts calls to the canonical evaluator on
  complete allocations, including the independent final-incumbent check.
- Keep `iterations`, `candidate_evaluations` and
  `full_objective_evaluations` distinct in traces and documentation.  Do not
  normalize them into a common effort measure with DGLS.

### Canonical objective boundary

Incremental marginal scoring is an ALNS repair heuristic.  It does not replace
the common evaluator.  Every complete repaired state used by ALNS acceptance
is scored by the canonical evaluator.  Before returning, recompute the final
incumbent cost independently with the canonical evaluator and require agreement
with the stored best cost within the existing numeric tolerance.

### Identity changes

Add the following frozen semantic fields to `ALNSConfig` and the YAML file so
they participate in `config_hash`:

```yaml
budget_policy: completed_iterations_v1
repair_scoring: exact_partial_incremental_marginal_v1
full_objective_policy: canonical_complete_allocation_v1
```

The source revision, tracked-tree hash, ALNS config hash, image ID, TAR hash and
extension metadata must therefore all differ from the superseded kit.

## Non-goals

- Do not change PACT, the frozen manifests, parameters, graph, delay model,
  common evaluator or DGLS search trajectory.
- Do not claim equal compute, messages, rounds or candidate effort across
  ALNS and DGLS.
- Do not tune destroy fraction, operator weights, cooling, seeds or tie rules
  from confirmatory outcomes.
- Do not delete or overwrite the existing image sidecars or archives.
- Do not dispatch a confirmatory extension from a dirty worktree or before the
  measured readiness gate passes.

## Implementation sequence

### 1. Add failing ALNS marginal tests

Files:

- `artifact/tests/coordination/test_established_baselines.py`

Add tests that establish the new contract before changing the operator:

1. For random partial assignments, compare the incremental marginal with an
   independent oracle: factorized cost after adding the task minus factorized
   cost before adding it.
2. Compare the same marginal with the difference returned by `system_cost` on
   two independently constructed partial `Allocation` values: `S` and
   `S + {i -> c}`.  This is a test oracle only; runtime acceptance continues to
   use complete allocations.
3. Reverse the candidate order of one or more still-unassigned tasks and prove
   all scores, rankings and chosen insertion for the target task are unchanged.
4. Prove candidate order for the target task affects only the documented tie
   break, not unequal scores.
5. Prove greedy and regret-2 return complete feasible allocations and regret-2
   recomputes scores after every insertion.
6. Remove the tests that encode first-candidate temporary completion.

The order-invariance test must contain at least two removed tasks.  Reordering
only the task currently being scored would not detect the reviewed defect.
`CandidateSet` normally canonicalizes its order, so the regression test must
use an explicit test-only reordered representation (or a sentinel collection)
after factor construction.  It must demonstrate that the marginal helper does
not enumerate or index any still-unassigned task's candidates.

### 2. Implement pure incremental marginal scoring

Files:

- `artifact/pact_artifact/coordination/baselines/alns/operators.py`
- `artifact/pact_artifact/coordination/baselines/alns/state.py`
- optionally a small pure helper under
  `artifact/pact_artifact/coordination/baselines/alns/`

Actions:

1. Construct or attach one immutable `PairwiseFactorization` for the instance;
   do not rebuild pair tables for each candidate.
2. Replace `_complete_with()` and `_insertion_cost()` with a pure marginal
   helper that reads only the trial task, its candidate and assigned bundles.
3. Increment `candidate_evaluations` once per candidate score without
   incrementing the full-objective counter.
4. Use `math.fsum` and frozen task order for reproducible accumulation.
5. Keep all calculation code independent of filesystem, release and LLM I/O.

The existing validated `PairwiseFactorization` may be reused.  Moving it out of
the deferred MGM-2 namespace is optional and must not expand this fix unless an
import cycle or ownership problem requires it.

### 3. Add failing 64-iteration and accounting tests

Files:

- `artifact/tests/coordination/test_established_baselines.py`
- `artifact/tests/coordination/test_vertical_slice.py` only if the common
  result contract needs coverage

Required cases:

1. A production-style ALNS run completes exactly 64 iterations and returns
   `decisions == 64`, `termination == completed` and
   `decision_unit == completed_iterations`.
2. A small explicit budget below 64 completes exactly that many iterations and
   never stops halfway through repair.
3. `candidate_evaluations` is positive and independent from
   `full_objective_evaluations`.
4. Full-objective evaluations no longer equal the number of candidate scores.
5. The independently recomputed final canonical cost equals `best_cost`.
6. The same seed produces the same final allocation and all diagnostics except
   wall-clock time.
7. Trace terminal metadata carries the new decision unit, 64 completed
   iterations, both evaluation counters and the new config hash.

### 4. Change ALNS stopping, validation and diagnostics

Files:

- `artifact/pact_artifact/coordination/baselines/common.py`
- `artifact/pact_artifact/coordination/baselines/alns/solver.py`
- `artifact/pact_artifact/coordination/baselines/alns/config.py`
- `artifact/configs/methods/alns.yaml`

Actions:

1. Stop constructing ALNS with a full-objective evaluation ceiling.
2. Run `MaxIterations(min(config.max_iterations, budget.max_decisions))` and
   track only completed callbacks/iterations as decisions.
3. Delete the `EvaluationBudgetExceeded` control path from ALNS repair.
4. Preserve separate candidate and full-objective counters in the ledger.
5. Run the framework's acceptance objective only on complete `ALNSState`
   values.
6. Independently evaluate the returned incumbent and fail if it disagrees with
   the stored best value.
7. Return `completed` when the requested iteration horizon is reached.
8. Add and validate the three semantic config fields above; regenerate the
   frozen ALNS config hash and update every exact-hash assertion.

Do not change the generic result contract to make one method exceed
`RunBudget.max_decisions`.  ALNS decisions become completed iterations and must
remain within that common bound.

### 5. Add confirmatory method-set refusal tests and gate

Files:

- `artifact/scripts/run_extension_baselines.py`
- `artifact/tests/coordination/test_established_baselines.py`

For an active release require exactly:

```text
("pact", "alns", "dgls")
```

Add tests proving that missing DGLS, missing PACT, extra methods, duplicates,
unknown methods and reordered methods fail before output metadata or traces are
written.  Preserve flexible method subsets only for explicitly non-release
smoke/development runs.  The CLI default may remain development-only, but it
must never authorize a confirmatory release implicitly; preferably require
`--methods` so operator intent is explicit.

### 6. Correct DGLS network-message accounting

Files:

- `artifact/pact_artifact/coordination/baselines/dgls/solver.py`
- `artifact/tests/coordination/test_dgls.py`

Count a sync message only for a selected binary factor:

```python
messages["sync"] += sum(left != right for left, right in selections)
```

Add a unary-only instance whose unary penalty is selected deterministically.
Require a local modifier update, `sync_messages == 0`, and
`logical_messages == value_messages + gain_messages`.  Add a binary case that
still counts one point-to-point INCREMENT delivery per directed selection.
Do not change DGLS allocations, selection RNG or modifier semantics.

### 7. Fix runbook image identity and scientific wording

Files:

- `docs/CONFIRMATORY_V6_ABLATION_CORE_R2_RUNBOOK.md`
- `docs/BASELINE_PROVENANCE_ALNS_MGM2.md`
- any manuscript source that describes the extension budget

After `docker load`, assign the observed identity once and compare it with the
sidecar expectation:

```powershell
$BaselineImageId = docker image inspect $BaselineImageTag --format '{{.Id}}'
if ($BaselineImageId -ne $ExpectedImageId) {
  throw 'baseline extension image ID mismatch after load'
}
```

Use `$BaselineImageId` for `PACT_EXECUTION_IMAGE`.  Remove wording that describes
an evaluation budget as an iteration budget.  State that ALNS runs 64 completed
iterations, uses exact partial incremental marginal repair scoring, and reports
candidate/full-objective counters separately.  State that DGLS message counts
exclude unary local modifier updates.

### 8. Focused verification before image construction

Run from the pinned Python 3.12 environment with `alns==7.0.0` and NumPy pinned
by `uv.lock`:

```text
python -m pytest artifact/tests/coordination/test_established_baselines.py
python -m pytest artifact/tests/coordination/test_dgls.py
python -m pytest artifact/tests/coordination/test_vertical_slice.py
make test
git diff --check
```

Also run a deterministic performance sample containing representative `N=8`,
`N=16` and `N=32` manifests.  Record per cell:

- completed iterations;
- candidate evaluations;
- full-objective evaluations;
- wall-clock time;
- final canonical cost agreement; and
- peak memory.

The sample is readiness evidence, not an experiment result.  Do not inspect or
compare treatment outcomes to tune the implementation.

### 9. Freeze the replacement identity

Files:

- `artifact/scripts/run_extension_baselines.py`
- `docs/CONFIRMATORY_V6_ABLATION_CORE_R2_RUNBOOK.md`
- new `artifact/docker/extension-baselines-<revision>.image.json`

Actions after implementation and tests are committed:

1. Replace `FROZEN_EXTENSION_CONFIG_HASHES["alns"]` with the new computed hash.
2. Build the extension target from a clean tracked tree using the new full
   source revision and tree hash.
3. Assign a new image tag; never reuse `1ad6c899` or its tag.
4. Save to a new TAR and write a new sidecar containing source, tree, config,
   lock, package-set, image and archive identities.
5. Verify TAR checksum, load it, inspect its image ID and compare that observed
   value with the sidecar.
6. Mark the `1ad6c899` kit superseded in the runbook.  Retain its sidecar and
   archive as historical evidence.
7. Re-run preflight and the bounded 1,000-cell readiness sample from the exact
   replacement image and intended storage path.

No code path may treat an older output root as resumable under the replacement
identity.

## Acceptance gates

Implementation is complete only when all of the following are true:

- all focused tests, `make test` and `git diff --check` pass;
- production ALNS traces show exactly 64 completed iterations;
- candidate reordering for unresolved tasks cannot change marginal scores or
  repair choices;
- every accepted complete ALNS state and final incumbent uses the canonical
  objective, with zero final discrepancy within tolerance;
- traces expose distinct iteration, candidate and full-objective counters;
- confirmatory release method omissions, additions and reorderings fail closed;
- unary-only DGLS updates produce zero sync messages;
- the loaded image ID equals the sidecar ID and the trace image identity;
- the new ALNS config hash, source revision, image ID and TAR hash are recorded;
- the old kit is explicitly superseded; and
- the measured readiness report passes its runtime and disk gates.

## Schedule and 2 October gate

The deadline is feasible only if implementation and representative measurement
finish before full dispatch:

```text
28 Sep: tests first; marginal scoring; 64-iteration solver/accounting
29 Sep: method/DGLS/runbook fixes; full suite; representative timing sample
29 Sep end: scientific review and go/no-go on measured shard ETA
30 Sep: clean commit, image build, sidecar/TAR verification, 1,000-cell readiness
30 Sep–1 Oct: confirmatory extension dispatch/resume and completeness checks
2 Oct: provenance audit, aggregation and contingency
```

Do not dispatch on a projected speedup from incremental scoring alone.  The
go/no-go decision uses measured throughput from the replacement image.  If the
measured shard ETA misses the available execution window, record the extension
as blocked by runtime; do not silently reduce iterations, manifests or methods.

## Required handoff evidence

- commit and tracked-tree identities;
- complete test commands and exit codes;
- old and new ALNS config hashes;
- old and new image/TAR identities and supersession statement;
- focused marginal-order-invariance evidence;
- 64-iteration trace evidence for representative sizes;
- readiness throughput/disk report;
- exact dispatch command and ordered method tuple; and
- completeness and canonical-evaluator discrepancy reports.
