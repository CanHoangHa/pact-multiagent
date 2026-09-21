# Candidate-G40 pre-pilot implementation plan

Status: `TEAM_POLICY_ACCEPTED_IMPLEMENTATION_ACTIVE`

This document is an implementation handoff. It does not authorize a pilot run and
does not itself freeze the scientific policy. Implementation may start only after
the team explicitly accepts Phase 0 and the accepted contract is recorded in
`docs/protocol/static_allocation_v1/decision_record.json`.

## 1. Objective

Close the scientific-integrity gap in the current confirmatory-data flow:

1. Preserve all 64 Frozen64 repositories in provenance.
2. Freeze eligibility as exactly 60 eligible plus 4 ineligible repositories.
3. Precompute the exact maximum confirmatory cohort of 40 repositories before the
   pilot is dispatched.
4. Build primary and sensitivity production interaction graphs for the same 40
   repositories before pilot outcomes are available.
5. Make the post-pilot gate a pure, deterministic 20-or-40 slice of that package.
6. Publish one non-self-referential provenance root and a small tracked release
   descriptor.
7. Rebuild and qualify the pilot runtime release from the final tracked revision.

The existing `c056f458` source/release remains audit evidence only. It is not
authorized for pilot dispatch, Candidate-G40 production, confirmatory freeze, or
confirmatory execution.

## 2. Scope boundary

### In scope

- Frozen64 eligibility and partition provenance.
- Correct raw Git ancestry traversal.
- Exact ordered Candidate-G40 membership.
- Primary G and two sensitivity G variants.
- Candidate package integrity, semantic verification, and deterministic slicing.
- Focused tests, one tiny golden end-to-end path, Docker verification, release
  materialization, preflight, and resource qualification.

### Out of scope

- Changing PACT or baseline algorithms.
- Adding methods, metrics, or repositories after viewing pilot outcomes.
- Supporting historical candidate formats that are not needed by the active path.
- Rebuilding G for all 60 eligible repositories.
- Replacing a missing or invalid selected repository without a new preregistered
  policy version.
- Editing `docs/HANDOFF.md`.
- Treating README cleanup, legacy aliases, or optional compatibility as blockers.

Only findings that can change the experiment, mix data, break reproducibility, or
make identical inputs acquire different semantics may block this work.

## 3. Known inputs and fixed facts

The production build machine is the Windows machine containing:

```text
A:\workspace\pact-multiagent\artifact\data\repo_cache
```

The cache contains 64 full bare repositories. The build must resolve repositories
portably as:

```text
repository_id owner/repo
-> artifact/data/repo_cache/repos/owner__repo.git
```

Do not trust old absolute `F:/...` repository paths embedded in Parquet or JSON.

Required source tables:

```text
artifact/data/curated/swe_smith_python_tasks_strict.parquet
artifact/interaction_graph_v1/benchmark_sampling/task_overlap_nodes.parquet
artifact/interaction_graph_v1/benchmark_sampling/task_overlap_edges.parquet
artifact/interaction_graph_v1/benchmark_sampling/selected_repositories.parquet
```

Frozen64 contains exactly 64 rows. Applying the already-declared common-support
rule `eligible_h_tasks >= max(primary_n) = 32` gives:

| repository_id | eligible_h_tasks | frozen status |
|---|---:|---|
| `datamade/usaddress` | 8 | ineligible |
| `mewwts/addict` | 29 | ineligible |
| `pwaller/pyfiglet` | 11 | ineligible |
| `termcolor/termcolor` | 17 | ineligible |

The other 60 repositories are eligible. No eligibility re-evaluation is permitted
after pilot dispatch.

## 4. Phase 0: team policy sign-off

Do not change policy status to `FROZEN` without explicit team confirmation of all
items below.

### 4.1 Required scientific-policy fields

Record these semantics in the existing
`docs/protocol/static_allocation_v1/decision_record.json`; do not create a second
scientific decision source.

```json
{
  "candidate_graph_timing": "PRE_PILOT_EXACT_MAXIMUM_COHORT",
  "post_gate_graph_operation": "SLICE_ONLY_NO_EXTRACTION",
  "git_history_view": "RAW_ANCESTRY",
  "git_replace_policy": "IGNORE_REPLACE_REFS",
  "git_invocation_requirement": "NO_REPLACE_OBJECTS_FOR_ALL_SCIENTIFIC_READS",
  "history_window_policy": "CLAMP_TO_OBSERVABLE_RAW_ANCESTRY",
  "candidate_g40_order": {
    "initial": "repository_id_lexicographic_ascending",
    "expansion": "reserve_rank_ascending",
    "composition": "initial_then_expansion"
  }
}
```

