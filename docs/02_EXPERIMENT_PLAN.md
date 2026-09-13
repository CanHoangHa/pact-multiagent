# PACT Experiment Plan

> **Scope amendment, 2026-09-13:** `docs/PLAN.md` is canonical for the FSE 2027
> submission. It replaces absolute LOW/MEDIUM/HIGH overlap strata with continuous,
> workload-size-conditioned interaction density and limits the confirmatory comparator
> set. Paths for code, configs, data, runs and results are now rooted at `artifact/`;
> figure outputs are rooted at `manuscript/figures/`. This document must be reconciled
> and frozen before the first confirmatory run. Until then, do not implement method
> semantics, outcomes or schemas from the superseded sections below; use `docs/PLAN.md`
> and the amended milestone list in `docs/03_IMPLEMENTATION_BLUEPRINT.md` §26.

> Purpose: executable experimental protocol for comparing PACT against six minimum baselines
> This document should be frozen before the full benchmark run.

## 1. Experimental methods

Main methods:

```text
B1 NoCoord
B2 FIFO
B3 Conflict-Predict + Serialize
B4 Git Worktree + Merge
B5 STORM
B6 CoAgent / MTPO
Ours PACT
```

Small-scale reference:

```text
Central ILP oracle
```

Do not count Central ILP as one of the six statistical baseline comparisons.

---

# 2. Experimental objectives

## RQ1 — Effectiveness

Does PACT improve the rate at which **correctly verified software tasks** are completed under multi-agent contention?

Primary metric:

