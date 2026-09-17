# Final Data Flow v2 — Confirmatory Benchmark Decision Protocol

**Status:** proposed freeze candidate, not yet confirmatory evidence  
**Applies to:** the post-pilot confirmatory release  
**Predecessor:** `docs/DATA_FLOW_FINAL.md` at SHA-256
`eefd8085e389b9a01594f0af00b53340c465f52cdb86548e679ae09318b4eeda`

The predecessor is an immutable input of pilot-v7 and must not be edited. This
document records the decisions needed to turn the existing Frozen64/candidate-v3
population into a confirmatory benchmark without invalidating that pilot lock. It
does not itself open the confirmatory execution gate.

## 1. Decision authority

Not every value may be chosen manually. The project uses three decision classes:

1. **Pre-outcome protocol decisions** may be frozen now because no pilot method
   outcome has been inspected. They must be committed, checksum-bound and reviewed
   before pilot execution.
2. **Adaptive decisions** are not human choices. They are outputs of the registered
   method-blinded pilot gate and may be applied exactly once.
3. **Governance decisions** require an explicit team/GVHD decision record because
   they determine claim scope, custodian responsibility or compute commitment.

No value may be changed because PACT or a baseline looks better or worse.

## 2. Decisions frozen before pilot outcomes

### 2.1 Population and repository split

- Frozen64 remains the primary sampling frame and population129 remains a structural
  representativeness sensitivity only.
- The primary grid uses the 60 Frozen64 repositories with common support for
  `N={4,8,16,32}`.
- Repository-level partitions remain disjoint: 5 pilot repositories, 20 initial
  confirmatory repositories and 35 ordered reserve repositories.
- The existing deterministic split seed and repository-size strata are retained.
  Repositories are never replaced after method outcomes are available.
- If the pilot gate expands the cohort to 40, the first 20 repositories in the
  frozen reserve order are added. The remaining 15 stay unused unless a new protocol
  version is preregistered for a separate study.
- `N=64` is not part of the primary confirmatory grid. It is a deferred scaling
  extension with a separate resource and power protocol.

### 2.2 Episode construction and Graph H

- For every `(repository,N)`, retain at most three workloads with distinct achieved
  `delta` values, targeting the 20%, 50% and 80% positions of that repository/N's
  observed feasible `delta` range.
- Collapsed targets produce one workload, not duplicate pseudo-replicates.
- Episode search uses the preregistered hard cap of 4096 candidate draws. Residual
  instability at that cap is reported as a limitation rather than triggering
  outcome-informed extra search.
- Graph H is the within-episode direct-overlap graph derived from immutable task
  demands. `delta=M/N` is the primary overlap-coverage quantity.
- `rho=2|E|/(N(N-1))` remains a structural diagnostic. It is never an implicit
  tie-breaker, stratum or replacement for `delta` unless a later study preregisters
  joint `(delta,rho)` sampling before observing outcomes.
- Workload tie-breaking uses the canonical ordered task-ID tuple and is independent
  of `rho` and method performance.

### 2.3 Graph G

- Primary G is historical `COCHANGE` Jaccard projected only onto resources present in
  the frozen episodes. H is not added back into primary G.
- The primary lookback is 365 days ending strictly before the pinned base commit.
- Merge commits and commits changing more than 100 files are excluded. Renames are
  followed backward with the frozen 50% similarity rule.
- Two preregistered sensitivities remain: 730-day lookback with the primary
  large-commit policy, and 365-day lookback retaining large commits.
- An episode with no independent G edge but with direct shared-resource collision is
  labelled `collision_only_no_independent_g_evidence`. Only an all-component compiler
  check may assign `zero_interaction_control`.

### 2.4 Methods and estimands

The six primary methods are frozen as:

1. `independent_choice`;
2. `fixed_order_greedy`;
3. `conflict_aware_greedy`;
4. `central_greedy`;
5. `ilp`;
6. `pact`.

The four secondary ablations are `pact_no_prices`, `pact_congestion_only`,
`pact_conflict_only` and `pact_log_linear`.

- The primary comparison is PACT versus `independent_choice` at `gamma=1.0`.
- The registered smallest effect of interest is a 10% relative improvement.
- Repository is the independent analysis cluster. Workloads, N levels, capacities,
  seed slots and repetitions are repeated observations within repository.
- Bootstrap inference uses 10,000 repository-level resamples, seed 2027 and a 95%
  interval. Episode rows are never treated as independent samples.
- The study is described as oracle-footprint, trace-driven static allocation. Claims
  do not extend to online coding-agent learning, evolving task arrivals or unknown
  future footprints.

### 2.5 Runtime and ILP policy

- Runtime protocol v2 uses PuLP 3.2.1 and highspy/HiGHS 1.15.1, one solver thread,
  relative gap 0 and the registered logical solver-seed policy.
- The reproducibility contract binds package and library versions. Native binary
  path and SHA-256 are recorded per run as provenance but are not required to be
  identical across supported Python/platform builds.
- Solver time limit remains 1 second and supervised process limit remains 2 seconds
  for the registered scalability experiment. This is a compute-budget decision, not
  a claim that HiGHS proves optimality for every N.
- `OPTIMAL` contributes to exact-reference analysis only when proof verification
  succeeds. `FEASIBLE_TIMEOUT` is retained as an honest budgeted-ILP outcome but is
  excluded from exact-optimality claims. `TIMEOUT_NO_SOLUTION`, process failure and
  invalid proof remain explicit failure states and are never converted to a cost.
- The N=32 resource smoke is process-safety evidence only. It cannot be cited as a
  method outcome or as proof that the exact baseline is available at N=32.

