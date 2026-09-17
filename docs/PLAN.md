# PACT FSE 2027 Submission Plan

**Status:** canonical execution plan  
**Last updated:** 2026-09-13  
**Target:** FSE 2027 Research Track  
**Submission deadline:** 2026-10-02  
**Primary constraint:** no projected value may appear as an experimental result.

This file replaces the earlier proposal plan for the submission sprint. The original
plan is retained at `docs/archive/PLAN-legacy-20260824.md`; it is historical context,
not the active protocol.

**Revision e (2026-09-13)** closes the implementation-preflight review: it makes
`artifact/pact_artifact/coordination/` the sole confirmatory owner, freezes the placement topology
and concrete graph lift, specifies comparator tie-breaking and CentralGreedy, replaces
vague bounded-gap hypotheses with a primary paired estimand, and reconciles the
implementation blueprint with the static-allocation path.

**Revision d (2026-09-13)** answers a scientific-executability review. It replaces the
asserted "task-equivalent bundles" with the candidate construction contract of §3.1.1
(immutable demand `D_i`, replica-indexed resources, the invariant `pi_i(a) = D_i`, routable
conflict share, and five D1 closure conditions); removes scheduling and serialization
semantics from a static allocation model by renaming the comparators and outcomes (§6.2,
§6.4); freezes the `2 gamma` pair convention against the implementation (§3.2) and
strengthens the theory oracle to cover the conflict term (§3.3); operationalizes capacity
as replica count and adds a resource ontology rule (§6.3); bounds the design in advance
with a SESOI, power, minimum repositories and a blinded variance rule (§6.5); corrects
the template to ACM single-column `acmsmall` and the budget to 17.1 pages (§4.2); adds a
theorem-to-implementation mapping audit (M5); and removes the claim that F1 costs only
external validity (§10).

**Revision c (2026-09-13)** records Decision D1 as closed in favour of the bundle model.

**Revision b (2026-09-13)** adds Decision D1 (§3.1), the parameter freeze (§3.4), three
theory gates (§3.3), the workload/interaction-graph separation rule (§6.1), the concrete
statistical protocol (§6.5), milestones M9-M11, the frozen-scope table (§8), a two-lane
sprint with fallback F1 (§10) and four risk rows (§11). Everything it adds was previously
absent, not merely under-specified.

## 1. Submission thesis

PACT is a decentralized allocation mechanism for concurrent software-engineering tasks
contending for shared repository and validation resources. Each task places one immutable
functional demand onto interchangeable resource replicas, choosing among a frozen
candidate set using local delay cost plus public congestion and conflict prices. Under
the stated finite-game assumptions, those prices align unilateral decisions with a
global social-cost objective. The
strategic object is fixed by Decision D1 (§3.1): the bundle model, decided 2026-09-13.

The submission will make three bounded claims:

1. **Theory:** the resource-allocation game is an exact potential game under the stated
   charging, symmetry and separability assumptions, and uniform charging is necessary
   for the pairwise case.
2. **Mechanism:** PACT implements local activation, pricing, ledger updates and
   deterministic instrumentation independently of LLM and filesystem I/O.
3. **Evidence:** on repository-derived workloads, PACT changes the trade-off between
   modeled system cost and normalized pair exposure relative to a small, informative
   comparator set of allocation methods.

The submission will **not** claim that PACT improves end-to-end autonomous coding,
patch correctness, developer productivity or verified throughput unless a
separate real-agent experiment directly measures the corresponding outcome.

## 2. Repository contract

The repository has three research-content roots. Root-level files only provide
project-wide entry points and policy.

```text
pact-multiagent/
├── README.md
├── AGENTS.md
├── Makefile
├── pyproject.toml
├── uv.lock
├── .env.example
├── .gitignore
│
├── docs/
│   ├── PLAN.md                         # this canonical plan
│   ├── 01_BASELINE_RESEARCH.md
│   ├── 02_EXPERIMENT_PLAN.md
│   ├── 03_IMPLEMENTATION_BLUEPRINT.md
│   ├── proposal/                       # original proposal PDFs
│   └── archive/                        # superseded plans/source uploads
│
├── manuscript/
│   ├── main.tex                        # to be created
│   ├── references.bib                  # to be created and verified
│   ├── sections/                       # claim-oriented section sources
│   ├── generated/                      # tables/macros generated from results
│   └── figures/
│       ├── scripts/                    # deterministic figure code
│       └── generated/                  # generated figure files
│
└── artifact/
    ├── README.md
    ├── DATA.md
    ├── NORMALIZATION.md
    ├── requirements-data.txt
    ├── configs/                        # datasets, experiments and methods
    ├── data/                           # raw, normalized, curated and manifests
    ├── pact_artifact/                  # single installed Python package
    │   ├── pact/                       # frozen legacy real-agent harness
    │   ├── game/                       # pure mechanism mathematics
    │   ├── coordination/               # method-neutral allocation contract
    │   ├── data/                       # workload preparation
    │   └── pilot/                      # optional real-agent feasibility checks
    ├── tests/                          # all unit/integration/property tests
    ├── runs/                           # canonical JSONL run traces
    ├── results/                        # evaluator-derived outputs
    ├── scripts/                        # reproducibility entry points
    └── docker/                         # controlled execution environments
```

Path ownership rules:

- `docs/` contains specifications and decisions, never measured result files.
- `manuscript/generated/` and `manuscript/figures/generated/` are written only by
  rendering scripts consuming evaluator output.
- `artifact/runs/` contains append-only raw evidence; JSONL is canonical.
- `artifact/results/` contains derived values and can always be regenerated.
- `artifact/pact_artifact/game/` stays pure: no network, LLM, Git or filesystem operations.
- `artifact/pact_artifact/coordination/` owns the confirmatory allocation contracts, methods,
  runner, event schema and evaluator. `artifact/pact_artifact/pact/` is the frozen legacy
  real-agent harness and is not imported by the confirmatory path.
- A method changes only the `CoordinationMethod`; manifests, budgets, instance,
  environment semantics and evaluator remain identical across methods.

## 3. Scientific model freeze

### 3.1 Empirical object

The confirmatory evaluation is a **trace-driven allocation experiment**. It is not an
end-to-end coding-agent benchmark.

> **Decision D1 — the strategic object. DECIDED 2026-09-13: the bundle model.**
> An action is a resource bundle `a_i` drawn from a finite, frozen candidate set `A_i`,
> exactly as in the proofs of `docs/proposal/main.pdf` §4 and in `artifact/pact_artifact/game/`.
> Fixed functional progress is obtained by construction of `A_i`: every candidate places
> the same immutable functional demand, so a method chooses where a task executes, never
> what it accomplishes. Consequences: `artifact/pact_artifact/game/` needs no change to its
> mathematics, and progress invariance becomes a machine-checkable property of benchmark
> construction rather than an untested modelling claim. The claim that the analysis
> sections carry over is **not** assumed: M5 contains a theorem-to-implementation mapping
> audit that must pass before any analysis text is reused.
>
> **Rejected alternative.** An earlier revision of this plan replaced the bundle with
> `a_i = (s_i, l_i)`, an execution slot and validation lane. That is a different game,
> not another view of the same one: it changes what Theorem 4.2 characterizes and what
> Contributions 1-2 claim, requires re-deriving the potential, rewriting manuscript
> §3-§5, and costs Theorem 4.2's necessity result its motivating asymmetric-harm story.
> At least a week of theory work, incompatible with the 2026-10-02 deadline. Rejected.
> `(slot, lane)` must never be used as the active model in plan, manuscript or code; it
> may appear only where a document records this decision, as here.

