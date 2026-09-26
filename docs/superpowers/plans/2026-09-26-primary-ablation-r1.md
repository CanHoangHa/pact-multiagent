# Primary-ablation r1: implementation, validation, release, and review plan

## Objective and amendment

Runtime-r2 executed only the registered six-method primary cell family. The four
registered PACT variants were not dispatched. Add a separate confirmatory cell-plan
family, `primary_ablation`, containing deterministic PACT and the four registered
variants at `gamma=1.0`.

This amendment does not change the frozen manifests, method implementations,
parameters, protocol checksum, method-registry checksum, seed/repetition policy,
endpoint metric, estimand, or primary-r2 evidence. Primary-r2 remains the sole input
to primary analysis. The new release is the sole input to ablation analysis.

Record that some team members saw a preliminary description of partial primary
outcomes. After this amendment is signed, method behavior, metrics, contrasts, and
missing-data handling are frozen. The amendment and its review must be completed
before opening ablation outcomes.

## Isolation gate for the active primary container

The active primary container uses image
`sha256:bea6037dd50db870a2d1ea2e5b1f05093112af38d1d39ba82a1bf5af6e13ea78`, mounts
`/mnt/f/Paper/pact-multiagent/artifact/data` read-only, and writes to
`/mnt/f/pact-confirmatory/confirmatory_v6_active_v5_runtime_r2`.

Development occurs only in `/tmp/pact-primary-ablation-r1` on branch
`feat/primary-ablation-r1`. Until the primary container exits and its closure is
verified:

- do not edit the main checkout or either mounted path;
- do not stop, restart, exec into, rename, or reconfigure the active container;
- do not rebuild or retag `pact-multiagent:benchmark-highs-v2`;
- do not run Docker tests, image builds, release materialization, or other heavy I/O;
- do not prune Docker objects or delete primary outputs.

Code review and lightweight static inspection may proceed in the isolated worktree.
The full test/build/release stages are gated on primary completion.

## Frozen ablation design

The `primary_ablation` family has exactly:

```text
gamma: 1.0
methods:
  pact
  pact_no_prices
  pact_congestion_only
  pact_conflict_only
  pact_log_linear
seed_slots: 6
repetitions: 6
manifests: 972 per shard, 3,888 total
cells: 174,960 per shard, 699,840 total
```

The count is `972 * 5 * 6 * 6 = 174,960`. Unlike the primary plan, this family has
no one-per-episode ILP exception.

Do not modify `runtime_protocol_v5.yaml`: the variants are already registered and
the amendment requires the existing protocol checksum. The new family is an
execution packaging contract bound by its own release and cell-plan checksum.

## Implementation

### 1. Centralize family and method-set semantics

Add `primary_ablation` wherever cell-plan families are validated or serialized:

- `artifact/pact_artifact/coordination/provenance.py`;
- `artifact/pact_artifact/coordination/release_contract.py`;
- `artifact/pact_artifact/coordination/trace/schema.py`;
- `artifact/pact_artifact/coordination/execution_context.py` where family-specific
  parameter identities are selected;
- `artifact/scripts/check_setup.py`;
- `artifact/scripts/run_slice.py`;
- `artifact/scripts/materialize_cell_plan_lock.py`;
- analysis and CLI validators that enumerate accepted families.

Prefer one shared constant/helper for the five RQ3 methods. Preserve the registered
protocol registries: `pact` remains a primary method and the four variants remain
`ablation_methods`. Do not add `pact` to `protocol.ablation_methods`.

### 2. Materialize the new lock family

In `materialize_cell_plan_lock.py`, select:

- `primary_gamma`: six primary methods at primary gamma;
- `primary_ablation`: `pact` plus four variants at primary gamma;
- `preregistered_sensitivity`: unchanged non-primary-gamma semantics.

Treat `primary_ablation` as a scalar primary-gamma parameter family. Bind the same
protocol, parameters file/effective checksum, full method-registry checksum, dataset,
manifest index, archive, source metadata, package set, solver identity, pilot gate,
seed slots, and repetitions. Use `ablation` as the path token; do not fall through to
the current `sensitivity` token.

### 3. Generalize the confirmatory release builder

Add an explicit required scope, `--scope primary|ablation`. Preserve byte-for-byte
primary behavior for `--scope primary`. For `--scope ablation`, emit four new
release/lock pairs with:

```text
cell_plan_family: primary_ablation
cell_plan_id: confirmatory-active-v5-ablation-r1-shard-NN
run_id: confirmatory-v6-active-v5-ablation-r1-shard-NN
output: ...ablation-r1-shard-NN.csv
journal: ...ablation-r1-shard-NN.csv.journal.jsonl
```