## 3. Decisions made only by the method-blinded pilot gate

Pilot-v7 uses the frozen five-repository, 1,080-manifest design and the same six
primary methods. It estimates design variance, power and stochastic Monte Carlo
error; it does not choose a winner or tune a method.

The gate applies these rules exactly once:

- Start with 20 confirmatory repositories. Expand to 40 only when conservative power
  for the registered 10% effect is below 0.80.
- Start with 6 seed slots. Expand to 12 only when stochastic Monte Carlo variance is
  greater than 20% of between-repository variance.
- Repetitions remain 6. The gate does not alter N, delta targets, G policy, methods,
  solver budget or the analysis estimand.

The power and Monte Carlo values must be produced by the registered blinded-summary
implementation and checksum-bound in a sealed gate-input artifact. They may not be
typed as unsupported operator estimates. A gate report is created with exclusive
file creation and cannot be overwritten or rerun with different inputs.

## 4. Blinding and custody

- Raw pilot traces and CSVs contain method identities and are sealed from every person
  authorized to choose expansion or alter the protocol.
- A designated results custodian creates the summary. The summary contains no method
  name, winner, ranking, observed treatment effect or publicly reversible method
  label.
- If opaque labels are needed operationally, a cryptographically random mapping is
  generated before pilot execution. The mapping stays outside Git with the custodian;
  only its commitment digest is frozen before outcomes.
- Unblinding requires a pilot-gate PASS, a secret matching the commitment and checksum
  equality between the raw inputs, blinded summary, gate-input record and gate report.
- The gate report and unblinding record are append-only artifacts. Existing output
  paths cause failure rather than overwrite.

## 5. Governance decisions requiring team/GVHD sign-off

The protocol values above are the final technical recommendation. Before the
confirmatory compiler runs, the team/GVHD must sign or record:

1. acceptance of the oracle-footprint/static-allocation claim boundary;
2. acceptance that the one-second ILP arm is a budgeted baseline and exact-reference
   claims use verified `OPTIMAL` rows only;
3. the identity and access boundary of the results custodian;
4. the compute allocation and shard ownership for the gate-selected 20/40 repository
   and 6/12-seed design;
5. confirmation that no pilot method outcome was inspected before this decision
   protocol and the blinding commitment were frozen.

Sign-off cannot replace a failed technical gate, and technical code cannot impersonate
governance approval.

## 6. Confirmatory compiler contract

The 9,261 candidate manifests are a source population, not a confirmatory runlist.
After pilot-gate PASS and governance sign-off, the compiler selects only the frozen
repository cohort and creates a new, content-addressed confirmatory release containing:

- exact selected repository membership and ordered reserve provenance;
- confirmatory episode manifests with `evidence_class=confirmatory`;
- `confirmatory_manifest_index` with canonical manifest checksums;
- protocol, parameters, H, G, method-registry and code-revision checksums;
- pilot summary, sealed gate-input and pilot-gate report checksums;
- `freeze_lock.json`;
- four deterministic, disjoint shard lists and a union/completeness report;
- package manifest, package checksums and Data Availability metadata.

The compiler fails if any source is missing, uncommitted, ambiguous, outside the
repository root, inconsistent with the gate decision or labelled candidate/audit.
It never promotes the existing 9,261 candidate manifests in place.

## 7. Execution gates

### Gate A — Permit pilot execution

- integrated runtime code and secure blinding are committed before outcomes;
- pilot-v7 bundle verifies 1,080/1,080, lock mismatches are zero and shards are
  `[269,269,271,271]`;
- portable solver preflight and N=4/N=32 resource smoke pass on every runner class;
- operators use `--pilot-blinded --resume` and cannot access raw outcomes.

### Gate B — Permit confirmatory compilation

- all four pilot shards are sealed and complete;
- the registered blinded summary exists;
- pilot gate has run exactly once and returned PASS;
- governance sign-off is recorded;
- exact cohort size, seed count and custodian commitment are checksum-bound.

### Gate C — Permit confirmatory execution

- compiler and clean-checkout replay pass;
- `freeze_lock.json` and all four disjoint shards verify;
- canonical package checksum verification is 100%;
- each runner passes solver/container preflight;
- output namespaces are new and separate from pilot, smoke and candidate audit runs.

Failure at any gate creates a new protocol/version after diagnosis. It never permits
renaming candidate, pilot or audit output as confirmatory evidence.

## 8. Immediate implementation order

1. Merge `origin/feature/fetch-data` into `feat/pilot-data-manifests` with both
   histories preserved.
2. Repair portable HiGHS identity, canonical package checksums and canonical tests.
3. Replace publicly reversible blinding and make the pilot gate immutable and
   checksum-bound.
4. Preserve pilot-v7 lock/index/shards while keeping payloads and ZIP outside Git.
5. Run unit/integration tests, package verification, bundle verification, real-machine
   preflight and the 72-cell resource smoke.
6. Run the four pilot shards; seal raw outputs and create the blinded summary.
7. Apply the pilot gate once, record governance sign-off and compile the new
   confirmatory release.
8. Dispatch only the new confirmatory shards. The full 9,261 candidate runlists remain
   audit-only unless a separate preregistered study explicitly authorizes them.

## 9. Final recommendation

The fixed technical choices above may be adopted now because pilot method outcomes have
not been inspected. Cohort size and seed count must be selected only by the registered
pilot gate. Claim scope, custodian assignment and compute commitment require explicit
team/GVHD sign-off. Under these constraints, the existing data are sufficient to
construct a confirmatory benchmark after pilot completion; no new source dataset is
required and the entire 9,261-manifest candidate population need not be executed.