### 3.1.1 Candidate construction contract

A candidate set is not "some footprints the benchmark produced". It is a placement space
over an immutable demand, and the distinction is what makes the equivalence claim
checkable instead of asserted.

For each episode:

- task `i` carries an immutable typed **functional demand**
  `D_i = (D_i^repo, T_i)`, where `D_i^repo` is the repository-resource set at exactly
  one frozen granularity and `T_i` is the complete required-test list; both are fixed by
  the benchmark instance and never by a method;
- the resource universe is **replica-indexed**. Repository resources are pairs
  `(abstract repository resource, workspace replica)`. Validation resources are shared
  worker IDs `validation_worker[v]`; different tasks choosing the same worker therefore
  contribute to the same occupancy count;
- an action `a_i` in `A_i` is a **placement** of `D_i` onto replicas as specified below;
- the task-indexed **functional projection** `pi_i(a_i)` drops repository replica IDs,
  verifies that exactly one shared validation worker was selected, and restores the
  immutable test-list metadata `T_i`. The construction invariant is

  ```text
  for every task i and every a_i in A_i:   pi_i(a_i) = D_i
  ```

  where the validation-job resource retains `T_i` as immutable metadata. Thus no
  candidate may add, drop or substitute a repository resource or required test, and no
  candidate may change verification level. Candidates differ only in where identical
  work is placed;
- congestion occurs when tasks co-occupy a concrete resource with nondecreasing delay
  `d_r`;
- structural exposure occurs between tasks whose placements meet on interacting concrete
  resources under the frozen interaction graph;
- `D_i`, `A_i`, parameters, environment and evaluator are identical across methods;
- no method chooses an alternative patch, verification level or implementation strategy.

**Feasible placement topology, frozen.** Treat `T_i` as immutable task metadata carried
into the validation event; individual tests are not separately charged resources. A
placement is

```text
a_i(w, v) = {(r, w) : r in D_i^repo} union {validation_worker[v]}
```

where every repository resource of the task uses the same workspace replica `w`, and
the complete test list is assigned to shared worker replica `v`. A candidate may not scatter
one task's files across workspaces. The primary topology has two workspace replicas;
the one- and four-replica cases are a bounded sensitivity analysis, not additional
confirmatory factors. For `N <= 32` and the capacity grid of §6.3, a primary-topology
candidate set has at most 128 placements; the four-workspace sensitivity has at most
256. Both are enumerated rather than sampled.

**Interaction-graph lifting, frozen.** Let `h_abs(r,s)` be the repository-derived
interaction weight over abstract repository resources. Its concrete-resource lift is

```text
h((r, w), (s, w')) = h_abs(r, s)  if w = w';  otherwise 0.
```

Thus the model measures immediate same-workspace exposure. Cross-workspace merge cost
is outside the model and must appear as a construct-validity limitation; a workspace
replica is a logical allocation resource, not an executed Git worktree, and is not
claimed to eliminate eventual integration work. Validation workers
interact only through occupancy delay, not through `h`. Candidate enumeration and all
methods use lexicographic `(workspace_id, worker_id)` ordering; stochastic methods draw
only from the manifest seed. A task with fewer than two valid placements is retained
for workload description but excluded from method-effect estimation and reported
separately.

Two placements represent the same fixed task demand in the allocation model by
construction. The predicate verifies representational equivalence; it does not by
itself establish end-to-end task completion, which remains outside the confirmatory
evaluation.

**Routable conflict.** The invariant has a consequence that must be measured, not
assumed. Let `X(a) = sum_{i<j} c_ij(a)` over a feasible allocation. Define pairwise
envelopes, which are computable without enumerating joint allocations:

```text
X_min = sum_{i<j} min_{a_i in A_i, a_j in A_j} c_ij(a_i, a_j)
X_max = sum_{i<j} max_{a_i in A_i, a_j in A_j} c_ij(a_i, a_j)
```

Then define

```text
routable_conflict_share = (X_max - X_min) / X_max, if X_max > 0; otherwise 0.
```

Conflict incurred under every feasible placement is a constant no mechanism can price
away. Zero-routability episodes remain in the primary workload as negative controls and
are never silently excluded; conflict-specific effect estimates are additionally
reported for the pre-declared `routable_conflict_share > 0` subset. The full distribution
and the population coverage of that subset are required workload-table columns.

**Measured behaviour of this quantity, and what it is therefore used for.** The envelope
minimizes each pair *independently*, and under the frozen topology any two interacting
tasks can always be placed in different workspaces. So `X_min` is identically zero
whenever `W >= 2`, and `routable_conflict_share` takes exactly two values: 1.0 for any
episode carrying interaction, 0.0 otherwise. This was measured, not predicted, on the
first builder run (`artifact/results/d1_closure/d1_closure_report.json`: share = 1.000 on
every episode, while only 12/28 and 15/28 task pairs interacted at all).

The quantity is therefore **a feasibility flag, not a graded measure**, and this plan uses
it only as such. Three consequences, frozen:

1. no outcome, table or figure ranks episodes or methods by `routable_conflict_share`;
2. the graded quantity reported against allocations is **normalized realized exposure**
   `X(a) / X_max` (section 6.4), which measures what an allocation did rather than what
   the placement space permits;
3. the *jointly* achievable minimum — `min` over joint placements of `sum_{i<j} c_ij`,
   which is a graph-partitioning problem and is the quantity a mechanism can actually
   move — is reported as a secondary workload diagnostic with its computation status
   (`exact` by enumeration on small instances, `heuristic_upper_bound` otherwise, which
   makes the reported share a lower bound). It is never substituted for the frozen field
   above without a written protocol amendment.

**D1 closure conditions.** The model is decided; its construction is not yet
demonstrated. D1 counts as closed *for execution* only when all five hold, and the
repository arm does not start before then:

1. a manifest schema carrying `task_demand` (`D_i`) and `candidate_generation` — the
   replica space, the generator and its parameters;
2. an executable equivalence predicate asserting `pi_i(a) = D_i` for every candidate, run
   as a manifest-validation step, not as a review convention;
3. a candidate builder that runs end to end on at least one real repository;
4. a report over that repository of the fraction of tasks admitting at least two valid
   candidates, and the distribution of `|A_i|`;
5. a report of the routable conflict share defined above.

If (3) or (4) fails — few tasks admit a second placement — the game is degenerate on
repository data, and the honest response is Fallback F1 (§10), never a weaker
equivalence rule.

### 3.2 Cost and prices

The pre-registered modeled social cost must be a sum of:

1. per-resource congestion cost `n_r d_r(n_r)` summed over every occupied concrete
   resource;
2. pairwise structural-interaction cost. **Convention, frozen:** each unordered pair is
   enumerated exactly once and weighted by `2 gamma`, because both participating tasks
   incur the cost and the system total is the sum of private costs:

   ```text
   Cost(a) = sum_r n_r d_r(n_r) + 2 gamma sum_{i<j} c_ij
   ```

   This is what `game/cost.system_cost` computes today. The same convention — one
   enumeration, factor `2 gamma` — must appear identically in the proofs, the evaluator,
   the ILP objective and the manuscript. A factor-of-two drift between any two of them is
   a correctness bug, not a notation preference, and §3.3's oracle test is what catches
   it;
