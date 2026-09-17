# Graph Release Rebinding, Artifact Labels, Closure Validation, and ILP Runtime Design

## Status

Design approved in chat on 2026-09-16. This document defines the implementation
boundary before code changes begin.

## Goal

Create an immutable manifest release bound to the official raw-DAG G release,
standardize labels for active artifacts, close the H/G/D_i/A_i and manifest
validation checks, and make the ILP/CBC runtime truthful and reproducible before
any confirmatory execution.

## Non-negotiable constraints

- Existing task pool, episodes, H, G, D_i/A_i, and `parameters.yaml` remain
  unchanged.
- Candidate-v3 may be rebound in place because it is not frozen, but the builder
  must record every old/new manifest checksum and preserve the historical validation
  report. Confirmatory-v3 manifest files, index, shards, checksums, and
  `NOT_RUN` status remain unchanged.
- The rebind keeps the existing manifest schema v2 and candidate-v3 release name;
  this is not a schema or scientific revision v4.
- No allocation method, including ILP/CBC, runs on confirmatory-v3 or on the new
  release during construction and validation.
- G remains `COCHANGE-only`; IMPORT/CALL/COVERAGE are future extensions.
- `manifest.seed` and `manifest.activation_order` are retained as construction
  provenance only. Runtime controls come from `RuntimeRunSpec`; compatibility is
  explicit and never silently falls back to manifest values.
- Agent, Coordinator, Environment, and Evaluator responsibilities remain separate.
  JSONL events are canonical raw artifacts and common evaluator rows are the only
  headline metric source.

## Release rebinding

The implementation reads the existing manifest index and each existing manifest,
keeps episode/task/topology/provenance content fixed, and re-materializes only the
embedded interaction view and its provenance from:

`artifact/interaction_graph_v3/workload_revision_v3/cochange_graph_production_v3_dag_20260916/`

The builder writes the rebound manifests, index, shard metadata, checksum audit, and
supersession report back to the existing candidate-v3 directory only after capturing
the old index/file checksums. It must refuse to target confirmatory-v3. The historical
candidate validation report is retained; the new report is a separate audit output.
The candidate release stays candidate until the full validator passes; a later
explicit freeze may produce a new confirmatory release, while the old
confirmatory-v3 remains untouched.

The release report records the old manifest checksum, new manifest checksum, old G
binding, new G release/checksums, unchanged episode/task identity, and the reason
for supersession. Canonical LF bytes are used for new checksums so the checksum
contract is deterministic across platforms.

## Artifact label contract

New and regenerated reports use these orthogonal fields:

- `artifact_role`: what the artifact is (for example `interaction_graph_release`,
  `episode_manifest_release`, `closure_audit`, or `execution_trace`);
- `evidence_class`: `candidate`, `official`, `confirmatory`, `audit_only`, or
  `builder_smoke`;
- `validation_status`: `PASS` or `FAIL`;
- `freeze_status`: `UNFROZEN`, `FROZEN`, or `NOT_APPLICABLE`;
- `execution_status`: `NOT_RUN`, `RUNNING`, `COMPLETE`, or `FAILED`;
- `supersedes`: explicit release/artifact identifier or `null`.

A shared label helper validates combinations and emits a canonical label object.
Existing historical files are not rewritten. A migration report maps their legacy
fields (`status`, `FROZEN_CANDIDATE`, and so on) to the canonical vocabulary.
`confirmatory` plus `FROZEN` plus `NOT_RUN` is valid for a frozen input release;
`confirmatory` plus `UNFROZEN` is invalid.

## Full closure validator

The validator is an orchestrator over read-only domain checks:

1. H checks node identity, edge uniqueness/symmetry, counts, task membership, and
   episode-level reconstruction.
2. G checks resource endpoint closure, canonical edge order, no self-loops,
   finite/nonnegative weights, source-shard completeness, raw-DAG ancestry policy,
   and zero future ancestry events.
3. D_i checks task-pool membership, unique task identity, demand fields, and exact
   source checksums.
4. A_i checks topology/product closure, candidate projection to D_i, candidate
   uniqueness, and routability recomputation.
5. Manifest checks validate index membership, canonical/raw checksum views,
   exhaustive/disjoint shards, parameter binding, G binding, label consistency,
   and unchanged episode/task identity against the source release.