The output root must not exist before materialization. Never overwrite or mutate the
runtime-r2 release.

### 4. Add a runner alias

Add `--methods ablation-study`, resolving in registry order to exactly the five RQ3
methods. Keep `--methods ablations` unchanged for compatibility. Active-release
execution must compare the resolved method set against the lock and fail closed on
missing or extra methods.

### 5. Make ABLATION analysis inferential

For `analysis_scope=ABLATION`, require exactly `pact` plus the four variants within
one `primary_ablation` identity. Set `pact` as the reference and calculate four paired
contrasts using the frozen repository aggregation, missing-data rule, 10,000
repository bootstrap samples, seed 2027, and 95% confidence interval.

Remove `coverage_only_no_primary_reference` for this scope. Do not borrow PACT rows
from primary-r2, and reject mixed cell-plan IDs/families/checksums. Add an explicit
cell-plan-family argument through `analyze.py`, `validate_analysis_protocol.py`, and
`reproduce_results.py`, or infer it only after validating that all rows carry one
identical family. Explicit binding is preferred for the release workflow.

## Focused verification

Add positive and fail-closed tests proving:

1. `primary_ablation` accepts only primary gamma `1.0`.
2. Its method set is exactly PACT plus the four variants.
3. One 972-manifest shard contains 174,960 cells.
4. Four shards contain 699,840 cells and exactly 3,888 disjoint manifests.
5. Missing PACT or any variant fails validation and analysis.
6. An extra method fails lock, runner, and analysis validation.
7. Invalid gamma, seed slot, or repetition fails.
8. Tampered lock/release/checksum fails.
9. `validate_analysis_protocol --analysis-scope ABLATION` passes complete input.
10. Analysis emits exactly four contrasts against PACT.
11. Existing primary-r2 fixtures and release validation remain unchanged and pass.
12. Existing sensitivity semantics remain unchanged and pass.

Run focused tests first. After the primary container has exited, run `make test` and
`git diff --check` as required by `AGENTS.md`. Run the full Docker suite with a new
image tag and isolated output root. Do not use the active image tag, compose project,
container name, or output directory.

## Review gates

Perform three reviews before release:

1. Contract review: exact family, methods, gamma, cell identities, checksums, and
   fail-closed behavior.
2. Scientific review: no changes to algorithms, inputs, metrics, estimands,
   aggregation, missing-data handling, or primary claims.
3. Operational review: unique image tag/digest, release namespace, run IDs, output
   paths, and no reference to primary raw/output directories.

Reviewers compare method implementation file hashes against the runtime-r2 execution
revision. Any method implementation change blocks release and requires a new amendment.

## Build and release after primary closure

After the active primary container exits, verify its exit code and freeze/closure
inventory before heavy work. Commit implementation and tests, build a uniquely tagged
image from that commit, record its immutable digest, and materialize releases inside
that exact image. Then generate four locks, four release descriptors, four runlists,
the release ZIP, and a SHA-256 inventory.

All four image-contained preflights must report `errors: []`. An independent reviewer
must confirm unchanged method implementations/scientific inputs, correct counts,
disjoint/exhaustive manifests, release-lock pairing, and image identity.

## Storage handling

JSONL traces are canonical raw evidence and must not be deleted merely because CSV and
journal files were copied. Primary local raw traces may be removed only after the
primary run is closed and an immutable frozen package containing raw JSONL, journals,
CSV, releases/locks, logs, and a verified SHA-256 inventory exists on independent
storage. Re-read and verify that package before any local deletion. Never delete files
while the primary container is running.

## Dispatch and closure

Each operator runs one ablation shard using the new release, `--methods
ablation-study`, a new run ID, and a new raw/output root. Use `--resume` from the first
invocation for crash recovery, but never point it at a primary-r2 run ID, journal, raw
directory, or output file.

For each shard, closure requires 174,960 CSV rows and journal records, zero malformed,
duplicate, missing, or out-of-lock cells, and valid canonical traces. Legitimate
timeout or budget outcomes remain in the denominator; `COMPLETE` is the shard closure
status and does not mean every method outcome must be successful.

After all four shards close at 699,840 cells, freeze and independently audit the new
package. Run ABLATION validation and analysis once on the four audited ablation CSVs.
Produce the ablation summary and combine conclusions with the already frozen primary
summary only at manuscript/report level. Do not mix raw rows across families or rerun
primary analysis under the new family.