3. nothing else. Any additional term is an extension, reported separately.

PACT exposes two externality prices:

- a congestion price equal to the marginal capacity externality;
- a conflict price equal to the marginal pairwise interaction externality.

Every symbol used in the implementation must map to one manuscript definition. Any
empirical term outside the theorem assumptions must be reported as an extension and
must not inherit the exact-potential guarantee.

### 3.3 Theory claim gates

Before submission, executable exhaustive/property tests must verify for small finite
instances:

- unilateral priced-cost change equals potential change;
- potential and social-cost minimizers coincide under uniform charging;
- deterministic best response never increases the potential;
- unfiltered log-linear transition ratios match the theoretical Gibbs ratio;
- invalid configurations fail explicitly rather than returning placeholder values;
- the priced potential computed by an **independent oracle** equals the system cost,
  where the oracle reconstructs **both** terms without reusing either closed form:
  congestion by telescoping the priced per-use cost
  `d_hat_r(k) = k d_r(k) - (k-1) d_r(k-1)` over occupancies, and conflict by summing each
  agent's private conflict cost plus its conflict toll over agents and dividing by two
  (each unordered pair is seen from both endpoints), which must reproduce the `2 gamma`
  pair convention of §3.2. Telescoping alone checks only congestion and is not sufficient.
  A comparison of the two closed forms `game/cost.system_cost` and
  `game/pricing.priced_potential` alone does not count as this gate;
- the factor-of-two convention is asserted once, in a test that fails if the evaluator,
  the ILP objective and `system_cost` disagree on one hand-computed instance;
- every global minimizer of system cost is a pure Nash equilibrium of the priced game,
  verified exhaustively on small instances (Theorem 4.5, price of stability one);
- a deliberately non-uniform charging rule breaks the exact-potential identity on the
  Remark 1 counterexample, so the sufficiency test is demonstrably not passing
  vacuously;
- the finite-step bound of Theorem 4.8 holds on generated instances: improving commits
  do not exceed `(F+1) R / max(epsilon, delta_min)`;
- property-based generation (`hypothesis`) covers the identities above over randomized
  small instances, not only hand-built fixtures.

Required manuscript qualifications:

- state price of stability as a ratio only when optimum cost is positive;
- call `3 + 2 sqrt(2)` an upper bound, not proof that the worst case is unimproved;
- state log-linear learning as an idealized finite-state update process, not learning
  behavior of language-model agents;
- report per-activation implementation work as `O(K B Delta)` unless a tighter bound
  is established for the actual candidate enumeration;
- distinguish per-activation computation from convergence time, communication and
  ledger contention.

### 3.4 Parameter freeze: delays, conflict weight and edge weights

The modeled social cost has no value until `d_r`, `gamma` and the edge weights are
fixed. **Decision P1 (2026-09-14):** `artifact/configs/parameters.yaml` is the final
parameter definition for the static-allocation study. Its coefficients are dimensionless
modeling choices, not estimates of wall-clock delay. Empirical delay calibration is not
a precondition for this experiment and is deferred to a future coding-agent execution
study. Production interaction-graph evidence remains workload-specific and is frozen in
the confirmatory manifests.

**Delay functions.** Use the affine family `d_r(k) = alpha_r k + beta_r` with
`alpha_r, beta_r >= 0`, assigned per resource *class* (file, symbol, test, validation
worker), not per resource instance. The values in `parameters.yaml` are **declared,
dimensionless modelling parameters, pre-registered before any method result is
inspected**. They define normalized modeled-cost units and are not converted into
seconds, CI minutes or another physical unit. TravisTorrent is not used to fit or justify
these coefficients in the static study; no result may be described as calibrated from
TravisTorrent.

**Conflict weight `gamma`.** `gamma` sets the exchange rate between congestion and
conflict and therefore drives every comparison. Freeze one primary value with a written
justification and pre-register a sweep of at least three values spanning the regimes
where each term dominates. The primary value appears in the main table; the sweep
appears as a robustness figure. Any conclusion that reverses across the sweep is
reported as reversing.

**Edge weights.** `h(r,s)` derives only from the frozen evidence of §6.1. Weight
construction, normalization and any truncation are frozen with the manifest and
checksummed. For the v1 COCHANGE-only arm, Decision P2 (2026-09-16) freezes
`h_abs(r,s) = cochange_jaccard(r,s)` for distinct resources, with no additional
threshold, normalization or truncation; direct same-file collision uses
`default_collision = 1.0`. IMPORT, CALL and COVERAGE remain outside this arm.
Temporal leakage is decided by Git ancestry: an evidence commit is admissible only
when it is an ancestor of the pinned `base_commit_full`. Commit timestamps are
retained for audit, but timestamp-after-base anomalies are reported separately and
are not treated as future evidence when ancestry passes.

Exit: one frozen `artifact/configs/parameters.yaml`, referenced by checksum from every
episode manifest, containing the delay family, class-level `alpha`/`beta`, `gamma`, the
sweep grid and the justification for each. No parameter is edited after the first
confirmatory cell runs.

**Operational freeze order:** merge code and documentation; run the full tests and a
builder smoke over every registered gamma; record the final canonical UTF-8/LF
parameter-file checksum; generate and validate the confirmatory D1/H--G report; bind
every confirmatory manifest
to that checksum; freeze manifests, shard lists and commit SHA; only then start a
confirmatory cell. Any later YAML edit creates a new protocol version and requires new
manifests and run IDs.

**Required manuscript wording:** costs are "modeled social cost in normalized units."
The paper states that the relative scaling of repository and validation-resource
congestion is a modeling choice, interprets results comparatively, reports the frozen
gamma/capacity sensitivity grid, and defers empirical wall-clock calibration to a
coding-benchmark extension.

## 4. Manuscript restructure

### 4.1 Title and positioning

Working title:

> PACT: Potential-Aligned Decentralized Coordination for Concurrent
> Software-Engineering Tasks

The manuscript consistently uses “concurrent software-engineering tasks” for the
evaluated object. “Coding agents” may appear as motivation and future deployment,
but not as the demonstrated empirical subject.

### 4.2 Main-paper structure and target budget

| Section | Purpose | Target pages |
|---|---|---:|
| Abstract | Problem, mechanism, theorem, actual evaluation and boundary | 0.4 |
| 1. Introduction | SE problem, gap, thesis and four contributions | 1.4 |
| 2. Background and Related Work | Coordination taxonomy, closest allocation mechanisms, comparator-scope defense | 1.4 |
| 3. Problem Formulation | Demand, placements, resources, prices and social cost | 1.9 |
| 4. PACT | Prices, activation protocol, information boundary | 2.2 |
| 5. Analysis | Exact potential, convergence, PoS and qualified PoA bound | 3.0 |
| 6. Experimental Method | Workload construction, methods, metrics, statistics | 2.6 |
| 7. Results | RQ-ordered measured results only | 2.5 |
| 8. Discussion and Threats | Applicability, failure regimes, construct validity | 1.3 |
| 9. Conclusion | Bounded takeaway | 0.4 |
| **Total** | Excluding references | **17.1** |

