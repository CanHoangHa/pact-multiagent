# PACT Baseline Research

> Status: working research document for implementation and paper experiments  
> Scope: minimum six baselines for PACT, plus PACT and a Central-ILP oracle  
> Last updated: 2026-09-05

## 1. Purpose

This document defines the baseline set used to evaluate **PACT — Potential-Game Coordination of Parallel Coding Agents via Externality Pricing**.

The goal is not to maximize the number of baselines. The goal is to select a compact set that is:

1. technically feasible to implement and run;
2. comparable under a common agent and benchmark harness;
3. representative of progressively stronger coordination mechanisms;
4. defensible in a paper;
5. reproducible by an artifact evaluator.

The minimum experimental set is:

| ID | Method | Role |
|---|---|---|
| B1 | No Coordination | lower-bound / uncontrolled concurrency |
| B2 | FIFO | minimal centralized scheduling |
| B3 | Conflict-Predict + Serialize | conflict-aware selective serialization |
| B4 | Git Worktree + Merge | practical workspace isolation |
| B5 | STORM | published state-management competitor |
| B6 | CoAgent / MTPO | published LLM-aware concurrency-control competitor |
| Ours | PACT | proposed method |
| Oracle | Central ILP | small-scale optimality reference; not a deployable baseline |

The intended progression is:

```text
No control
  -> queue
  -> predict and serialize
  -> isolate and merge
  -> validate shared state
  -> semantically repair concurrent trajectories
  -> price externalities before harmful contention
```

This ordering is useful for both implementation and paper narrative.

---

## 2. Fair-comparison principle

The main paper comparison should isolate the **coordination mechanism** as much as possible.

For mechanism-controlled experiments, keep the following fixed across methods:

- benchmark task;
- repository snapshot / base commit;
- task-to-agent assignment;
- coding-agent implementation;
- LLM provider and exact model identifier;
- system prompt and task prompt;
- available tools;
- token / step / wall-clock budget;
- environment image;
- test command and final verifier;
- number of agents;
- CI capacity;
- experiment seed;
- result aggregation code.

The main variable should be the coordinator.

Conceptually:

```text
same Task + same Agent + same Environment
                 |
                 v
        replace Coordinator only
```

For a published system whose native architecture cannot be reduced to the common coordinator interface without destroying the method, run it as a **secondary system-level reproduction** and label the comparison accordingly.

---

# 3. B1 — No Coordination

## 3.1 Research question

How much contention, duplicated work and correctness loss occurs if coding agents are allowed to run concurrently without coordination?

## 3.2 Mechanism

Every ready agent is admitted immediately.

There is:

- no global queue;
- no lock;
- no state-version validation;
- no task serialization;
- no pricing;
- no conflict prediction.

Agents interact with the configured workspace and CI resources as soon as they request them.

## 3.3 Why it belongs in the paper

This is the natural lower bound for coordination quality.

PACT must show that its additional machinery provides value over naive parallelism.

A failure mode to watch for is that NoCoord can appear to have high raw throughput while producing more invalid final states. Therefore **raw completed tasks per hour must not be the headline metric**.

Use verified throughput:

$$
\mathrm{VerifiedThroughput}
=
\frac{\#\text{tasks passing final verification}}
     {\text{episode wall-clock time}}.
$$

## 3.4 Minimal implementation

```python
class NoCoordCoordinator(Coordinator):
    async def admit(self, request):
        return Admission.granted()

    async def before_read(self, ctx, path):
        return

    async def before_write(self, ctx, path, metadata):
        return WriteDecision.allow()
```

## 3.5 Validation tests

- two independent agents must both be admitted;
- two agents touching the same resource must not be deliberately serialized;
- coordinator-induced wait time must be approximately zero;
- no conflict-resolution event should be emitted by this coordinator.

## 3.6 Expected use

Main table: **yes**  
Scaling figure: **yes**  
Ablation: no  
Paper interpretation: lower-bound / uncontrolled concurrency

---

# 4. B2 — FIFO

## 4.1 Research question

Is a simple deterministic queue sufficient, or does PACT need a richer congestion/conflict-aware mechanism?

## 4.2 Mechanism

Use a global FIFO queue for ready work.

A simple version is:

```text
ready task
  -> global queue
  -> admit in arrival order
  -> release slot
  -> admit next task
```

The exact concurrency limit must be explicitly defined.

Recommended version for fair comparison:

- total active-agent capacity is held equal to the capacity visible to PACT;
- tasks are admitted by arrival timestamp;
- no conflict-aware reordering;
- no task-specific priority unless the experiment explicitly defines one.

## 4.3 Why it matters

FIFO is cheap, deterministic, understandable and difficult to accuse of being under-engineered.

If PACT cannot clearly beat FIFO under meaningful contention, the added potential-game mechanism is difficult to justify.

## 4.4 Minimal implementation

```python
class FIFOCoordinator(Coordinator):
    def __init__(self, max_active: int):
        self.max_active = max_active
        self.queue = deque()
        self.active = set()

    async def request_admission(self, agent_id):
        self.queue.append(agent_id)
        await self._try_admit()

    async def on_agent_finish(self, agent_id):
        self.active.remove(agent_id)
        await self._try_admit()
```

Use explicit tie-breaking, e.g. `(arrival_time, agent_id)`.

## 4.5 Validation tests

- later requests never overtake earlier requests;
- repeated runs with the same manifest produce the same admission order;
- no conflict information influences the order;
- resource capacity is never exceeded.

## 4.6 Expected use

Main table: **yes**  
Scaling figure: **yes**

---

# 5. B3 — Conflict-Predict + Serialize

## 5.1 Research question

If likely-conflicting agent pairs can be detected cheaply, is selective serialization enough to match or beat PACT?

This is the strongest inexpensive baseline that can be built from established software-engineering conflict-prediction ideas.

A useful literature anchor is:

- Moein Owhadi-Kareshk, Sarah Nadi, Julia Rubin. *Predicting Merge Conflicts in Collaborative Software Development*. 2019, arXiv:1907.06274.

The paper studies lightweight Git features for conflict prediction and supports the practical plausibility of pre-filtering risky concurrent work.

## 5.2 Recommended two variants

Implement both internally even if only one appears in the main table.

### B3a — Oracle-Serialize

Use benchmark-derived ground-truth interaction information.

If two tasks are known to conflict, force an ordering.

Purpose:

- gives an upper-bound for selective serialization;
- prevents a weak learned predictor from artificially making PACT look better.

### B3b — Predicted-Serialize

Predict:

$$
P(\text{conflict}_{ij} \mid x_{ij})
$$

and serialize pair \((i,j)\) when:

$$
P(\text{conflict}_{ij}) \ge \tau.
$$

Possible lightweight features:

- files touched by task specification if available;
- file-path overlap;
- directory overlap;
- historical co-change frequency;
- dependency / import overlap;
- shared test coverage;
- shared symbols or modules;
- task-text embedding similarity, if this is frozen before evaluation;
- historical merge-conflict features.

Do not use information that would be unavailable online at scheduling time.

## 5.3 Critical anti-leakage rule

Train/test split must be at **repository level**, not random task level.

```text
training repositories
        !=
evaluation repositories
```

Otherwise repository-specific patterns can leak into evaluation.

## 5.4 Predictor evaluation

Report predictor quality separately:

- precision;
- recall;
- F1;
- AUPRC;
- false-serialization rate;
- missed-conflict rate.

This matters because scheduler results are conditional on predictor competence.

## 5.5 Serialization graph

For each episode construct a conflict graph:

$$
G_c=(V,E_c)
$$

where each vertex is an agent/task and an edge indicates predicted conflict.

A simple implementation may orient conflicting edges using deterministic priority:

```text
higher priority -> lower priority
tie -> lower agent_id first
```

Check for cycles. If the orientation can create cycles, break them deterministically or produce ordered connected components.

## 5.6 Minimal coordinator behavior

```python
class ConflictSerializeCoordinator(Coordinator):
    async def can_run(self, task):
        for active in self.active_tasks:
            if self.conflict_model.predict(task, active) >= self.threshold:
                return False
        return True
```

A stronger version precomputes the serialization DAG from the episode manifest.

## 5.7 Validation tests

- known-conflicting tasks are serialized in Oracle mode;
- known-independent tasks can overlap;
- predictor is loaded from a frozen artifact;
- no training occurs during benchmark evaluation;
- evaluation-repository IDs are absent from training;
- decisions and predictor probabilities are logged.

## 5.8 Expected use

Main table: **yes**  
Predictor-quality table: appendix or secondary table  
Oracle-Serialize: appendix or diagnostic unless space allows

---

# 6. B4 — Git Worktree + Merge

## 6.1 Research question

How much can standard software-engineering isolation solve without explicit state-aware concurrency control or externality pricing?

## 6.2 Literature reference

A useful implementation and experimental reference is:

- Jiayi Geng, Graham Neubig. *Effective Strategies for Asynchronous Software Engineering Agents*. 2026, arXiv:2603.21489.

The paper introduces **CAID — Centralized Asynchronous Isolated Delegation** and uses isolated Git worktrees, asynchronous engineer agents, structured integration and executable verification.

Official repository reported by the authors:

- `JiayiGeng/CAID`

For PACT, **CAID itself is not counted as a seventh baseline**. Instead, its worktree/branch/merge workflow is a research reference for implementing the practical isolation baseline.

## 6.3 Mechanism

For every agent:

```text
base commit
   |
   +-- worktree-agent-1 -> branch-agent-1
   +-- worktree-agent-2 -> branch-agent-2
   +-- ...
```

Each agent edits only its worktree.

At integration time:

1. collect agent branch;
2. merge according to deterministic order;
3. detect textual merge conflicts;
4. resolve according to the baseline policy;
5. run final tests;
6. record failed merge / failed tests.

## 6.4 Important design choice

Do **not** silently combine Worktree + locking + OCC into one baseline.

Those are different mechanisms.

The minimum baseline should be:

> isolated worktree + deterministic branch merge + final verification.

Possible conflict policy:

- fail the episode on unresolved merge conflict; or
- invoke the same bounded merge-repair agent for every method that requires merge repair.

Whichever policy is chosen must be frozen before main experiments.

## 6.5 Fairness issue

Worktree prevents live shared-file interference but may defer conflicts to final merge.

This is precisely why it is an informative comparator against STORM and PACT.

## 6.6 Logging

Log:

- worktree creation time;
- branch;
- files changed;
- commits;
- merge order;
- textual merge conflicts;
- merge-repair attempts;
- merge duration;
- post-merge test result.

## 6.7 Validation tests

- every agent has a distinct worktree;
- base commit is identical across agents;
- no agent writes to another worktree;
- merge order is deterministic;
- cleanup never deletes evidence before logs/artifacts are saved.

## 6.8 Expected use

Main table: **yes**

---

# 7. B5 — STORM

## 7.1 Paper

- Mengyang Liu, Taozhi Chen, Zhenhua Xu, Xue Jiang, Yihong Dong.  
  *Multi-agent Collaboration with State Management*. 2026, arXiv:2605.20563.

STORM stands for **STate-ORiented Management for multi-agent collaboration**.

The core problem is highly aligned with PACT: multiple agents concurrently edit a shared codebase and may operate on stale or inconsistent views.

## 7.2 Mechanism summary

A simplified conceptual flow:

```text
Agent reads file A@v10 and B@v7
          |
          v
read snapshot = {A:10, B:7}
          |
          v
agent requests write to A
          |
          v
validate expected versions
          |
      +---+---+
      |       |
    valid    stale
      |       |
    write   reject
              |
              v
       provide current state
              |
              v
        re-plan / retry
```

The key distinction from worktree isolation is that conflicts are detected at **write time in a shared workspace**, rather than being deferred to a later branch merge.

## 7.3 Reproduction strategy

Preferred order:

1. inspect and run the official STORM implementation if available;
2. understand its exact read/write mediation and metadata;
3. adapt it through a compatibility layer to the common PACT experimental harness;
4. if full integration is impossible, implement a faithful mechanism-level reproduction;
5. document deviations.

Do not claim "STORM" if important semantics have been removed. Use wording such as:

> STORM-style state validation

when necessary.

## 7.4 Core state

For every file:

```python
FileState(
    path=...,
    version=int,
    content_hash=...,
)
```

For every agent:

```python
AgentSnapshot(
    read_versions: dict[path, version],
    target_version: optional[int],
)
```

## 7.5 Pre-write validation

A baseline implementation should at minimum validate:

- expected target version;
- versions of relevant files in the agent read snapshot.

Pseudo-code:

```python
def validate_write(agent_snapshot, target):
    for path, observed_version in agent_snapshot.read_versions.items():
        if workspace.version(path) != observed_version:
            return STALE
    return VALID
```

If a narrower read-set definition is used, document it.

## 7.6 Retry budget

A stale rejection can trigger expensive LLM re-planning.

Freeze:

- maximum re-plan count;
- token budget;
- timeout;
- state/diff returned to the agent.

These must not be tuned after seeing PACT results.

## 7.7 Fidelity diagnostics

Report at least:

- stale-write rejection count;
- accepted writes;
- retry count;
- average re-plan latency;
- direct conflicts;
- dependency-staleness events;
- final task success.

## 7.8 Validation tests

Synthetic example:

```text
A reads x.py@1
B reads x.py@1
A writes -> x.py@2
B writes expecting snapshot @1
```

Expected:

```text
B write rejected
```

Also test:

```text
A reads x.py
B modifies unrelated y.py
A writes x.py
```

Expected behavior depends on the chosen snapshot semantics and must match the documented implementation.

## 7.9 Expected use

Main table: **yes**  
Published-system comparator: **yes**

---

# 8. B6 — CoAgent / MTPO

## 8.1 Paper

- Hongtao Lyu, Dingyan Zhang, Mingyu Wu, Xingda Wei, Haibo Chen.  
  *CoAgent: Concurrency Control for Multi-Agent Systems*. 2026, arXiv:2606.15376.

The protocol is **MTPO — Monotonic Trajectory Pre-Order**.

## 8.2 Why it is important

CoAgent is conceptually one of the strongest PACT competitors because it directly addresses shared-state concurrency for long-running LLM-agent trajectories.

The core idea is not simply "detect conflict and abort".

Instead:

1. fix a serialization order at launch;
2. allow speculative in-place actions;
3. expose order-consistent reads;
4. detect when another write can invalidate an agent's premise;
5. notify the affected agent;
6. let the LLM judge whether its trajectory must change;
7. repair only affected work;
8. use tool inverses / compensation where required.

This exploits a capability classical OCC does not have: semantic re-evaluation by the agent.

## 8.3 Implementation risk

This is the highest-risk baseline in the minimum set.

Important components may include:

- trajectory order;
- per-tool footprints;
- read visibility filtering;
- speculative writes;
- invalidation detection;
- notifications;
- semantic re-evaluation;
- repair;
- undo / saga-style inverses.

Do not implement a tiny lock-based approximation and label it CoAgent.

## 8.4 Recommended integration strategy

Phase 1:

- reproduce the authors' minimal contended example;
- establish exact event semantics.

Phase 2:

- implement MTPO middleware around the common tool API.

Phase 3:

- run synthetic concurrency tests.

Phase 4:

- only then run PACT benchmark episodes.

## 8.5 Suggested package structure

```text
coordinators/baselines/coagent/
├── coordinator.py
├── mtpo.py
├── trajectory.py
├── visibility.py
├── footprints.py
├── invalidation.py
├── notification.py
├── repair.py
└── inverse.py
```

## 8.6 Fidelity metrics

In addition to PACT-common metrics, log:

- notifications per episode;
- invalidated reads/premises;
- semantic re-evaluation outcomes;
- repair operations;
- undo operations;
- convergence / quiescence;
- order-consistency violations;
- final serializability diagnostic if implementable.

## 8.7 Validation tests

At minimum:

1. launch order is deterministic;
2. earlier/later visibility rules are respected;
3. a conflicting write emits the expected invalidation event;
4. unaffected agents are not unnecessarily restarted;
5. inverse actions restore expected state in tool-level tests;
6. the final quiescent state satisfies the implemented order check.

## 8.8 Expected use

Main table: **yes, if reproduction passes fidelity gates**

If not, do not fabricate a row. Report it as attempted but excluded, and keep a simpler classical OCC diagnostic in the appendix if useful.

---

# 9. PACT — Proposed Method

PACT is not a baseline.

The implementation must remain modular so that the experiment harness does not special-case PACT.

Recommended package:

```text
coordinators/pact/
├── coordinator.py
├── allocation.py
├── pricing.py
└── updates.py

game/
├── cost.py
├── potential.py
├── congestion_price.py
├── conflict_price.py
└── dynamics.py
```

The game-theoretic functions should be pure enough to test without running an LLM.

Important theory diagnostics:

- cost calculation;
- potential calculation;
- congestion-price calculation;
- conflict-price calculation;
- move acceptance;
- potential-change identity under the regime where the theorem applies;
- convergence diagnostics.

---

# 10. Central ILP — Oracle

The ILP is a small-scale reference, not one of the six baselines.

Purpose:

$$
\mathrm{PoA}
=
\frac{\mathrm{Cost}(\mathrm{PACT})}
     {\mathrm{Cost}(\mathrm{Optimal})}.
$$

Use an exact solver only for scales where the formulation can be solved reliably within a predeclared timeout.

For larger instances use an LP lower bound or clearly labeled approximation only if the mathematical interpretation remains valid.

Never present timeout-truncated ILP output as a proven optimum.

Log:

- solver;
- solver version;
- optimal / feasible / timeout status;
- objective;
- best bound;
- optimality gap;
- wall-clock solver time.

---

# 11. Baseline comparison matrix

| Property | NoCoord | FIFO | Conflict Serialize | Worktree | STORM | CoAgent | PACT |
|---|---:|---:|---:|---:|---:|---:|---:|
| Shared workspace | yes | yes | yes | no during execution | yes | yes | configurable |
| Explicit conflict model | no | no | yes | merge-time only | state-version based | semantic/trajectory based | interaction graph + prices |
| Prevents overlap | no | global | selective | no live-state overlap | only stale writes | not necessarily | economically discourages harmful allocation |
| Re-plans agent | no | no | no | optional at merge | after stale rejection | semantic repair | agent response to prices/allocation |
| Needs ML training | no | no | optional | no | no | no extra predictor required | no, unless optional learned components |
| Implementation effort | very low | low | medium | medium | high | very high | core research effort |
| Main-table priority | high | high | high | high | very high | very high | ours |

---

# 12. Methods intentionally excluded from the minimum main table

## 12.1 Random

Useful as a sanity check, but weak paper value once NoCoord and FIFO are present.

Recommendation: appendix only.

## 12.2 Static Partition

Cheap to implement and useful for a diagnostic about dynamic allocation.

Recommendation: appendix.

## 12.3 DRF

Dominant Resource Fairness is designed primarily for fairness across multi-resource allocations, not software conflict externalities.

Recommendation: appendix / related mechanism.

## 12.4 Learned Central Scheduler

Potentially useful, but introduces a large second research problem:

- training distribution;
- architecture;
- tuning;
- repository leakage;
- distribution shift.

Recommendation: secondary experiment only if implementation capacity remains.

## 12.5 ChatDev / MetaGPT-style workflows

These change role architecture, decomposition, prompting and communication, not only coordination.

They are poor mechanism-controlled baselines.

Recommendation: related work or system-level secondary comparison.

## 12.6 HiveMind

Useful negative comparator for API/LLM-endpoint contention, but it attacks a different layer from repository/CI contention.

Recommendation: related work / appendix negative control.

## 12.7 CONCUR serving admission control

KV-cache-pressure-driven admission control is at the inference-serving layer and may require self-hosted GPU serving telemetry.

Recommendation: related work, not main PACT baseline.

---

# 13. Additional related work to monitor

These are not required in the minimum experiment but are useful when writing Related Work.

- CAID — isolated asynchronous worktrees and branch integration.
- STORM — shared state management and write-time validation.
- CoAgent / MTPO — semantic concurrency repair for agent trajectories.
- Classical OCC / 2PL — conceptual concurrency-control references.
- Merge-conflict prediction literature — supports Conflict-Predict + Serialize.
- CRDT-based agent workspaces — useful alternative design family.
- Admission-control systems for agent serving — relevant to separating repository contention from inference contention.

---

# 14. Baseline acceptance gate

A baseline is allowed into the final result table only when:

- [ ] implementation is deterministic where expected;
- [ ] unit tests pass;
- [ ] synthetic concurrency tests pass;
- [ ] same benchmark manifests are used as PACT;
- [ ] same LLM/config/tool budget is used where applicable;
- [ ] raw event logs are complete;
- [ ] result metrics are generated by the common evaluator;
- [ ] no evaluation repository leaked into training;
- [ ] published-system fidelity checks pass;
- [ ] deviations from the source paper are documented;
- [ ] failures/timeouts are retained, not silently discarded.

A published baseline that fails the fidelity gate should be excluded or renamed as a simplified variant rather than misrepresented.

---

# 15. References

1. Owhadi-Kareshk, M., Nadi, S., Rubin, J. *Predicting Merge Conflicts in Collaborative Software Development*. arXiv:1907.06274, 2019.
2. Geng, J., Neubig, G. *Effective Strategies for Asynchronous Software Engineering Agents*. arXiv:2603.21489, 2026. Code: `JiayiGeng/CAID`.
3. Liu, M., Chen, T., Xu, Z., Jiang, X., Dong, Y. *Multi-agent Collaboration with State Management*. arXiv:2605.20563, 2026.
4. Lyu, H., Zhang, D., Wu, M., Wei, X., Chen, H. *CoAgent: Concurrency Control for Multi-Agent Systems*. arXiv:2606.15376, 2026.

Before paper submission, pin exact paper versions, source-code commits and licenses in the artifact metadata.
