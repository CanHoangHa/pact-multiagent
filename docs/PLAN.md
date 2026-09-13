# PACT FSE 2027 Submission Plan

**Status:** canonical execution plan  
**Last updated:** 2026-09-13  
**Target:** FSE 2027 Research Track  
**Submission deadline:** 2026-10-02  
**Primary constraint:** no projected value may appear as an experimental result.

This file replaces the earlier proposal plan for the submission sprint. The original
plan is retained at `docs/archive/PLAN-legacy-20260824.md`; it is historical context,
not the active protocol.

## 1. Submission thesis

PACT is a decentralized scheduling mechanism for concurrent software-engineering
tasks with fixed, repository-derived footprints. Each task selects an execution slot
and validation lane using local delay cost plus public congestion and conflict prices.
Under the stated finite-game assumptions, those prices align unilateral decisions
with a global social-cost objective.

The submission will make three bounded claims:

1. **Theory:** the fixed-footprint scheduling game is an exact potential game under
   the stated symmetry and separability assumptions.
2. **Mechanism:** PACT implements local activation, pricing, ledger updates and
   deterministic instrumentation independently of LLM and filesystem I/O.
3. **Evidence:** on repository-derived trace workloads, PACT changes the trade-off
   among modeled system cost, conflict exposure, concurrency and makespan relative
   to a small, informative comparator set.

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
    ├── src/
    │   ├── pact/                       # common runtime/harness/evaluator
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
- `artifact/src/game/` stays pure: no network, LLM, Git or filesystem operations.
- `artifact/src/pact/` owns Agent, Coordinator, Environment and Evaluator interfaces.
- A method changes only the Coordinator; manifests, tools, budgets, environment and
  evaluator remain identical across methods.

## 3. Scientific model freeze

### 3.1 Empirical object

The confirmatory evaluation is a **trace-driven scheduling experiment**. It is not an
end-to-end coding-agent benchmark.

For each episode:

- task `i` has a fixed footprint `F_i` constructed before scheduling;
- an action is `a_i = (s_i, l_i)`, an execution slot and validation lane;
- structural exposure occurs when interacting tasks occupy the same slot;
- congestion occurs when tasks compete for bounded lane capacity;
- task content and footprint do not change across methods;
- the scheduler never chooses an alternative patch or implementation strategy.

This design replaces the earlier progress-invariance assumption. Functional progress
is held constant by construction in the scheduling experiment rather than inferred
from alternative write footprints.

### 3.2 Cost and prices

The pre-registered modeled social cost must be a sum of:

1. task-specific waiting or slot cost;
2. lane congestion cost;
3. pairwise structural-interaction cost for co-scheduled tasks.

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
- invalid configurations fail explicitly rather than returning placeholder values.

Required manuscript qualifications:

- state price of stability as a ratio only when optimum cost is positive;
- call `3 + 2 sqrt(2)` an upper bound, not proof that the worst case is unimproved;
- state log-linear learning as an idealized finite-state update process, not learning
  behavior of language-model agents;
- report per-activation implementation work as `O(K B Delta)` unless a tighter bound
  is established for the actual candidate enumeration;
- distinguish per-activation computation from convergence time, communication and
  ledger contention.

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
| 2. Background and Related Work | Coordination stage taxonomy and closest schedulers | 1.6 |
| 3. Problem Formulation | Fixed footprints, slots, lanes and social cost | 2.0 |
| 4. PACT | Prices, activation protocol, information boundary | 2.3 |
| 5. Analysis | Exact potential, convergence, PoS and qualified PoA bound | 3.0 |
| 6. Experimental Method | Trace construction, methods, metrics, statistics | 2.8 |
| 7. Results | RQ-ordered measured results only | 2.6 |
| 8. Discussion and Threats | Applicability, failure regimes, construct validity | 1.3 |
| 9. Conclusion | Bounded takeaway | 0.4 |
| **Total** | Excluding references | **17.8** |

Long proofs may move to a supplement, but the main paper must contain enough proof
intuition and definitions to evaluate soundness without the supplement.

### 4.3 Paste-ready claim language

Core thesis:

> Concurrent software-engineering tasks compete for shared code and validation
> resources. PACT coordinates their execution through local congestion and conflict
> prices that align decentralized scheduling decisions with a global objective.

Evaluation boundary:

> We conduct a trace-driven scheduling evaluation rather than an end-to-end
> evaluation of autonomous coding agents. Repository data determine fixed task
> footprints and interaction weights; the evaluated methods determine scheduling
> decisions under an otherwise identical workload.

Conclusion boundary:

> Our results support PACT as a scheduling mechanism under fixed task footprints.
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

1. a finite scheduling-game formulation for fixed software-task footprints;
2. two-price incentive alignment and its theoretical characterization;
3. a reproducible event-driven reference implementation with canonical JSONL traces;
4. a repository-derived trace evaluation against decentralized, serialization,
   centralized heuristic and optimization-based comparators.

## 5. Research questions and hypotheses

### RQ1 — Coordination effectiveness

How does PACT affect modeled system cost, conflict exposure, scheduled throughput and
makespan relative to unconstrained and serialization-based execution?

Primary hypothesis: PACT reduces modeled social cost relative to NoCoord while
retaining more concurrency than FIFO and conflict-aware serialization.

### RQ2 — Solution quality

How close is PACT to centralized greedy scheduling and the exact ILP optimum on
tractable instances?

Primary hypothesis: PACT has a bounded empirical optimality gap on instances for
which the ILP reports an optimal solution. Timeouts and lower bounds are reported
separately and never labeled exact optima.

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
- task IDs and fixed footprints;
- interaction-graph provenance and checksum;
- execution-slot and lane sets;
- capacity parameters;
- seed and activation order;
- schema and artifact versions.

Use only interaction evidence supported by the completed pipeline. The minimum
submission scope is target-file overlap plus Git co-change evidence. Import, call and
coverage edges may be added only after their extractor, normalization and validation
are complete and frozen.

### 6.2 Comparator set

Confirmatory comparators are deliberately limited to:

1. **NoCoord:** all tasks select the earliest available slot without conflict control;
2. **FIFO:** deterministic global serialization/admission;
3. **ConflictSerialize:** serialize pairs identified by the same frozen interaction
   oracle used to define workload exposure;
4. **CentralGreedy:** centralized graph-based allocation heuristic;
5. **ILP:** exact optimum for small instances with solver status, bound and gap;
6. **PACT:** proposed decentralized method.

PACT ablations answer mechanism questions and are more important than adding broad
published-system reimplementations. CoAgent, STORM, HiveMind, CONCUR, ChatDev,
MetaGPT, DRF and learned schedulers are related work or future comparisons unless a
faithful implementation passes the same contract and protocol before the freeze.

### 6.3 Factors

Minimum confirmatory grid:

- task count: `{4, 8, 16, 32}`;
- continuous interaction density: sampled across the feasible repository-conditioned
  range rather than forced into three absolute strata;
- lane capacity: `{0.5x, 1x, 2x}` relative to workload size;
- multiple deterministic seeds/activation orders;
- repository as a grouping factor.

`N=64` is an optional scaling extension, not required for the main claim. Add it only
after the full `N <= 32` pipeline is complete and reproducible.

### 6.4 Outcomes

Primary outcome:

- modeled social cost, defined and frozen before inspecting method results.

Secondary outcomes:

- makespan;
- scheduled throughput;
- structural conflict exposure per 100 scheduled tasks;
- lane utilization and queue time;
- activation count and convergence status;
- optimality gap where a valid ILP optimum/bound exists.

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

The exact model formula, contrast family, resampling unit and minimum repetitions must
be frozen in `docs/02_EXPERIMENT_PLAN.md` before the first confirmatory run.

## 7. Artifact architecture

### 7.1 Responsibility boundaries

```text
Agent       = supplies or owns a task request; not method-specific
Coordinator = selects/advises scheduling actions; the experimental treatment
Environment = executes slots, lanes, files/Git/CI when applicable
Evaluator   = derives all paper metrics from canonical traces
```

No coordinator computes headline metrics. No evaluator changes scheduling behavior.
No game function reads files, calls an LLM or mutates a ledger.