The budget targets 17.1 pages against an 18-page limit. The previous 17.8 left no room
for the author block, figure drift or camera-ready adjustment, and a budget that only
fits before those exist is not a budget.

**Template.** FSE 2027 Research Track uses ACM single-column `acmsmall`, not `sigconf`.
The first Lane B task is to confirm the exact template, page limit and whether
references and appendices count against it, directly from the official CFP, and to
record the answer here; a template switch late in the sprint reflows every figure and
table. Single-column changes what fits in a figure, so figure scripts target the
single-column measure from the start.

Long proofs may move to a supplement, but the main paper must contain enough proof
intuition and definitions to evaluate soundness without the supplement.

### 4.3 Paste-ready claim language

Core thesis:

> Concurrent software-engineering tasks compete for shared code and validation
> resources. PACT coordinates their execution through local congestion and conflict
> prices that align decentralized placement decisions with a global objective.

Evaluation boundary:

> We conduct a trace-driven allocation evaluation rather than an end-to-end evaluation
> of autonomous coding agents. Repository data determine each task's immutable demand
> and the interaction weights; the evaluated methods determine only where that demand is
> placed, under an otherwise identical workload. The model has no time axis, so we make
> no claim about schedules, latency or throughput.

Conclusion boundary:

> Our results support PACT as an allocation mechanism under fixed task demands.
> They do not establish improvements in patch correctness or end-to-end autonomous
> software development, which require a common real-agent harness and substantially
> greater execution budget.

Forbidden until directly supported:

- “PACT improves verified throughput.”
- “PACT coordinates autonomous coding agents end to end.”
- “PACT scales independently of the number of agents.”
- “PACT is production ready.”
- “PACT outperforms state of the art” based on projected or transposed numbers.

### 4.4 Contributions

The introduction will claim exactly four contributions:

1. a finite allocation-game formulation for fixed software-task demands over
   replica-indexed resources;
2. two-price incentive alignment and its theoretical characterization;
3. a reproducible event-driven reference implementation with canonical JSONL traces;
4. a repository-derived evaluation against independent, fixed-order greedy,
   conflict-aware greedy, centralized heuristic and exact optimization comparators.

## 5. Research questions and hypotheses

### RQ1 — Coordination effectiveness

How does PACT affect modeled system cost, structural conflict exposure, peak resource
occupancy and interaction-free co-allocation relative to unconstrained and
fixed-order allocation?

Primary confirmatory hypothesis: the repository-weighted mean paired relative cost
difference of PACT versus IndependentChoice is at most `-0.10`; that is, PACT reduces
modeled social cost by at least 10%. Normalized pair exposure and comparisons with
FixedOrderGreedy, ConflictAwareGreedy and CentralGreedy are secondary estimands reported
with uncertainty intervals, not additional superiority claims.

### RQ2 — Solution quality

How close is PACT to centralized greedy allocation and the exact ILP optimum on
tractable instances?

This RQ is estimative rather than a superiority hypothesis. Report the distribution
and repository-bootstrap interval of PACT's optimality gap on instances for which the
ILP reports an optimal solution. Timeouts and lower bounds are reported separately and
never labeled exact optima.

### RQ3 — Mechanism behavior

What is contributed by congestion pricing, conflict pricing and stochastic versus
deterministic activation?

Pre-specified ablations:

- no prices;
- congestion price only;
- conflict price only;
- both prices, deterministic best response;
- both prices, log-linear updates.

### RQ4 — Robustness and scaling

How do results vary with task count, continuous interaction density, validation
capacity, update order and repository?

No absolute LOW/MEDIUM/HIGH overlap claim is permitted. Density is analyzed as a
continuous variable; descriptive bins, if needed for plots, are quantiles conditioned
on workload size and are not treated as natural categories.

## 6. Evaluation protocol

### 6.1 Workload

Freeze one manifest per episode containing:

- repository and pinned revision;
- task IDs, each task's immutable demand `D_i`, and its candidate placement set `A_i`
  with the generator and parameters that produced it;
- the routable conflict share of the episode (§3.1.1);
- interaction-graph provenance and checksum;
- the resource set and each task's frozen candidate set `A_i`;
- capacity parameters;
- seed and activation order;
- schema and artifact versions.

Use only interaction evidence supported by the completed pipeline. The minimum
submission scope is target-file overlap plus Git co-change evidence. Import, call and
coverage edges may be added only after their extractor, normalization and validation
are complete and frozen. For this release, the minimum submission scope is data/protocol
v1: target-file overlap for H plus Git co-change evidence for G (`G=COCHANGE-only`).
Import, call and coverage edges are reserved for data/protocol v2; they must not be
added to v1 manifests or v1 results. Version 2 requires its own extractor,
normalization, validation, provenance, checksums and manifests, followed by rerunning
all methods on the v2 inputs.

**Separation of the workload graph from the interaction graph.** The workload-design
graph `H` (task pairs sharing a target file) selects episodes and sets their density;
the interaction graph `G` defines exposure and prices. If `G`'s only evidence is
target-file overlap, the two collapse into one signal and three consequences follow:
ConflictAwareGreedy becomes oracle-perfect by construction, density becomes a definitional
rather than a measured factor, and PACT's conflict price is evaluated against the same
relation that built the workload. This is a construct-validity threat, not a nuisance.
Required response, in order of preference:

1. build `G` primarily from Git co-change evidence, already extracted under
   `artifact/pact_artifact/interaction_graph/git_history/`, and use target-file overlap only as a
   secondary component with a declared weight;
2. report a sensitivity analysis with target-file-overlap edges removed from `G` and `H`
   unchanged;
3. failing both, state the circularity explicitly in Threats and drop every claim that
   density is an independent experimental factor.

The chosen option is recorded in the manifest and named in the Threats section.

**Candidate-set construction.** Under Decision D1 the manifest also records,
per task, how `A_i` was produced and the evidence that every candidate satisfies the
same functional requirement. That record is the replacement for the proposal's
untested progress-invariance assumption and is a submission blocker, not a nicety.

### 6.2 Comparator set

The confirmatory object is a **static allocation**: one placement per task, no time axis,
no start or end events. Comparator names and semantics must respect that. Admission
control, queueing and serialization are temporal policies and cannot be expressed in this
model; naming a method "FIFO" or "serialize" without a time dimension would misdescribe
what it does and invite exactly the reviewer question the plan exists to prevent. Any
genuinely temporal comparator requires adding a time or wave dimension to the model,
which reopens Decision D1 and is out of scope for this submission.

Confirmatory comparators are deliberately limited to:

1. **IndependentChoice:** every task takes its own cheapest placement, ignoring
   congestion and conflict externalities. Ties are resolved by an independent,
   manifest-seeded draw per task; using one shared lexicographic tie would create
   artificial coordination on replica zero. Replaces the earlier "NoCoord";
2. **FixedOrderGreedy:** tasks allocate one at a time in a fixed, manifest-declared
   order, each taking its cheapest placement given those already allocated; congestion
   only. Replaces the earlier "FIFO" and carries no admission or queueing semantics;
3. **ConflictAwareGreedy:** the same fixed-order procedure with the conflict term
   included in each step's objective, using the same frozen interaction oracle that
   defines workload exposure. Replaces the earlier "ConflictSerialize";