Each domain returns structured failures with a stable check name and bounded sample
rows. The top-level report is `PASS` only when every domain passes; execution status
is reported independently and remains `NOT_RUN` for construction releases.

## ILP/CBC runtime contract

The existing seed-argument fix is retained. Remaining runtime work is test-first:

- parse solver termination and solution evidence separately;
- label a timeout with a verified incumbent `FEASIBLE_TIMEOUT`, never `OPTIMAL`;
- mark timeout without a verified incumbent non-reportable;
- populate `best_bound` and optimality gap only when the solver proves the relevant
  quantity;
- supervise the CBC process tree, handle termination exceptions, require
  `process_gone`, and record orphan checks;
- record distribution/module versions, executable path/version/SHA, internal and
  process limits, seeds, threads, relative gap, raw/canonical statuses, objective,
  bound, gap, termination source, solver time, and process time;
- make dependency identity explicit and fail preflight on an unapproved ambiguous
  PuLP/CBC identity rather than silently accepting it.

Tests and the small integration probe use only synthetic or candidate/sensitivity
N=4 manifests. No performance result is used to tune the protocol.

## Runtime and analysis protocol freeze

The checked-in `artifact/configs/runtime_protocol.yaml` is the single source of
runtime and analysis controls. Its protocol version is `runtime-confirmatory-v1`
and its effective checksum, together with the parameters file/effective checksum
and method-registry checksum, is recorded in
`artifact/interaction_graph_v3/workload_revision_v3/runtime_protocol_freeze_audit_20260917.json`.
The audit is read-only and is not a benchmark result.

The frozen execution grid has seed slots `0..5`, six repetitions per
`(episode, method, gamma, seed_slot)`, `hash_shuffle_v1` activation order,
`task_local_sha256_v1` tie-breaking, primary gamma `1.0`, and the registered gamma
sweep `[0.25, 1.0, 4.0]`. The six primary methods and four ablations are exactly
the registries in the protocol artifact; registry order is hashed.

CBC is fixed to backend `cbc`, a 1.0-second internal limit, a 2.0-second process
limit, one thread, zero relative gap, and the
`sha256_episode_slot_v1` logical-seed policy. Solver identity is fail-closed:
the approved PuLP distribution/module and CBC binary identity must match before a
shard may run. Exact-reference analysis requires an optimal, verified, reportable
solver result with a gone CBC process; a timeout incumbent is never an exact
reference. Bootstrap analysis is fixed at 10,000 samples, seed 2027, 95% confidence,
repository-level clustering, and `independent_choice` as the primary reference.

The audit may inspect candidate or synthetic manifests only. It references the
frozen confirmatory-v3 release through its existing freeze/status report to assert
`FROZEN`, `PASS`, and `NOT_RUN`; it does not read or modify confirmatory manifest
bytes and never invokes an allocation runner. `manifest.seed` and
`manifest.activation_order` remain construction provenance only, and legacy
`main.yaml` values are not an operational fallback.

## Execution runlists

The eight current confirmatory physical JSONL shards may be assigned two per person,
provided the runlists contain individual manifest paths and are frozen with the
release metadata. The balanced mapping is:

- person 1: `shard-00` + `shard-04` = 258 manifests;
- person 2: `shard-01` + `shard-05` = 257 manifests;
- person 3: `shard-02` + `shard-06` = 257 manifests;
- person 4: `shard-03` + `shard-07` = 257 manifests.

The four UTF-8 runlists must be exhaustive and disjoint by manifest ID and checksum.
Every person runs all six primary methods and four ablations on the same assigned
manifests. No execution starts until the new release and runlists pass the setup,
checksum, and closure gates.

## Acceptance criteria

- Candidate-v3 is rebound to the official raw-DAG G with an old/new checksum audit;
  confirmatory-v3 bytes and checksums are unchanged.
- The new release binds the official raw-DAG G report, edge/resource/support
  checksums, and parameters checksum explicitly.
- The canonical label audit has no ambiguous active artifact labels.
- The top-level validator reports `PASS` with domain-level closure results.
- ILP/CBC focused tests cover status truthfulness, reportability, supervision, and
  identity/trace fields.
- Four runlists are disjoint/exhaustive and implement the 2-physical-shard/person
  mapping.
- `python -m pytest` equivalent to the repository's `make test` target and
  `git diff --check` are run before any commit; no confirmatory allocation is run.