### 7.2 Integration target

The current `artifact/src/game/` engine and `artifact/src/pact/` harness must converge
through one adapter rather than remain two experimental systems:

```text
Frozen episode manifest
        |
        v
ExperimentRunner -- Coordinator interface -- PACT adapter
        |                                  |
        v                                  v
Environment                         pure game functions
        |
        v
versioned events.jsonl
        |
        v
Common Evaluator --> episode.csv --> statistics --> manuscript/generated
```

`PactMethod.run()` must not be the production concurrency path if it serializes all
activations. The runner must exercise the intended asynchronous/CAS path, and traces
must expose attempts, commits, aborts, retries and fallback decisions.

### 7.3 Canonical event requirements

Every JSONL event includes:

- `schema_version`, `run_id`, `episode_id`, `method`, `seed`;
- monotonic sequence number plus timestamp;
- `event_type`, task/agent identifier and action identifier where applicable;
- referenced resource/slot/lane;
- outcome and structured failure code;
- metadata sufficient to recompute, not merely restate, paper metrics.

Large prompts, patches and repository files are stored separately and referenced by
relative path plus checksum.

## 8. Ordered implementation milestones

Milestones follow `docs/03_IMPLEMENTATION_BLUEPRINT.md`. Existing code does not waive
an earlier milestone's acceptance criteria; audit and close them in order.

### M0 — Repository and contracts

- [x] three-root repository structure established;
- [ ] one package/import strategy documented and tested;
- [ ] versioned manifest and event schemas;
- [ ] method-neutral core dataclasses;
- [ ] deterministic event logger and fake inputs;
- [ ] no baseline behavior added as part of M0 work.

Exit: imports and schema round trips pass on a clean environment.

### M1 — Deterministic common harness

- [ ] one `ExperimentRunner` for every method;
- [ ] Environment separated from Coordinator;
- [ ] common slot/lane execution model;
- [ ] common evaluator consumes JSONL only;
- [ ] hand-built trace tests establish exact metric values.

Exit: a synthetic episode runs end to end and regenerates an episode row.

### M2 — Cheap comparators

- [ ] NoCoord semantics match the scheduling model;
- [ ] FIFO semantics and queue scope are documented;
- [ ] both use identical manifests, environment and evaluator;
- [ ] paired synthetic traces are reproducible.

Exit: no method-specific metric or hidden workload transformation exists.

### M3 — Isolation diagnostic

- [ ] retain worktree execution only as an implementation diagnostic;
- [ ] do not label it “lock + OCC” unless locks, validation and retry exist;
- [ ] log merge policy and failures explicitly.

This milestone is not required as a confirmatory trace-scheduling comparator.

### M4 — Conflict-aware comparator

- [ ] implement oracle ConflictSerialize first;
- [ ] define serialization per contested resource/pair, not accidental global throttle;
- [ ] defer predicted mode until a frozen model and repository-disjoint evaluation
  exist.

Exit: oracle decisions can be reconstructed from manifest plus graph.

### M5 — PACT integration

- [ ] map fixed-footprint `(slot, lane)` actions into pure game state;
- [ ] connect PACT through the common Coordinator interface;
- [ ] exercise real CAS/retry behavior in the production runner;
- [ ] log potential/cost identities at each committed move;
- [ ] add all theorem property tests.

Exit: PACT and comparators run the same episode with only Coordinator differing.

### M6–M7 — Deferred systems

STORM and CoAgent are out of the minimum submission scope. Work on them only after the
confirmatory vertical slice is frozen. If included, document fidelity and do not let
their implementation delay the core run.

### M8 — Centralized references

- [ ] implement CentralGreedy over the same allocation object;
- [ ] implement ILP with status, objective, best bound, gap and runtime;
- [ ] prohibit a bare float as solver output;
- [ ] test ILP against exhaustive enumeration on tiny instances.

Exit: exact/timeout/bounded results cannot be confused downstream.

### M9 — Freeze and execute

- [ ] freeze dataset snapshots, workload manifests and checksums;
- [ ] freeze method configs and statistical protocol;
- [ ] run a small multi-repository pilot;
- [ ] resolve failures before confirmatory execution;
- [ ] execute confirmatory cells without changing hypotheses;
- [ ] render every reported value from evaluator output.