4. **CentralGreedy:** centralized graph-based allocation heuristic over the whole
   instance. It orders tasks by descending weighted degree in the abstract interaction
   graph, then task ID, and assigns the placement with minimum incremental full system
   cost, breaking placement ties lexicographically;
5. **ILP:** exact optimum for small instances with solver status, bound and gap;
6. **PACT:** proposed decentralized method.

Methods 2 and 3 differ in exactly one term, which is what isolates the value of conflict
awareness in a centralized-order baseline, and 3 against 6 is what isolates decentralized
pricing from centralized ordering.

PACT ablations answer mechanism questions and are more important than adding broad
published-system reimplementations. CoAgent, STORM, HiveMind, CONCUR, ChatDev,
MetaGPT, DRF and learned schedulers are related work or future comparisons unless a
faithful implementation passes the same contract and protocol before the freeze.

### 6.3 Factors

Minimum confirmatory grid:

- task count: `{4, 8, 16, 32}`;
- continuous interaction density: sampled across the feasible repository-conditioned
  range rather than forced into three absolute strata;
- validation capacity: `{0.5x, 1x, 2x}` relative to workload size;
- multiple deterministic seeds/activation orders;
- repository as a grouping factor.

`N=64` is an optional scaling extension, not required for the main claim. Add it only
after the full `N <= 32` pipeline is complete and reproducible.

**Capacity is operationalized as replica count, and only that.** A capacity level sets
the number of functionally interchangeable validation-worker replicas available to the
episode, rounded from the multiplier and recorded in the manifest. It does not change
`d_r`, does not change `alpha`/`beta`, and does not change which candidates exist beyond
the placements those replicas make available. Co-varying replica count with price scale
would confound capacity with the parameters of §3.4, and no result may be produced from
a configuration that does both.

**Resource ontology.** Files, symbols, tests and validation workers are distinct resource
classes, and adding their congestion into one scalar double-counts whenever one class is
structurally nested in another — a test that exercises a file, a symbol inside that file.
Before the freeze, declare and validate: which classes enter the cost, the nesting
relation between them, and the normalization rule that prevents one physical contention
from being charged twice. The minimum defensible position is to charge congestion on
non-nested classes only — repository resources at one granularity plus validation workers
— and to record the excluded classes explicitly. This declaration is frozen with
`parameters.yaml` (§3.4).

### 6.4 Outcomes

Primary outcome:

- modeled social cost, defined and frozen before inspecting method results.

Secondary outcomes, each computed by the common evaluator from the canonical trace:

- the congestion and conflict components of the primary outcome, reported separately;
- **normalized pair exposure:** `X(a) / X_max` when `X_max > 0`, otherwise zero. It
  replaces "conflict exposure per 100 scheduled tasks", which presumed a schedule this
  model does not have;
- **routable exposure avoided:** `(X_max - X(a)) / (X_max - X_min)` when
  `X_max > X_min`; it is undefined and reported as `not_applicable` otherwise, never
  coerced to zero. This is the fraction of movable conflict mass the method avoided.
  Because `X_min` is identically zero under the frozen topology (section 3.1.1), it
  currently equals `1 - normalized pair exposure`; it is retained as a distinct column
  so a later topology change does not silently redefine either quantity;
- the episode's `routable_conflict_share` and its joint-achievable counterpart travel
  with every row as **workload diagnostics**, never as outcomes (section 3.1.1);
- peak and mean occupancy of validation replicas, and of the most contended resource;
- **interaction-free co-allocation:** the number of tasks whose placements are pairwise
  interaction-free. This is a structural property of an allocation and is *not*
  concurrency; it is never described as concurrency, throughput or parallelism;
- activation count, commit/abort/fallback counts and convergence status;
- optimality gap where a valid ILP optimum or bound exists.

These are model quantities, not timings. The confirmatory experiment has no wall clock
and no time axis, so makespan, queue time, latency percentiles, throughput per hour and
any statement about tasks running "at the same time" are not outcomes and not available
as intuition. Where the manuscript wants a load intuition it uses peak occupancy and says
so.

Do not report conflicts per 100 verified tasks or verified throughput in the
trace-driven experiment. A small real-agent validation, if completed, is labeled
exploratory and uses a separate evaluator denominator.

### 6.5 Statistical analysis

- Preserve episode-level outcomes; do not report aggregate-only evidence.
- Pair methods by the identical episode manifest and seed.
- Report effect sizes and uncertainty intervals, not significance alone.
- Model repository as a grouping/random effect where estimable.
- Include density, capacity and task count and pre-specified interactions needed by
  the RQs.
- Correct multiplicity over the declared confirmatory contrasts only.
- Treat solver timeouts and infrastructure failures as explicit statuses.
- Do not estimate paired-outcome variance from unrelated TravisTorrent duration data.
- Do not make tail-latency claims from four or six observations per cell.

`docs/02_EXPERIMENT_PLAN.md` still carries the superseded protocol — verified throughput
as the RQ1 primary, Holm over six contrasts, LOW/MEDIUM/HIGH strata — and must not be
read as the active statistical plan until it is rewritten. Until that rewrite lands,
this section is authoritative.

Frozen before the first confirmatory cell and implemented in one analysis script under
`artifact/scripts/`:

- **unit of analysis:** the episode, paired across methods by identical manifest and
  seed. **Unit of generalization:** the repository;
- **primary estimand:** for each repository, average the paired episode-level relative
  difference `(Cost_PACT - Cost_IndependentChoice) / Cost_IndependentChoice`, then give
  every repository equal weight in the cross-repository mean. Instances with zero
  IndependentChoice cost are reported separately and do not enter a ratio silently;
- **adjusted robustness model:** `modeled_social_cost ~ method + log2(N) + density + capacity +
  method:density + method:capacity + (1 | repository)`, fitted on paired episode
  outcomes. The `method:capacity` term is required because RQ4 asks whether methods
  respond differently to capacity; without it that question has no estimand;
- **confirmatory decision:** the primary claim is supported only when the upper bound
  of the two-sided 95% repository-bootstrap interval for the primary estimand is below
  `-0.10`. PACT comparisons with FixedOrderGreedy, ConflictAwareGreedy and CentralGreedy
  are secondary contrasts, Holm-corrected at family `alpha = 0.05`; they support only
  the direction and magnitude their intervals justify. ILP is the optimality reference,
  not a contrast. Ablations stay outside the confirmatory correction family;
- **smallest effect of interest:** a 10% relative reduction in modeled social cost
  against `IndependentChoice`, declared now and never revised after seeing data. An
  estimated reduction whose magnitude is below 10% is reported as "no practically
  relevant difference", which is a publishable outcome under this plan;
- **power:** 0.80 at `alpha = 0.05` for the primary PACT-versus-IndependentChoice
  estimand; secondary contrasts are not advertised as powered superiority tests;
- **uncertainty:** paired bootstrap over repositories, 10,000 resamples, reported as
  effect size with interval; no claim rests on significance alone;
- **pilot registration:** `artifact/configs/pilot_gate.yaml` is a separate frozen
  registration for the method-blinded pilot, including the five-repository minimum,
  bootstrap/variance settings, cohort rule and clean-environment reproduction command;
  it must not be edited by changing `runtime_protocol.yaml`;