Also bind these population facts:

```text
Frozen64 total          = 64
eligible                = 60
pilot                   = 5
confirmatory_initial    = 20
confirmatory_expansion  = 20
unused_reserve          = 15
ineligible              = 4
```

The four ineligible repository IDs, their task counts, the common-support rule,
and their exclusion reasons are scientific semantics and must participate in the
decision semantic checksum.

### 4.2 Status model

Use separate statuses:

```text
decision policy       = FROZEN
Candidate-G40 package = CANDIDATE_NOT_FROZEN
selected 20/40 view   = SELECTED_NOT_FROZEN
reviewed selected G   = FROZEN
```

Governance status fields may be excluded from the semantic checksum. Scientific
fields may not. Remove `history_window_status` if it is redundant, or constrain it
to governance meaning only.

### 4.3 Supersession

Add `c056f4589e9f826b77ad72e451d026f866fdb4cb` to the existing supersession ledger
with status:

```text
SUPERSEDED_NOT_AUTHORIZED
```

Do not create a new ledger.

### Phase 0 acceptance

- The team has approved the exact contract in writing.
- The decision record contains the approved semantics.
- `decision_semantic_sha256` changes if any scientific field above changes.
- No Candidate artifact has been built yet from uncommitted implementation code.

## 5. Raw ancestry correctness contract

### 5.1 Set definition

Do not use `base_commit^`. For a merge base it means first parent only.

Define:

```text
raw_ancestry_commit_set =
    every commit reachable from base_commit
    minus the exact base_commit SHA
    with Git replacement refs ignored
```

This set traverses every parent lineage. It includes merge commits. The graph
policy `ordinary_commits_only` is applied later when generating co-change edge
evidence, not while determining ancestry or observable history.

All scientific Git commands must run with replacement objects disabled, for
example through `GIT_NO_REPLACE_OBJECTS=1`. The implementation must centralize
this behavior rather than relying on each call site to remember it.

### 5.2 Canonical ancestry digest

For each repository:

```text
raw_ancestry_commit_set_sha256 =
    SHA256(UTF8("\n".join(sorted(commit_ids)) + "\n"))
```

Bind the following alongside the digest:

```text
algorithm_version   = raw-ancestry-set/v1
base_commit_included = false
ordering            = commit_id_lexicographic_ascending
encoding            = UTF-8
line_ending         = LF
trailing_newline    = true
object_format       = sha1
```

The verifier must run `git rev-parse --show-object-format` on each repository and
require `sha1`; it must not merely trust the report field.

### 5.3 History-window calculation

Compute `observable_history_start` from the entire raw ancestry set, including
merge commits.

```text
nominal_start = base_commit_committer_time - lookback_days
observable_history_start = minimum committer time in raw_ancestry_commit_set
effective_start = max(nominal_start, observable_history_start)
history_left_truncated = observable_history_start > nominal_start
window = [effective_start, base_commit_committer_time)
```

Root-base edge case:

```text
raw_ancestry_commit_set = empty
observable_history_start = base_commit_committer_time
effective_start = base_commit_committer_time
history_left_truncated = true
```

Keep young repositories such as `stanfordnlp/string2string`; report truncation
instead of replacing them.

### 5.4 Evidence extraction

Preserve the frozen graph semantics:

- base commit is excluded from edge evidence;
- all parent lineages are reachable;
- primary evidence uses ordinary commits only;
- primary excludes commits changing more than 100 files;
- rename similarity is 50 percent;
- only frozen workload target resources are projected;
- same-file collision weight remains separate from independent G evidence.

If the base commit itself renames a frozen resource, the implementation may use
that diff only to establish the backward alias mapping. It must not count the base
commit as co-change evidence. If multi-parent rename ancestry is ambiguous, fail
closed and report the repository; do not invent a heuristic during the build.

## 6. Frozen64 split and Candidate-G40 ordering

Update preparation so the new `repository_split.parquet` contains exactly 64
rows, including ineligible rows.

Required columns or equivalent schema fields:

```text
repository_id
base_commit_full
repository_size_stratum
eligible_h_tasks
h_edges
eligibility_status
exclusion_reason
partition
candidate_rank
reserve_rank
split_seed
split_namespace
status
```

Constraints:

- Four ineligible rows have `partition=ineligible`, `candidate_rank=null`, and
  `reserve_rank=null`.
- Eligible rows total 60.
- Pilot rows total 5.
- Initial rows total 20.
- Expansion rows total 20.
- Unused reserve rows total 15.
- No repository ID or base commit is silently replaced.
- The split is immutable after pilot dispatch.

Create `confirmatory_40_manifest.json` with exact `candidate_rank=1..40`:

- ranks 1..20: initial repositories sorted by `repository_id` ascending;
- ranks 21..40: expansion repositories sorted by `reserve_rank` ascending;
- base commit, source partition, ranks, and repository IDs must match the split;
- pilot, unused reserve, and ineligible repositories are forbidden.

The 20-repository view is exactly ranks 1..20. The 40-repository view is exactly
ranks 1..40.

## 7. Code architecture

Keep one active path. Reuse existing modules where doing so does not preserve the
old post-gate-build behavior.

### 7.1 Decision identity

Update:

```text
artifact/pact_artifact/data/confirmatory/decision_identity.py
```

Only governance statuses may be excluded. All Phase 0 semantics and exact
eligibility facts must affect `decision_semantic_sha256`.

### 7.2 Preparation

Update:

```text
artifact/pact_artifact/data/confirmatory/preparation.py
```

It must produce the full 64-row split and immutable exact 40 ordering without a
pilot gate. Building the pre-pilot Candidate package must not accept or read a
pilot-gate artifact.

### 7.3 Cache audit

Add one focused module and thin CLI, for example:

```text
artifact/pact_artifact/data/confirmatory/cache_audit.py
artifact/scripts/audit_candidate_g40_cache.py
```

Audit the exact 40 repositories and record:

- portable resolved cache path;
- bare-repository validity;
- expected base commit exists and is a commit;
- non-shallow and non-partial status;
- Git connectivity check;
- Git version and actual object format;
- raw ancestry count and canonical digest;
- primary and sensitivity window truncation metadata;
- detected local replacement refs as execution diagnostics only.

Write preflight evidence to:

```text
artifact/results/preflight/cache_audit_40.json
```

Do not include replacement-ref diagnostics in the scientific Candidate payload
root. The payload binds the policy `IGNORE_REPLACE_REFS` and raw ancestry digest.

### 7.4 Git-history extraction

Update:

```text
artifact/pact_artifact/interaction_graph/git_history/projected.py
```

Centralize Git invocation, disable replacement refs for every scientific read,
enumerate all raw ancestry, exclude only the exact base SHA, calculate observable
history over the full set, and apply ordinary-commit filtering only during edge
evidence construction.

### 7.5 Candidate-G40 builder

Create one builder entry point that is the only production module permitted to
import Git extraction, for example:

```text
artifact/scripts/build_candidate_g40.py
```

It must:

1. Require a clean tracked tree at the committed builder revision.
2. Require a frozen decision policy.
3. Require exact 64/60/4 and 5/20/20/15 counts.
4. Require cache audit PASS for the exact ordered 40.
5. Materialize preparation inputs for the exact 40 without a gate.
6. Build three usable graph artifacts for the same repositories/resources:

```text
interaction_weights_primary.json
interaction_weights_sensitivity_730d.json
interaction_weights_sensitivity_include_large.json
```

7. Also retain the corresponding edge/coverage tables needed for audit.
8. Write into staging directories on the same volume.
9. Verify staging completely.
10. Atomically rename into final paths.
11. Refuse to overwrite an existing destination.

Suggested final roots:

```text
artifact/data/confirmatory_inputs_v6_candidate/
artifact/data/confirmatory_g40_v6_candidate/
```

Two directory renames are not globally atomic. Publication of the external
release descriptor is the package commit point. Before that descriptor exists,
the directories are not an authorized release.

### 7.6 Provenance root and descriptor

Implement one canonical inventory/checksum owner. Builder, validator, preflight,
and selector must call it; scripts must not implement their own canonical JSON,
path normalization, or SHA rules.

Define:

```text
candidate_payload_root = hash(canonical inventory of payload files)
```

The payload inventory excludes:

- its provenance manifest;
- the external tracked descriptor;
- local replacement-ref diagnostics.

The provenance manifest contains the sorted inventory, file sizes, individual
hashes, and `candidate_payload_root`.

The externally distributed bundle contains payload plus provenance manifest.
`bundle_sha256` hashes the completed bundle.

Track one small descriptor:

```text
CANDIDATE_40_RELEASE.json
```

It binds at minimum:

- candidate payload root;
- external bundle SHA-256;
- exact ordered-40 membership/base-commit digest;
- decision semantic SHA-256;
- source input checksums;
- builder revision;
- builder tracked-tree SHA-256;
- `dirty_tree=false`;
- Git version;
- replace policy;
- schema and algorithm versions.

Do not put `CANDIDATE_40_RELEASE.json` inside the bundle it describes.

### 7.7 Slice-only selector

Create or reduce the selector to a small module/CLI, for example:

```text
artifact/scripts/select_confirmatory_view.py
```

It may read only:

- the verified parent Candidate-G40 package;
- the method-blinded gate decision;
- the frozen decision record.

It must not import preparation, Git-history extraction, Candidate building, or a
subprocess helper. It selects only ranks 1..20 or 1..40 and emits
`SELECTED_NOT_FROZEN`.

Both views must bind the same parent `candidate_payload_root`.

### 7.8 Verifier

The verifier must check hashes and scientific semantics. It must reject:

- wrong Frozen64 counts;
- changed eligibility or exclusion reason;
- duplicate/missing/reranked repositories;
- changed base commits or partitions;
- pilot/reserve/ineligible leakage into Candidate-G40;
- graph endpoints outside the selected resource universe;
- mismatched graph variants or parent root;
- object format other than repository-verified SHA-1;
- coordinated payload and internal-report changes that no longer match the
  externally tracked descriptor.

## 8. Tests required before the real build

Do not materialize the real Candidate package until these tests pass.

### 8.1 Decision and split tests

- Every new scientific field changes the semantic checksum.
- Governance-only status changes do not change it.
- Frozen64 output is exactly 64 rows and 60/4 eligibility.
- The four exact ineligible IDs/counts/reasons are preserved with null ranks.
- Exact partition counts are 5/20/20/15/4.
- Candidate ranks are canonical and contiguous 1..40.

### 8.2 Git-history correctness tests

- Ordinary non-merge base exclusion.
- Merge base with commits unique to both parent lineages; both lineages must
  contribute to raw ancestry.
- Root-base empty ancestry behavior.
- Observable start includes merge commits.
- Edge evidence excludes merge commits.
- Repository object format is measured and verified.
- A synthetic `refs/replace` changes neither semantic graph output nor Candidate
  payload root when replacement refs are ignored.
- Replacement diagnostics may change only in cache-audit execution evidence.

Do not require whole report files to be byte-identical when they intentionally
contain environment diagnostics; compare the scientific graph/root semantics.

### 8.3 Provenance mutation tests

Use three focused groups rather than one test per field:

1. Parameterized file mutation: changing one byte in any root-bound file fails.
2. Semantic mutation: membership/order/base commit/partition/G endpoint changes
   fail even if the internal report checksum is updated too.
3. Slice isolation: monkeypatch Git, preparation, graph extraction, and subprocess
   to throw; 20/40 selection must still pass.

### 8.4 Golden end-to-end test

Create a tiny committed fixture with one repository and one or two episodes:

```text
builder -> validator -> package root -> selector -> selected view
```

Commit expected identities/checksums. A semantic change must require an explicit
fixture update.

### Suggested focused test locations

Extend the existing files where appropriate:

```text
artifact/tests/confirmatory/test_preparation.py
artifact/tests/confirmatory/test_selection.py
artifact/tests/confirmatory/test_projected_g.py
artifact/tests/confirmatory/test_projected_g_freeze.py
artifact/tests/test_interaction_graph_git_history.py
```

Add narrowly named files only for genuinely new package/cache boundaries.

## 9. Verification and commit order

Use small commits matching the repository's existing commit-message format.

### Commit A: policy

- Frozen decision record after team sign-off.
- Existing supersession ledger update.
- No generated large artifact.

Suggested subject:

```text
docs(data): freeze pre-pilot candidate G40 policy
```

### Commit B: ancestry correctness