## 9. Required manuscript artifacts

Minimum main-paper artifacts:

1. overview figure: repository trace to prices, local decisions and allocation;
2. assumptions/guarantees table separating theorem, implementation and empirical
   scope;
3. workload table with repositories, task counts and density distribution;
4. primary outcome table for the six methods;
5. plot of social cost/conflict exposure versus continuous density;
6. optimality-gap plot for PACT, greedy and ILP-solvable instances;
7. ablation table for the two prices and update dynamics;
8. scaling plot with runtime, activations and convergence rate.

Every number in these artifacts must trace to:

```text
artifact/runs/**/events.jsonl
  -> artifact/results/episode_level/*
  -> artifact/results/statistics/*
  -> manuscript/generated/* or manuscript/figures/generated/*
```

## 10. Submission sprint

### 2026-09-13 to 2026-09-15 — Freeze the contract

- complete repository restructure and path audit;
- approve the fixed-footprint slot/lane model;
- replace absolute overlap tiers with continuous density;
- freeze primary outcome and comparator semantics;
- create manuscript source skeleton and terminology glossary.

### 2026-09-16 to 2026-09-20 — Complete the vertical slice

- finish versioned manifest/event schemas;
- integrate the game engine with the common runner;
- implement common evaluator outcomes;
- implement NoCoord, FIFO, ConflictSerialize, CentralGreedy and ILP adapters;
- produce one fully traceable result table from synthetic and pilot workloads.

### 2026-09-21 to 2026-09-24 — Pilot and freeze

- freeze repository snapshots and episode manifests;
- run at least five repositories across the minimum grid;
- verify paired cells, failure taxonomy and solver reporting;
- freeze the statistical analysis script;
- perform a clean-room reproduction.

### 2026-09-25 — Go/no-go gate

Proceed with an FSE 2027 submission only if:

- all confirmatory methods run through one harness;
- raw JSONL, common evaluation and generated tables form a complete chain;
- no projected result remains;
- the principal theorem property tests pass;
- a clean environment reproduces the pilot.

If any condition fails, do not compensate with stronger wording. Reduce claims and
submit later, or reframe the work as an explicitly preliminary venue contribution.

### 2026-09-25 to 2026-09-28 — Confirmatory run

- execute the frozen grid;
- preserve failed cells and structured causes;
- rerun only under the frozen retry policy;
- generate final statistics, tables and figures.

### 2026-09-29 to 2026-10-01 — Paper closure

- write Results from generated outputs;
- reconcile abstract, contributions and conclusion with measured findings;
- verify citations and related-work characterizations;
- add Data Availability and AI-use disclosures;
- run adversarial self-review, page-limit and anonymity checks;
- reproduce from a clean checkout and archive checksums/run log.

## 11. Risk register and responses

| Risk | Trigger | Response |
|---|---|---|
| Interaction graph incomplete | only co-change/footprint evidence is validated | narrow the graph definition; do not claim import/call/coverage evidence |
| PACT weak versus greedy | confirmatory effect is small or negative | report boundary conditions; retain theory contribution; do not tune on test cells |
| ILP timeout | solver lacks optimal status | report best bound/gap or omit exact-optimum claim for that instance |
| CAS path unexercised | production runner remains serial | fix integration before running; serial engine is test/reference only |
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

- `docs/PLAN.md`, experiment protocol and implementation describe the same model;
- manuscript terminology consistently reflects trace-driven scheduling;
- all methods consume identical frozen manifests and use identical budgets;
- changing a method changes only its Coordinator implementation/configuration;
- pure game tests and integration tests pass;
- every run emits versioned canonical JSONL;
- every headline value is computed by the common evaluator;
- generated tables and figures contain no hand-entered measurements;
- solver statuses, failures and exclusions remain auditable;
- a clean checkout reproduces the main table or a documented reduced reproduction;
- `make test` and `git diff --check` pass before commit;
- no placeholder, projected or externally transposed value is presented as a result;
- the paper includes limitations, Data Availability and required AI-use disclosure.