- **repetitions, bounded in advance:** start with 20 repositories and 6 seeds per cell.
  Using method-blinded pilot variance, expand once to 40 repositories if the conservative
  power calculation for a 10% effect is below 0.80; independently increase to 12 seeds
  only if stochastic-method Monte Carlo error exceeds 20% of between-repository
  variation. These are the only permitted expansions. Five pilot repositories do not
  support inference themselves;
- **blinded variance estimation:** the pilot variance check runs on method-blinded
  episode outcomes — labels permuted, differences taken within manifest — so no method
  ranking is visible while the design is being fixed. The estimate is recorded before
  unblinding;
- **unstable variance:** if the blinded estimate's bootstrap interval spans more than a
  factor of two, take its upper end, run the maximum seed count, and record that the
  design was set conservatively. Never take the point estimate in that case, and never
  re-run the check until it comes out smaller;
- the MDE argument in `docs/proposal/main.pdf` §6.2 is void: it used TravisTorrent
  duration variance for a paired outcome that variance does not describe;
- **statuses:** solver timeouts, non-convergence and infrastructure failures are
  explicit categorical outcomes, never dropped and never imputed.

## 7. Artifact architecture

### 7.1 Responsibility boundaries

```text
Agent              = immutable task demand; not method-specific
CoordinationMethod = selects placement actions; the experimental treatment
Environment        = immutable instance, replica topology and graph
Evaluator          = derives all paper metrics from canonical traces
```

No coordinator computes headline metrics. No evaluator changes allocation behavior.
No game function reads files, calls an LLM or mutates a ledger.

### 7.2 Integration target

The confirmatory path combines the pure game engine with the method-neutral allocation
contracts already under `artifact/pact_artifact/coordination/`. The legacy real-agent harness
under `artifact/pact_artifact/pact/` remains frozen and is not an integration dependency:

```text
Frozen episode manifest
        |
        v
AllocationRunner -- CoordinationMethod -- pure game functions
        |
        v
versioned events.jsonl
        |
        v
Common Evaluator --> episode.csv --> statistics --> manuscript/generated
```

The confirmatory simulation uses a manifest-declared serial activation order to model
standard asynchronous one-agent-at-a-time updates; this is an event order, not elapsed
time or a scheduling claim. CAS safety is tested separately by concurrent activation
stress tests. CAS attempts, commits, aborts, retries and fallbacks remain diagnostic
events, but wall-clock contention is not a headline outcome.

### 7.3 Canonical event requirements

Every JSONL event includes:

- `schema_version`, `run_id`, `episode_id`, `method`, `seed`;
- monotonic sequence number plus timestamp;
- `event_type`, task/agent identifier and action identifier where applicable;
- referenced resource identifiers and the committed bundle;
- outcome and structured failure code;
- metadata sufficient to recompute, not merely restate, paper metrics.

Large prompts, patches and repository files are stored separately and referenced by
relative path plus checksum.

## 8. Ordered implementation milestones

Milestones follow `docs/03_IMPLEMENTATION_BLUEPRINT.md`. Existing code does not waive
an earlier milestone's acceptance criteria; audit and close them in order.

### M0 — Repository and contracts

- [x] three-root repository structure established;
- [x] one package/import strategy documented and tested;
- [x] versioned manifest and event schemas;
- [x] method-neutral core dataclasses;
- [x] deterministic event logger and fake inputs;
- [x] no baseline behavior added as part of M0 work;
- [x] the full `python -m pytest` equivalent of `make test` passes; GNU Make is not
  installed on the Windows audit host;
- [x] test and analysis dependencies declared in `pyproject.toml` — the data extra, plus
  numpy/scipy/statsmodels and an ILP solver — rather than assumed present;
- [x] data-pipeline tests needing heavy optional dependencies are marked and skipped
  cleanly instead of erroring.

Exit: imports, schema round trips and the full test command pass on a clean
environment.

### M1 — Deterministic common harness

- [x] one `AllocationRunner` for every confirmatory method;
- [x] Environment separated from Coordinator;
- [x] common resource-occupancy execution model;
- [x] common evaluator consumes JSONL only;
- [x] hand-built trace tests establish exact metric values.

Exit: a synthetic episode runs end to end and regenerates an episode row.

### M2 — Cheap comparators

This is new implementation work, not an audit. The existing `NoCoord`, `FIFO` and
`ConflictSerialize` under `artifact/pact_artifact/pact/coordinators/` implement an
*admission-control* contract for the real-agent harness (`on_agent_ready`,
`before_write`, `request_ci`) and cannot be reused for an allocation experiment; they
stay only on the deferred real-agent path.

- [x] `IndependentChoice`: each agent takes its own cheapest placement, ignoring others;
- [x] `FixedOrderGreedy`: sequential allocation in a manifest-declared order, congestion
  term only, with deterministic documented tie-breaking;
- [x] both consume `CoordinationInstance` and emit the same canonical trace as PACT;
- [x] paired synthetic traces are reproducible.

Exit: no method-specific metric or hidden workload transformation exists, and switching
method changes only the `CoordinationMethod` implementation.

### M3 — Isolation diagnostic

- [ ] retain worktree execution only as an implementation diagnostic;
- [ ] do not label it “lock + OCC” unless locks, validation and retry exist;
- [ ] log merge policy and failures explicitly.

This milestone is not required as a confirmatory allocation comparator.

### M4 — Conflict-aware comparator

- [x] implement oracle `ConflictAwareGreedy` first;
- [x] the conflict term enters each greedy step's objective; the method never defers or
  removes a task, there being no time axis to defer it to;
- [x] defer predicted mode until a frozen model and repository-disjoint evaluation
  exist.

Exit: oracle decisions can be reconstructed from manifest plus graph.

### M5 — PACT integration

- [x] build the manifest-to-`CoordinationInstance` adapter under Decision D1:
  frozen candidate sets, interaction graph and delay parameters into pure game state,
  with no re-derivation of the game itself;
- [x] connect PACT through the common `CoordinationMethod` interface and
  `AllocationRunner`;
- [x] keep the confirmatory activation order deterministic and test CAS/retry behavior
  in a separate concurrency stress suite;
- [x] log potential/cost identities at each aligned committed move and mark ticket
  fallback deltas unknown rather than fabricating them;
- [x] add property tests for every theorem retained as an instantiated artifact claim;
- [x] **theorem-to-implementation mapping audit**: one table, checked into
  `docs/`, with a row per theorem and proposition of the manuscript's analysis section
  giving its hypotheses, the code path that instantiates them, the test that exercises
  it, and an explicit verdict of `holds`, `holds with stated restriction` or `not
  instantiated`. Any analysis text reused from the proposal must have a row. Rows marked
  `not instantiated` are either removed from the paper or restated as claims about the
  idealized process, never left ambiguous.

Exit: PACT and comparators run the same episode with only the `CoordinationMethod`
differing, and
every analysis claim the paper makes has an audited row.

### M6–M7 — Deferred systems

STORM and CoAgent are out of the minimum submission scope. Work on them only after the
confirmatory vertical slice is frozen. If included, document fidelity and do not let
their implementation delay the core run.

### M8 — Centralized references

- [x] implement CentralGreedy over the same allocation object;
- [x] implement ILP with status, objective, best bound, gap and runtime;
- [x] prohibit a bare float as solver output;
- [x] test ILP against exhaustive enumeration on tiny instances.