$$
\mathrm{VerifiedThroughput}
=
\frac{\#\text{tasks passing final verification}}
     {\text{episode wall-clock time}}.
$$

## RQ2 — Contention

Does PACT reduce harmful contention?

Metrics:

- conflict events per 100 tasks;
- stale-write / invalidation events where applicable;
- wasted CI minutes;
- duplicated tool calls;
- retry / rollback / re-plan count.

## RQ3 — Latency and scaling

How does PACT behave as concurrency increases?

Metrics:

- mean task completion time;
- P50 / P95 completion time;
- verified throughput;
- resource utilization.

Primary scaling variable:

```text
number of agents N
```

## RQ4 — Efficiency versus optimum

How close is PACT to the centralized optimum on tractable instances?

$$
\frac{Cost(PACT)}
     {Cost(ILP^*)}.
$$

## RQ5 — Robustness to overlap and resource scarcity

How does the advantage change under:

- low / medium / high task overlap;
- low / normal / high CI capacity;
- optional interaction-graph noise for PACT robustness analysis.

---

# 3. Core fairness constraints

For a paired episode, all methods must receive the same:

```text
repository
base commit
task set
task-to-agent mapping
agent count
random seed
LLM
prompt
tools
environment
time budget
token budget
CI capacity
final verifier
```

The experiment manifest is immutable after the main run starts.

Baseline code is not allowed to choose easier tasks.

PACT is not allowed a larger token, step or retry budget.

---

# 4. Experimental unit: Episode

An **episode** is one concurrent multi-agent execution on a fixed repository snapshot.

Example:

```yaml
episode_id: django_0042
repository: django/django
base_commit: abcdef123
agent_count: 8
overlap_level: high
ci_capacity: 4
seed: 42

tasks:
  - agent_id: 0
    task_id: task_001
  - agent_id: 1
    task_id: task_002
  - agent_id: 2
    task_id: task_003
```

All methods run the exact same episode.

This enables paired statistics.

---

# 5. Dataset and episode construction

The current PACT plan discusses using software-engineering datasets such as SWE-smith / Merge-Bench-derived tasks and CI-history data for calibration.

The concrete dataset release must be pinned before main experiments.

## 5.1 Repository selection

Prefer repositories that:

- build reliably in a container;
- have deterministic test commands;
- contain enough candidate tasks to form concurrent episodes;
- allow multiple overlap levels;
- have permissive/public research usage compatible with the artifact.

Record:

```text
dataset release
repository URL
base commit
license
container image
test command
```

## 5.2 Episode overlap levels

Define overlap mechanically before looking at results.

Example:

### Low

- disjoint primary files;
- low dependency overlap;
- low shared-test overlap.

### Medium

- some shared modules or tests;
- limited expected write overlap.

### High

- same or adjacent modules;
- shared tests/CI resources;
- significant dependency or file overlap.

Do not manually label difficult cases after observing baseline outcomes.

## 5.3 Immutable manifests

Generate manifests once:

```text
data/manifests/
├── pilot/
├── main/
├── scaling/
└── overlap_sweep/
```

Every run stores the manifest hash.

---

# 6. Model and agent protocol

Use a common coding-agent implementation for the controlled comparison.

Freeze:

```yaml
model:
  provider: ...
  model_id: ...
  temperature: 0.0
  max_output_tokens: ...
  timeout_seconds: ...

agent:
  max_steps: ...
  max_tool_calls: ...
  max_replans: ...
```

Save provider response metadata where possible.

If the provider model can change behind an alias, record:

- requested model name;
- returned model/version field;
- run date;
- request settings.

For expensive models, use a cheaper pilot model only for infrastructure debugging. Do not mix pilot results into the paper.

---

# 7. Common environment

Every repository must run in a reproducible environment.

Recommended:

```text
Docker image per repository or benchmark family
```

Record:

- OS;
- Python/Node/Java/etc. version;
- build tool;
- dependency lock;
- CPU/RAM limit;
- network policy;
- test timeout.

Do not let one baseline access external network resources while another cannot.

---

# 8. Pilot phase

The pilot is for debugging, not claims.

Recommended pilot:

```text
5-10 repositories
20-50 episodes
N in {4, 8}
medium/high overlap
1-2 seeds
```

Questions the pilot must answer:

- Are tasks executable?
- Are final tests reliable?
- Do multiple agents actually contend?
- Are event logs complete?
- Do STORM stale-write events occur?
- Does CoAgent invalidation/repair occur?
- Does Worktree actually encounter integration pressure?
- Does PACT activate both congestion and conflict prices?
- Is the timeout realistic?
- What is the per-episode token and wall-clock cost?

Pilot results can be discarded after fixing infrastructure.

---

# 9. Full experiment design

A practical staged design is better than an enormous full factorial.

## 9.1 Primary operating point

Choose one representative condition before the main run.

Example:

```text
N = 16 or 32
overlap = medium/high
CI capacity = 1.0x
```

Run:

```text
all six baselines + PACT
all primary repositories
all primary seeds
```

This produces the headline table.

## 9.2 Scaling sweep

Recommended:

```text
N in {4, 8, 16, 32}
```

If 64-agent runs are too expensive, make them optional.

Keep overlap and CI capacity fixed at the primary point.

## 9.3 Overlap sweep

```text
overlap in {low, medium, high}
```

Keep N and capacity fixed.

## 9.4 Capacity sweep

```text
CI capacity in {0.5x, 1.0x, 2.0x}
```

This directly tests congestion management.

## 9.5 Seeds

Use paired seeds.

Minimum recommendation:

```text
6 seeds
```

For P95-sensitive comparisons or unstable LLM outputs:

```text
>= 10-12 seeds
```

Do not add seeds selectively only when a result is unfavorable.

---

# 10. Execution protocol

For every `(episode, method, seed)`:

1. restore exact repository base state;
2. start resource accounting;
3. create method-specific workspace state;
4. start event logger;
5. start agents;
6. coordinator controls admissions/reads/writes/resources;
7. enforce common time/token budgets;
8. await completion or timeout;
9. integrate state if required;
10. run final verification;
11. save raw logs;
12. save method-specific diagnostics;
13. tear down environment;
14. mark outcome as success/failure/timeout/crash.

Failures are data.

Never silently rerun a failed baseline until it succeeds.

If an infrastructure failure unrelated to the method is retried, record both attempts and a machine-readable retry reason.

---

# 11. Raw logging

The canonical raw artifact is event-level JSONL.

Minimum common schema:

```json
{
  "timestamp": 0.0,
  "run_id": "...",
  "episode_id": "...",
  "method": "pact",
  "seed": 42,
  "agent_id": 3,
  "task_id": "...",
  "event_type": "...",
  "resource_type": "file|ci|agent|git|tool",
  "resource": "...",
  "duration_ms": 0,
  "metadata": {}
}
```

Core events:

```text
episode_started
agent_ready
agent_admitted
agent_blocked
tool_started
tool_finished
file_read
file_write_requested
file_write_committed
conflict_detected
stale_write_rejected
invalidation_notification
repair_started
repair_finished
ci_requested
ci_started
ci_finished
merge_started
merge_conflict
merge_finished
agent_finished
verification_started
verification_finished
episode_finished
```

Method-specific events may add metadata but must not replace common events.

---

# 12. Episode-level output

The evaluator derives one row per method/episode:

```csv
episode_id,
method,
seed,
repository,
n_agents,
overlap,
ci_capacity,
tasks_total,
tasks_verified,
success_rate,
episode_wall_seconds,
verified_throughput,
mean_task_latency,
p95_task_latency,
conflicts,
stale_rejections,
repairs,
merge_conflicts,
duplicate_tool_calls,
wasted_ci_minutes,
input_tokens,
output_tokens,
cost_usd,
timeout,
crash
```

Raw method code must not write its own headline metrics.

---

# 13. Metrics

## 13.1 Primary metric

### Verified Throughput

$$
VT =
\frac{V}{T}
$$

where:

- \(V\) = tasks passing final verification;
- \(T\) = episode wall-clock time.

Use a consistent unit such as verified tasks/hour.

## 13.2 Correctness

### Task Success Rate

$$
SR=\frac{V}{N_{tasks}}.
$$

Also record all-tasks episode success if useful.

## 13.3 Latency

- mean;
- P50;
- P95.

P95 needs enough repeated observations.

## 13.4 Conflict metrics

Normalize where useful:

$$

100\cdot
\frac{\#\text{conflicts}}
     {\#\text{tasks}}.
$$

Because methods define conflicts differently, also maintain a common environment-level conflict definition where possible.

## 13.5 Wasted CI

Examples:

- tests whose resulting code state is discarded;
- repeated tests caused by a retry/rollback;
- CI time spent on an invalidated version.

Document the exact formula.

## 13.6 Duplicated tool calls

Define duplicate operation before the run.

Possible definition:

same normalized tool signature over equivalent resource state within an episode.

Avoid vague post-hoc interpretation.

## 13.7 Utilization

For resource \(r\):

$$
U_r=
\frac{\int active_r(t)\,dt}
     {capacity_r \cdot T}.
$$

Report CI utilization at minimum.

## 13.8 Cost

Record:

- input tokens;
- output tokens;
- LLM dollar cost if applicable;
- CPU/GPU time if useful.

Do not claim a throughput win without showing whether it required much higher inference cost.

---

# 14. Baseline-specific diagnostics

## NoCoord

- coordinator wait time;
- environment conflicts.

## FIFO

- queue length;
- wait time;
- admission order.

## Conflict Serialize

- predicted probability;
- prediction threshold;
- serialized pairs;
- predictor precision/recall/F1/AUPRC;
- false serialization / missed conflict.

## Worktree

- worktree count;
- merge conflicts;
- merge time;
- failed integration;
- merge repair attempts.

## STORM

- accepted writes;
- stale-write rejections;
- snapshot size;
- direct versus dependency staleness;
- retry/re-plan count.

## CoAgent

- invalidations;
- notifications;
- semantic judgments;
- repairs;
- inverse operations;
- quiescence/order diagnostics.

## PACT

- resource load;
- congestion price;
- conflict price;
- allocation decision;
- potential;
- move delta;
- convergence steps.

---

# 15. Statistical analysis

Because every method runs the same episode manifests, use paired analysis.

## 15.1 PACT versus six baselines

The primary family is:

```text
PACT vs NoCoord
PACT vs FIFO
PACT vs Conflict-Serialize
PACT vs Worktree
PACT vs STORM
PACT vs CoAgent
```

Do **not** correct over all pairwise combinations unless the paper asks all-pairs questions.

Use Holm correction over the six primary contrasts.

## 15.2 Continuous outcomes

Candidates:

- paired bootstrap confidence interval;
- mixed-effects regression with repository random intercept.

Example conceptual model:

$$
y_
==

\beta_0
+\beta_m Method_m
+u_{repo(e)}
+\epsilon.
$$

## 15.3 Binary outcomes

For paired task/episode success:

- McNemar where the pairing assumptions fit.

## 15.4 Effect sizes

Report effect size and CI, not p-value alone.

Examples:

- absolute verified-throughput difference;
- relative throughput improvement;
- odds ratio for binary success;
- standardized paired difference where useful.

## 15.5 Bootstrap unit

Do not bootstrap individual low-level events.

Prefer repository-level or episode-level resampling according to dependency structure.

Repository-level resampling is safer when multiple episodes come from one repository.

---

# 16. ILP / PoA experiment

Run only where exact optimization is tractable.

For each eligible episode:

```text
PACT cost
baseline costs
ILP optimum
```

Compute:

$$
PoA_m=\frac{Cost_m}{Cost^*}.
$$

Store solver status.

Rows with only a feasible incumbent must not be described as exact optimum.

---

# 17. PACT ablations

Ablations are not baselines.

Recommended:

```text
PACT full
PACT - congestion price
PACT - conflict price
PACT - dependency/externality term if applicable
PACT deterministic / alternate dynamics
```

Use the same primary episodes.

Ablation goal:

> explain which mechanism produces the observed gain.

Do not overload the main baseline table with all ablations.

---

# 18. Reproducibility rules

Every run directory stores:

```text
config.yaml
manifest hash
git commit
container image digest
dependency lock hash
model configuration
environment metadata
events.jsonl
stdout/stderr
verification report
```

Use immutable run IDs.

Example:

```text
20260905T153012Z_main_pact_seed42_<gitsha>
```

The artifact should provide:

```bash
make pilot
make run-main METHOD=pact
make evaluate
make stats
make render
```

And ideally:

```bash
make reproduce-main-table
```

---

# 19. Result-generation pipeline

```text
runs/raw/*
    |
    v
common evaluator
    |
    v
results/episode_level/main.csv
    |
    +--> results/aggregated/main.csv
    |
    +--> results/statistics/pact_vs_baselines.csv
    |
    v
render scripts
    |
    +--> manuscript/generated/main_table.tex
    +--> figures/generated/scaling.pdf
    +--> figures/generated/overlap.pdf
```

Never copy experimental numbers manually into the manuscript.

---

# 20. Main experiment table recommendation

Suggested columns:

| Method | Verified Throughput ↑ | Success ↑ | P95 Latency ↓ | Conflicts/100 ↓ | Wasted CI min ↓ | Token Cost ↓ |
| ------ | ---------------------: | ---------: | -------------: | ---------------: | ---------------: | ------------: |

Keep method-specific fidelity metrics in a secondary table.

---

# 21. Recommended execution order

```text
Phase 0  deterministic synthetic environment
Phase 1  NoCoord
Phase 2  FIFO
Phase 3  Worktree
Phase 4  Conflict-Serialize
Phase 5  PACT
Phase 6  STORM
Phase 7  CoAgent
Phase 8  Central ILP at small N
Phase 9  pilot
Phase 10 freeze
Phase 11 full run
Phase 12 statistics
Phase 13 paper rendering
```

Why this order:

- cheap baselines validate the harness first;
- PACT is stabilized before expensive published-system integration;
- STORM/CoAgent are not used to debug basic infrastructure;
- ILP formulation can be developed in parallel but only needs small-scale runs.

---

# 22. Freeze checklist before full run

- [ ] dataset snapshot pinned;
- [ ] repository list frozen;
- [ ] manifests generated and hashed;
- [ ] overlap definition frozen;
- [ ] primary operating point frozen;
- [ ] seed list frozen;
- [ ] model/version frozen;
- [ ] prompts frozen;
- [ ] budgets frozen;
- [ ] timeout policy frozen;
- [ ] merge-conflict policy frozen;
- [ ] STORM fidelity tests pass;
- [ ] CoAgent fidelity tests pass;
- [ ] conflict predictor frozen;
- [ ] predictor repository split validated;
- [ ] event schema frozen;
- [ ] metric definitions frozen;
- [ ] statistical tests frozen;
- [ ] all pilot infrastructure bugs resolved.

---

# 23. Honesty gate

The experiment is allowed to contradict the hypothesis.

If PACT loses to FIFO, STORM or CoAgent in a regime, report it.

If a baseline cannot be reproduced faithfully, do not invent measurements.

If a measured number differs from an earlier illustrative number in the manuscript, replace the illustrative number.

The artifact must make it possible to trace every paper number back to raw run logs.