- Centralized no-replace Git invocation.
- All-parent raw ancestry.
- Canonical ancestry digest/history truncation.
- Merge/root/replace tests.

Suggested subject:

```text
fix(data): traverse complete raw ancestry for production G
```

### Commit C: exact Frozen64 and Candidate-G40 construction

- 64-row split.
- Exact 40 ordering.
- Cache audit, builder, three graph variants.
- Focused tests.

Suggested subject:

```text
feat(data): materialize pre-pilot candidate G40
```

### Commit D: provenance and slice-only selection

- Canonical root owner.
- Verifier.
- Slice-only selector.
- Mutation/isolation/golden tests.

Suggested subject:

```text
feat(data): lock candidate G40 provenance and selection
```

Before declaring the final code commit as `builder_revision`, run:

```text
python -m pytest -q artifact/tests/confirmatory artifact/tests/test_interaction_graph_git_history.py
python -m pytest -q --basetemp=.pytest_tmp_candidate_g40
git diff --check
git status --short
```

The tracked tree must be clean. Commit D, or a small follow-up that changes no
scientific semantics, becomes `builder_revision`.

### Real artifact build

From the clean `builder_revision` on the machine with the 64-repository cache:

1. Run cache audit.
2. Materialize v6 preparation and all three Candidate-G40 graphs into staging.
3. Run the package verifier.
4. Create the external bundle and calculate its SHA-256.
5. Generate the small `CANDIDATE_40_RELEASE.json` descriptor.

Heavy build commands should be handed to the user to run rather than repeatedly
executed during implementation. The CLI must support `--check-only` where useful
and print machine-readable PASS/BLOCKED summaries.

### Commit E: release descriptor

Commit only the small tracked descriptor and any required small audit summary.
Do not commit Git caches, large Parquet payloads, graph bundles, raw outcomes, or
Docker TAR files.

Suggested subject:

```text
chore(data): bind candidate G40 release descriptor
```

This commit is the runtime release revision. If builder code or scientific policy
changes after the real build, invalidate the package, increment the version, and
rebuild; never patch the descriptor to bless changed artifacts.

## 10. Pilot release after Candidate-G40 publication

Candidate-G40 is confirmatory pre-outcome input. The pilot itself continues to use
the already-defined five-repository Pilot G semantics; it must not use production
G40.

Rebuild the pilot release because `c056f458` lost authority and the source/runtime
identity changed, not because pilot graph semantics changed.

Required final sequence:

1. Build the pinned Docker image from the runtime release revision.
2. Run the full test suite inside that exact image.
3. Materialize four new active-v5 pilot releases.
4. Verify 1,080 manifests and four disjoint shards.
5. Run preflight for all four shards.
6. Run resource qualification in the exact image.
7. Package the release ZIP and Docker TAR; record hashes and image ID.
8. Mark the release `PILOT_READY` only when every check passes.

Do not resume or mix outputs from v4, c056, or any earlier release.

## 11. Stop conditions

Implementation stops and asks for a team decision if:

- Phase 0 has not been explicitly approved;
- exact membership/base commit differs from the frozen split;
- a selected repository cache is missing, shallow, partial, corrupt, or lacks the
  expected base commit;
- object format is not SHA-1;
- multi-parent rename history is ambiguous under the frozen rule;
- a destination package already exists;
- the tracked tree is dirty at artifact build time;
- any semantic verifier or focused test fails.

Do not silently substitute repositories, regenerate eligibility, change ordering,
or inspect method-labelled pilot outcomes to resolve a blocker.

## 12. Definition of done

This implementation is complete only when all of the following are true:

- Team-approved policy is frozen in the single decision record.
- Frozen64 provenance contains exactly 64 rows with the exact 60/4 eligibility.
- Candidate-G40 contains exactly the registered ordered 40 and no forbidden repo.
- Raw ancestry covers every parent lineage and ignores replacement refs.
- Primary and both sensitivity graph JSON artifacts are usable and verified.
- A non-self-referential Candidate payload root and external tracked descriptor
  bind the complete package.
- Post-gate selection is demonstrably slice-only and independent of Git/extraction.
- Focused, mutation, isolation, golden, and full tests pass.
- Builder revision and runtime release revision are recorded separately.
- New Docker image, pilot releases, release ZIP, four preflights, and resource
  qualification pass.
- No pilot shard has been dispatched before all preceding requirements are met.