Exit: exact/timeout/bounded results cannot be confused downstream.

### M9 — Result rendering pipeline

The pipeline is implemented as one-shot run/evaluation plus a one-command regeneration
step. It precedes confirmatory execution rather than following it.

- [x] `artifact/scripts/run_slice.py`: canonical JSONL to
  `artifact/results/episode_level/*.csv`,
  one row per episode, primary outcome computed by the common evaluator;
- [x] `artifact/scripts/analyze.py`: episode rows to `artifact/results/statistics/*`,
  implementing the estimands, correction family and decision rule frozen in §6.5;
- [x] `artifact/scripts/render_figures.py`: deterministic scientific figures for §9
  artifact, consuming only `artifact/results/`, drawn to the single-column measure;
- [x] table fragments written to `manuscript/generated/` from the statistics JSON;
- [x] `artifact/scripts/reproduce_results.py` regenerates statistics, tables and figures;
  a builder-smoke run exercises it end to end while remaining non-confirmatory.

Exit: `run_slice.py` derives episode CSVs from canonical traces, then one
`reproduce_results.py` command regenerates statistics, tables and figures with no manual
copying or CSV merge.

### M10 — Manuscript source

The repository contains no `.tex` or `.bib` file anywhere, `docs/archive/` included; the
proposal exists only as PDF. §4's restructure therefore has no starting artifact, and
writing cannot be a three-day task at the end of the sprint.

- [ ] the FSE 2027 template, page limit and reference/appendix counting rules confirmed
  against the official CFP and recorded in §4.2;
- [ ] `manuscript/main.tex` in anonymous ACM single-column `acmsmall` form, carrying the
  §4.2 section skeleton and page budget;
- [ ] `manuscript/references.bib` reconstructed, every entry verified against the actual
  source; unverifiable citations are removed, not weakened;
- [ ] terminology glossary fixing one name per concept across paper, plan and code;
- [ ] §1-§5 drafted from the proposal text **in parallel with implementation, starting
  2026-09-13**; none of these sections depends on a result;
- [ ] the proposal's §5 pre-registered design and §6 design-sensitivity analysis deleted
  wholesale, Table 1 included. They are not edited into the new §6-§7;
- [ ] §2 rewritten so the reduced comparator set is defended rather than merely smaller:
  state why mechanism ablations answer the research questions that reimplementations of
  CoAgent, HiveMind and CONCUR would not;
- [ ] a motivation paragraph that survives the narrowed scope, answering why a
  allocation result with no agent in the loop matters to FSE, given the proposal's own
  observation that cross-agent co-active pairs are a small fraction of activity today.

Exit: the paper compiles, fits the budget, and every non-result section is written
before the confirmatory run starts. Result areas are **schema-only generated tables**:
the real macros rendered from empty evaluator output, showing structure and zero rows.
No invented number, no illustrative value and no placeholder figure may exist in the
source at any time, per the primary constraint of this plan.

### M11 — Freeze and execute

- [ ] freeze dataset snapshots, workload manifests and checksums;
- [ ] freeze `parameters.yaml` per §3.4 and the statistical protocol per §6.5;
- [ ] freeze method configs;
- [ ] run a small multi-repository pilot and set repetitions from its variance check;
- [ ] resolve failures before confirmatory execution;
- [ ] execute confirmatory cells without changing hypotheses;
- [ ] render every reported value from evaluator output.

### Frozen work: out of scope for this submission

The following exists in the repository, is not on the path to a confirmatory result, and
is frozen as of 2026-09-13. No further work goes into it before submission; each item is
documented as future work and excluded from the artifact's claimed scope so that
reviewers do not read it as part of the evaluated system.

| Path or item | Disposition |
|---|---|
| `artifact/pact_artifact/data/mergebench_v2/**` | frozen; Merge-Bench replay arm deferred (`DATA.md`: official-case-to-provenance bridge unresolved) |
| `artifact/pact_artifact/pilot/**`, `artifact/pact_artifact/pact/cli/pilot.py` | frozen; real-agent P0 feasibility, exploratory only, never evidence |
| `artifact/pact_artifact/pact/workspace/git_worktree.py` | frozen; isolation diagnostic (M3), not a confirmatory comparator |
| `artifact/pact_artifact/pact/agents/**`, `artifact/pact_artifact/pact/resources/ci.py` | frozen; real-agent execution path |
| `artifact/pact_artifact/pact/evaluation/metrics.py` | frozen; it computes verified throughput, P95 and wasted CI minutes, all forbidden by §6.4 for the confirmatory experiment. It is not the common evaluator and must not be imported by one |
| `coordinators/baselines/{storm,coagent}` | frozen; empty placeholders, deleted or documented as unimplemented |
| `N=64` cells, predicted-conflict mode, tail-latency outcomes | out of scope |

Reversing any line of this table is a scope decision, not an implementation detail.

## 9. Required manuscript artifacts

Minimum main-paper artifacts:

1. overview figure: repository data to demands and placement space, then to prices,
   local decisions and a settled allocation;
2. assumptions/guarantees table separating theorem, implementation and empirical
   scope;
3. workload table with repositories, task counts, density distribution, the
   distribution of candidate-set size and the routable conflict share per episode
   (§3.1.1);
4. primary outcome table for the six methods;
5. plot of social cost and normalized pair exposure versus continuous density;
6. optimality-gap plot for PACT, greedy and ILP-solvable instances;
7. ablation table for the two prices and update dynamics;
8. scaling plot with decisions, activations and convergence rate. Wall-clock runtime is
   not a modeled outcome and is not inserted into deterministic canonical traces;
   solver runtime remains a separate ILP diagnostic.

Every number in these artifacts must trace to:

```text
artifact/runs/**/events.jsonl
  -> artifact/results/episode_level/*
  -> artifact/results/statistics/*
  -> manuscript/generated/* or manuscript/figures/generated/*
```

## 10. Submission sprint

Two lanes run in parallel from day one. The single-lane schedule of the previous
revision — implementation first, writing on 09-29 — is not executable: no LaTeX source
exists and no trace-driven runner exists, so serializing them guarantees a missed
deadline. Lane B does not wait for Lane A.

### Lane A — implementation

| Dates | Work |
|---|---|
| 09-13 to 09-14 | Decision D1 closed (bundle model). Freeze §3.4 parameters and §6.5 protocol. Fix the environment gate so `make test` passes |
| 09-15 to 09-16 | Versioned manifest and event schemas; JSONL sink for activation events; common evaluator computing modeled social cost from a trace |
| 09-17 to 09-19 | Five comparators behind one `CoordinationMethod`: IndependentChoice, FixedOrderGreedy, ConflictAwareGreedy, CentralGreedy, ILP with status, bound, gap and runtime. The ILP objective uses the §3.2 convention and is checked against exhaustive enumeration on tiny instances |
| 09-20 to 09-21 | M9 rendering pipeline end to end on synthetic traces; the three missing theory gates of §3.3 |
| 09-22 to 09-23 | Pilot on at least five repositories; variance check; freeze repetitions; freeze the analysis script |
| 09-24 | **Go/no-go gate** |
| 09-25 to 09-27 | Confirmatory run over the frozen grid |
| 09-28 | Final statistics, tables, figures; clean-room reproduction |

### Lane B — manuscript

| Dates | Work |
|---|---|
| 09-13 to 09-15 | `main.tex`, `references.bib`, glossary, §4.2 skeleton; delete the proposal's §5-§6 and Table 1 |
| 09-16 to 09-20 | Draft §1 Introduction, §2 Related Work with the comparator-scope defense, §3 Problem Formulation |
| 09-21 to 09-24 | Draft §4 PACT and §5 Analysis; verify every citation against its source |
| 09-25 to 09-28 | Draft §6 Experimental Method from the frozen protocol; write §8 Threats including the D1 rationale and the `G`/`H` separation |
| 09-29 to 10-01 | Results from generated outputs; reconcile abstract, contributions and conclusion with measured findings; Data Availability and AI-use disclosures; adversarial self-review, page-limit and anonymity checks; reproduce from a clean checkout and archive checksums |

### 2026-09-24 — Go/no-go gate

Proceed with an FSE 2027 submission only if:

- all confirmatory methods run through one harness;
- raw JSONL, common evaluation and generated tables form a complete chain;
- no projected result remains anywhere in the source;
- the principal theorem property tests pass, including the three added in §3.3;
- a clean environment reproduces the pilot;
- Lane B has §1-§5 drafted.

If any condition fails, do not compensate with stronger wording. Consider **Fallback
F1**: drop the repository-derived workload and run the same six methods, the same
evaluator and the same analysis on **synthetic instances only**, with demands, candidate
placement spaces and interaction graphs generated under the frozen parameters of §3.4.
F1 needs no repository data, no delay calibration and no benchmark freeze.

F1 is not a free pass to submit anyway. It preserves the theory and mechanism-validation
claims but materially weakens empirical relevance: it removes the software-engineering
grounding, the construct-validity argument that the modeled costs correspond to real
repository contention, and the empirical contribution itself — four of the dimensions an
FSE committee weighs. An FSE submission under F1 proceeds **only if the theory
contribution is independently strong enough to carry the paper**, which means the
characterization and necessity results stand on their own and the mechanism study is
genuinely informative about them. That judgement is made explicitly on 09-24 and written
down; if it is negative, the work moves to a later venue or a venue where a theory
contribution with synthetic validation is in scope. Do not treat F1 as the automatic
path to submitting on 10-02.

If F1 is also unreachable, reduce claims and submit to a later venue rather than
submitting a design as a result.

## 11. Risk register and responses

| Risk | Trigger | Response |
|---|---|---|
| Schedule infeasible | any Lane A row slips more than one day | cut the repository arm to F1 immediately; do not compress Lane B |
| Candidate space degenerate | few tasks admit a second valid placement, or routable conflict share is near zero | the repository arm cannot distinguish methods; take F1 under its own bar (§10) rather than relaxing the `pi_i(a) = D_i` invariant |
| Equivalence invariant relaxed under pressure | a candidate adds, drops or substitutes a repository resource or required test | reject the manifest; this is the assumption the whole reduction rests on, and weakening it returns the paper to the proposal's untested progress-invariance claim |
| Temporal semantics creep back | a comparator, metric or sentence implies queueing, waves or elapsed time | rename or remove it; adding a time axis reopens D1 and is out of scope |
| Pair-convention drift | evaluator, ILP and `system_cost` disagree by a factor of two | caught by the §3.3 convention test; treat as a correctness bug and re-run affected cells |
| Resource double-counting | nested classes both charged | apply the §6.3 ontology rule; exclude the nested class and record the exclusion |
| D1 silently reopened | `(slot, lane)` framing reappears in plan, paper or code | treat as a scope change requiring a written decision; the deadline does not permit re-deriving the theory |
| Delay/`gamma` unjustified | reviewer challenges the parameter values | parameters are declared, pre-registered and swept per §3.4; never described as calibrated |
| Workload/interaction circularity | `G` and `H` share their only evidence | apply §6.1's ordered response; weaken the density factor before weakening the threat statement |
| No manuscript source | `main.tex` absent after 09-15 | stop Lane A for one day; a paper with no source cannot be submitted whatever the results |
| Interaction graph incomplete | only co-change/footprint evidence is validated | narrow the graph definition; do not claim import/call/coverage evidence |
| PACT weak versus greedy | confirmatory effect is small or negative | report boundary conditions; retain theory contribution; do not tune on test cells |
| ILP timeout | solver lacks optimal status | report best bound/gap or omit exact-optimum claim for that instance |
| CAS path unexercised | concurrency stress suite emits no abort/retry events | fix the stress driver or state that CAS safety is property-tested only; do not alter the serial confirmatory event order or turn wall-clock contention into an outcome |
| Too few observations for tails | sparse repetitions | remove P95/tail claims rather than extrapolate |
| Real-agent pilot fails | patch bridge or evaluator semantics invalid | omit the pilot from evidence; retain trace-driven scope |
| Page pressure | main text exceeds 18 pages | remove secondary extensions/baselines before proof intuition or threats |
| Citation uncertainty | source or claimed result cannot be verified | remove or weaken the statement before submission |

## 12. Claim-to-evidence ledger

Maintain a submission-time ledger with one row per abstract/contribution claim:

| Claim class | Required evidence | Owner output |
|---|---|---|
| Exact potential alignment | proof plus exhaustive/property tests | theory section + test log |
| Local information boundary | code path and measured read-set size | activation JSONL fields |
| Convergence behavior | termination status and activation count | common evaluator |
| Lower modeled cost | paired episode outcomes and uncertainty | statistics output |
| Near-optimal allocation | valid ILP optimum/bound and gap | solver/evaluator output |
| Reproducibility | clean-run command, versions and checksums | artifact run log |

No claim enters the abstract unless its ledger row is complete.

## 13. Definition of done

The submission is ready only when all of the following hold:

- plan, manuscript and code use the Decision D1 object consistently: `(slot, lane)` is
  never the active model, appearing only where this plan records it as rejected;
- the D1 closure conditions of §3.1.1 are all met, and the candidate-construction report
  is attached to the manifest;
- no comparator name and no outcome implies a schedule, a queue or elapsed time;
- the `2 gamma` pair convention of §3.2 is identical in proofs, evaluator, ILP objective
  and manuscript;
- `docs/PLAN.md`, experiment protocol and implementation describe the same model, and
  `docs/02_EXPERIMENT_PLAN.md` no longer contradicts §6.4-§6.5;
- manuscript terminology consistently reflects trace-driven allocation;
- `artifact/configs/parameters.yaml` is frozen and referenced by checksum from every
  manifest; no reported value depends on an unfrozen parameter;
- no wall-clock quantity — throughput per hour, latency percentile, makespan, wasted CI
  minutes — appears as a confirmatory outcome;
- the frozen-scope table of §8 is accurate: nothing listed there is presented as part of
  the evaluated system;
- all methods consume identical frozen manifests and use identical budgets;
- changing a method changes only its `CoordinationMethod` implementation/configuration;
- pure game tests and integration tests pass;
- every run emits versioned canonical JSONL;
- every headline value is computed by the common evaluator;
- generated tables and figures contain no hand-entered measurements;
- solver statuses, failures and exclusions remain auditable;
- a clean checkout reproduces the main table or a documented reduced reproduction;
- `make test` and `git diff --check` pass before commit;
- no placeholder, projected or externally transposed value is presented as a result;
- the paper includes limitations, Data Availability and required AI-use disclosure.
