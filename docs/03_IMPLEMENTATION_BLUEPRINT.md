# PACT Experiment Implementation Blueprint

> **2026-09-13 FSE allocation amendment:** `docs/PLAN.md` is the canonical submission
> plan and scientific contract. The confirmatory experiment is static allocation over
> replica-indexed resources. Its code path is rooted at
> `artifact/pact_artifact/coordination/` and `artifact/pact_artifact/game/`; the
> real-agent harness under `artifact/pact_artifact/pact/` is frozen.
> Sections 10–15 below describe that deferred real-agent path and are retained only as
> historical design reference, not as implementation instructions for this submission.
> In this blueprint, logical paths beginning with `src/`, `tests/`, `configs/`,
> `data/`, `runs/`, `results/`, `scripts/`, or `docker/` are now rooted at
> `artifact/`. Logical `figures/` paths are rooted at `manuscript/figures/`.
> The milestone order in §26 remains authoritative and has been amended to the static
> allocation semantics. Where an older interface example conflicts with §26 or
> `docs/PLAN.md`, the amended milestone and plan take precedence.

> Goal: practical repository architecture and minimum implementation contracts for Codex
> Focus: one common harness, six coordinators, PACT, and an ILP oracle.

# 1. Design principle

Do not build seven independent systems.

Build:

```text
one benchmark
one coding-agent API
one tool API
one environment
one logger
one evaluator
multiple coordinator implementations
```

The central abstraction is:

```text
Task/Manifest
    |
    v
ExperimentRunner
    |
    +--> CodingAgent x N
    |
    v
Coordinator  <--- method-specific
    |
    +--> Workspace
    +--> CI/Test resource
    +--> Git
    +--> Tool runtime
    |
    v
EventLogger
    |
    v
Common Evaluator
```

---

# 2. Logical artifact layout

```text
pact/
├── README.md
├── AGENTS.md
├── pyproject.toml
├── uv.lock
├── Makefile
├── .env.example
├── .gitignore
│
├── configs/
│   ├── models/
│   │   ├── pilot.yaml
│   │   └── main.yaml
│   ├── experiments/
│   │   ├── pilot.yaml
│   │   ├── main.yaml
│   │   ├── scaling.yaml
│   │   ├── overlap.yaml
│   │   └── ablation.yaml
│   ├── methods/
│   │   ├── no_coord.yaml
│   │   ├── fifo.yaml
│   │   ├── conflict_serialize.yaml
│   │   ├── worktree.yaml
│   │   ├── storm.yaml
│   │   ├── coagent.yaml
│   │   ├── pact.yaml
│   │   └── ilp.yaml
│   └── datasets/
│       └── concurrent_swe.yaml
│
├── data/
│   ├── raw/
│   ├── processed/
│   │   ├── tasks/
│   │   ├── repositories/
│   │   ├── interaction_graphs/
│   │   └── conflict_features/
│   └── manifests/
│       ├── pilot/
│       ├── main/
│       ├── scaling/
│       └── overlap/
│
├── src/
│   └── pact/
│       ├── __init__.py
│       │
│       ├── cli/
│       │   ├── build_data.py
│       │   ├── run.py
│       │   ├── evaluate.py
│       │   └── render.py
│       │
│       ├── core/
│       │   ├── types.py
│       │   ├── task.py
│       │   ├── episode.py
│       │   ├── agent.py
│       │   ├── coordinator.py
│       │   ├── workspace.py
│       │   ├── resource.py
│       │   └── events.py
│       │
│       ├── agents/
│       │   ├── coding_agent.py
│       │   ├── model_client.py
│       │   ├── prompts/
│       │   └── tools/
│       │       ├── base.py
│       │       ├── shell.py
│       │       ├── files.py
│       │       ├── git.py
│       │       └── tests.py
│       │
│       ├── coordinators/
│       │   ├── baselines/
│       │   │   ├── no_coord/
│       │   │   │   └── coordinator.py
│       │   │   ├── fifo/
│       │   │   │   └── coordinator.py
│       │   │   ├── conflict_serialize/
│       │   │   │   └── coordinator.py
│       │   │   ├── worktree/
│       │   │   │   └── coordinator.py
│       │   │   ├── storm/
│       │   │   │   ├── coordinator.py
│       │   │   │   ├── versions.py
│       │   │   │   ├── snapshots.py
│       │   │   │   └── validation.py
│       │   │   └── coagent/
│       │   │       ├── coordinator.py
│       │   │       ├── mtpo.py
│       │   │       ├── trajectory.py
│       │   │       ├── footprints.py
│       │   │       ├── invalidation.py
│       │   │       ├── notification.py
│       │   │       ├── repair.py
│       │   │       └── inverse.py
│       │   └── pact/
│       │       ├── coordinator.py
│       │       ├── allocation.py
│       │       ├── pricing.py
│       │       └── updates.py
│       │
│       ├── game/
│       │   ├── cost.py
│       │   ├── potential.py
│       │   ├── congestion_price.py
│       │   ├── conflict_price.py
│       │   ├── interaction_graph.py
│       │   └── dynamics.py
│       │
│       ├── predictors/
│       │   └── conflict/
│       │       ├── features.py
│       │       ├── dataset.py
│       │       ├── model.py
│       │       ├── train.py
│       │       └── inference.py
│       │
│       ├── workspace/
│       │   ├── shared.py
│       │   ├── git_worktree.py
│       │   ├── versioned.py
│       │   ├── snapshots.py
│       │   └── merge.py
│       │
│       ├── resources/
│       │   ├── ci.py
│       │   ├── capacity.py
│       │   ├── test_runner.py
│       │   └── accounting.py
│       │
│       ├── datasets/
│       │   ├── loader.py
│       │   ├── manifest_builder.py
│       │   ├── overlap.py
│       │   └── graph_builder.py
│       │
│       ├── oracle/
│       │   ├── ilp.py
│       │   ├── lp_relaxation.py
│       │   └── solver.py
│       │
│       ├── runner/
│       │   ├── experiment.py
│       │   ├── episode_runner.py
│       │   ├── worker.py
│       │   └── seeds.py
│       │
│       ├── logging/
│       │   ├── schemas.py
│       │   ├── event_logger.py
│       │   └── trace_writer.py
│       │
│       └── evaluation/
│           ├── metrics.py
│           ├── aggregate.py
│           ├── bootstrap.py
│           ├── mcnemar.py
│           ├── mixed_effects.py
│           └── statistics.py
│
├── tests/
│   ├── unit/
│   ├── integration/
│   └── synthetic/
│       ├── fixtures/
│       └── scenarios/
│
├── scripts/
│   ├── build_manifests.py
│   ├── train_conflict_predictor.py
│   ├── run_pilot.sh
│   ├── run_main.sh
│   └── reproduce_main_table.sh
│
├── runs/
│   ├── raw/
│   └── failed/
│
├── results/
│   ├── episode_level/
│   ├── aggregated/
│   ├── statistics/
│   └── final/
│
├── figures/
│   ├── scripts/
│   └── generated/
│
├── manuscript/
│   └── generated/
│
├── docker/
│   ├── Dockerfile.runner
│   ├── Dockerfile.repo
│   └── compose.yaml
│
└── artifact/
    ├── README.md
    ├── reproduce.sh
    ├── checksums.txt
    └── RUNLOG.md
```

---

# 3. Core data types

Keep method-independent types small and explicit.

```python
from dataclasses import dataclass
from typing import Any

@dataclass(frozen=True)
class TaskSpec:
    task_id: str
    agent_id: int
    repository: str
    base_commit: str
    prompt: str

@dataclass(frozen=True)
class ResourceRequest:
    agent_id: int
    resource_type: str
    resource_id: str
    operation: str
    metadata: dict[str, Any]

@dataclass
class Admission:
    granted: bool
    reason: str | None = None
    retry_after_ms: int | None = None
```

Episode:

```python
@dataclass(frozen=True)
class EpisodeSpec:
    episode_id: str
    repository: str
    base_commit: str
    tasks: tuple[TaskSpec, ...]
    agent_count: int
    overlap_level: str
    ci_capacity: int
    seed: int
```

---

# 4. Coordinator interface

Do not expose internal method assumptions to the agent.

A practical starting interface:

```python
from abc import ABC, abstractmethod

class Coordinator(ABC):
    @abstractmethod
    async def on_episode_start(self, episode: EpisodeSpec) -> None:
        ...

    @abstractmethod
    async def on_agent_ready(self, agent_id: int) -> Admission:
        ...

    async def before_read(self, ctx, path: str):
        return None

    async def after_read(self, ctx, path: str, result):
        return None

    async def before_write(self, ctx, path: str, payload):
        return WriteDecision.allow()

    async def after_write(self, ctx, path: str, result):
        return None

    async def request_ci(self, ctx, job):
        return Admission.granted()

    async def on_agent_finish(self, agent_id: int, outcome):
        return None

    async def on_episode_finish(self):
        return None
```

Not all methods use every hook.

That is intentional.

---

# 5. Workspace interface

Keep workspace behavior separate from coordination.

```python
class Workspace(ABC):
    async def read_text(self, agent_id: int, path: str) -> str:
        ...

    async def write_text(
        self,
        agent_id: int,
        path: str,
        content: str
    ) -> None:
        ...

    async def snapshot(self, agent_id: int):
        ...

    async def diff(self, agent_id: int):
        ...

    async def finalize(self):
        ...
```

Implementations:

```text
SharedWorkspace
GitWorktreeWorkspace
VersionedSharedWorkspace
```

Coordinator chooses behavior; workspace executes filesystem semantics.

---

# 6. Tool middleware

Every tool call should pass through a common middleware so a coordinator can observe or mediate it.

```text
Agent
  |
  v
ToolMiddleware
  |
  +--> Coordinator hook
  |
  +--> Logger
  |
  v
Actual tool
```

Example:

```python
async def write_file(ctx, path, content):
    decision = await coordinator.before_write(ctx, path, content)

    if not decision.allowed:
        await logger.emit(...)
        return decision.to_agent_result()

    result = await workspace.write_text(ctx.agent_id, path, content)

    await coordinator.after_write(ctx, path, result)
    return result
```

This middleware is essential for STORM, CoAgent and PACT.

---

# 7. Event schema

Use JSONL for append-only raw traces.

```python
@dataclass
class Event:
    timestamp: float
    run_id: str
    episode_id: str
    method: str
    seed: int
    event_type: str
    agent_id: int | None
    task_id: str | None
    resource_type: str | None
    resource_id: str | None
    duration_ms: float | None
    metadata: dict
```

Use stable event names.

Avoid dumping huge prompts or source files into every event.

Store large artifacts separately and reference them by path/hash.

---

# 8. Run directory contract

Every run:

```text
runs/raw/<run_id>/
├── config.yaml
├── manifest.json
├── metadata.json
├── git_commit.txt
├── events.jsonl
├── agent_outcomes.jsonl
├── verification.json
├── artifacts/
└── stdout.log
```

`metadata.json` should include:

```json
{
  "method": "pact",
  "code_commit": "...",
  "model": "...",
  "container_digest": "...",
  "started_at": "...",
  "host": {
    "cpu": "...",
    "ram_gb": 0
  }
}
```

Do not put API secrets into run metadata.

---

# 9. Config examples

## 9.1 Experiment config

```yaml
experiment:
  name: main

seeds:
  - 17
  - 42
  - 101
  - 2024
  - 31415
  - 8888

agent_counts:
  - 4
  - 8
  - 16
  - 32

overlap_levels:
  - low
  - medium
  - high

ci_capacity_multipliers:
  - 0.5
  - 1.0
  - 2.0

episode:
  timeout_seconds: 3600

verification:
  timeout_seconds: 1200
```

## 9.2 PACT method config

```yaml
method:
  name: pact

pact:
  dynamics: deterministic
  epsilon: 0.01

  pricing:
    congestion: true
    conflict: true

  logging:
    log_potential: true
    log_prices: true
```

## 9.3 Conflict Serialize config

```yaml
method:
  name: conflict_serialize

conflict_predictor:
  checkpoint: artifacts/conflict_predictor/model.pkl
  threshold: 0.65
  mode: predicted
```

## 9.4 Worktree config

```yaml
method:
  name: worktree

worktree:
  merge_order: agent_id
  unresolved_conflict_policy: fail
```

---

# 10. B1 NoCoord implementation

File:

```text
src/pact/coordinators/baselines/no_coord/coordinator.py
```

Initial implementation:

```python
class NoCoordCoordinator(Coordinator):
    async def on_agent_ready(self, agent_id):
        return Admission(granted=True)
```

Keep it deliberately boring.

Definition of done:

- [ ] admits all agents;
- [ ] no deliberate serialization;
- [ ] same common tool middleware;
- [ ] synthetic conflict is observable by environment logger.

---

# 11. B2 FIFO implementation

File:

```text
src/pact/coordinators/baselines/fifo/coordinator.py
```

State:

```python
queue: deque[int]
active: set[int]
max_active: int
```

Required behavior:

- deterministic order;
- bounded active agents;
- wake queued agent when a slot is released.

Definition of done:

- [ ] deterministic unit tests;
- [ ] no starvation;
- [ ] capacity respected;
- [ ] queue wait logged.

---

# 12. B3 Conflict Serialize implementation

Package:

```text
src/pact/coordinators/baselines/conflict_serialize/
src/pact/predictors/conflict/
```

Training pipeline:

```text
raw historical pairs
    |
    v
feature extractor
    |
    v
repository split
    |
    +--> train
    +--> validation
    +--> frozen test
    |
    v
model artifact
```

Coordinator:

```python
class ConflictSerializeCoordinator(Coordinator):
    async def on_agent_ready(self, agent_id):
        task = self.tasks[agent_id]
        for other in self.active:
            p = self.predictor.predict(task, self.tasks[other])
            self.log_prediction(agent_id, other, p)
            if p >= self.threshold:
                return Admission(False, reason="predicted_conflict")
        self.active.add(agent_id)
        return Admission(True)
```

This simple online policy is acceptable initially.

A stronger second version can construct a serialization DAG for the whole episode.

Definition of done:

- [ ] repository-level split;
- [ ] frozen checkpoint;
- [ ] predictor metrics;
- [ ] per-decision probabilities logged;
- [ ] Oracle mode available for diagnostics.

---

# 13. B4 Git Worktree implementation

Workspace:

```text
src/pact/coordinators/baselines/worktree/
src/pact/workspace/git_worktree.py
```

Lifecycle:

```text
create base repo
  |
  +--> git worktree add agent-0
  +--> git worktree add agent-1
  +--> ...
```

Each worker gets:

```text
workspace_path
branch_name
base_commit
```

Finalize:

```python
async def finalize():
    for branch in deterministic_merge_order:
        merge(branch)
        if conflict:
            follow_frozen_conflict_policy()
    run_final_verification()
```

Never allow the merge policy to vary by method.

Definition of done:

- [ ] isolated directories;
- [ ] deterministic merge;
- [ ] merge conflicts logged;
- [ ] failed merges preserved;
- [ ] cleanup is safe/idempotent.

---

# 14. B5 STORM implementation

Package:

```text
src/pact/coordinators/baselines/storm/
```

State model:

```python
@dataclass
class FileVersion:
    version: int
    hash: str

@dataclass
class ReadSnapshot:
    versions: dict[str, int]
```

Read:

```python
async def after_read(ctx, path, result):
    ctx.read_snapshot[path] = version_store.version(path)
```

Write:

```python
async def before_write(ctx, path, payload):
    stale = []

    for p, observed in ctx.read_snapshot.items():
        current = version_store.version(p)
        if current != observed:
            stale.append((p, observed, current))

    if stale:
        return WriteDecision.reject(
            reason="stale_snapshot",
            metadata={"stale": stale}
        )

    return WriteDecision.allow()
```

Commit must increment version atomically with the actual write.

Important:

```text
check + write + version increment
```

must be one critical section.

Definition of done:

- [ ] versioned reads;
- [ ] atomic validation/commit;
- [ ] stale rejections;
- [ ] re-plan result sent to agent;
- [ ] retry budget enforced;
- [ ] synthetic stale-write tests pass.

Before claiming paper fidelity, compare the implementation against the current STORM paper/code and document deviations.

---

# 15. B6 CoAgent / MTPO implementation

Do not start this before the common tool middleware is stable.

## 15.1 Trajectory order

At episode launch:

```python
order = [agent_0, agent_1, ..., agent_n]
```

or the exact ordering policy defined by the reproduced method.

Store:

```python
rank[agent_id]
```

## 15.2 Tool footprint

Each reversible mutating tool should expose a footprint.

Example:

```python
ToolFootprint(
    reads={"src/auth.py"},
    writes={"src/auth.py"},
)
```

## 15.3 Inverse

For mutating tools, define an inverse or compensating action where the method requires it.

```python
class Tool:
    async def execute(...):
        ...

    async def inverse(...):
        ...
```

Do not pretend all shell commands are safely reversible.

Limit the evaluated tool surface if necessary and document it.

## 15.4 Invalidation

Maintain enough metadata to determine whether a committed operation may invalidate a premise of another active trajectory.

Emit:

```text
trajectory_invalidated
```

and notify only affected agents.

## 15.5 Semantic repair

The notification should provide a bounded structured context:

```json
{
  "invalidated_resource": "...",
  "previous_state": "...",
  "current_state": "...",
  "relevant_diff": "..."
}
```

The agent decides whether to:

```text
continue
repair
redo bounded operations
```

Definition of done:

- [ ] launch order;
- [ ] footprint metadata;
- [ ] invalidation detection;
- [ ] notification;
- [ ] repair;
- [ ] bounded inverse handling;
- [ ] synthetic order tests;
- [ ] fidelity document.

---

# 16. PACT implementation

Separate mathematical logic from orchestration.

## 16.1 Game state

```python
@dataclass
class AllocationState:
    allocation: dict[int, str]
    loads: dict[str, int]
```

## 16.2 Pure functions

Prefer signatures like:

```python
def social_cost(state, graph, delays) -> float:
    ...

def potential(state, graph, delays) -> float:
    ...

def congestion_price(resource, load, delay_fn) -> float:
    ...

def conflict_price(agent, action, state, graph) -> float:
    ...
```

These functions should not perform I/O.

## 16.3 Coordinator

PACT coordinator obtains runtime state, computes candidate actions/prices, and applies the selected move.

```text
runtime request
    |
    v
construct game state
    |
    v
calculate private + externality cost
    |
    v
choose allocation/move
    |
    v
admit / defer / route
```

## 16.4 Theory tests

Add property tests over synthetic states.

Example:

```python
def test_potential_change_matches_priced_cost_change():
    ...
```

Run over many generated states under theorem assumptions.

Do not use experimental data to validate basic algebraic implementation.

---

# 17. ILP oracle

Package:

```text
src/pact/oracle/
```

Separate:

```text
model construction
solver adapter
result parser
```

Result:

```python
@dataclass
class SolverResult:
    status: str
    objective: float | None
    best_bound: float | None
    gap: float | None
    runtime_seconds: float
```

Never return only a float.

---

# 18. CI resource model

CI contention is a first-class resource.

A simple semaphore-backed implementation:

```python
class CIResource:
    def __init__(self, capacity):
        self.sem = asyncio.Semaphore(capacity)

    async def run(self, job):
        requested_at = now()
        async with self.sem:
            started_at = now()
            result = await execute(job)
            finished_at = now()
        ...
```

Log:

```text
queue wait
execution time
code-state identifier
test result
```

To measure wasted CI, associate every CI run with a state/version that may later be discarded.

---

# 19. Common evaluator

Only the evaluator computes paper metrics.

```text
events.jsonl
verification.json
       |
       v
evaluation/metrics.py
       |
       v
episode row
```

Example API:

```python
def verified_throughput(trace) -> float:
    ...

def task_success_rate(trace) -> float:
    ...

def conflict_rate(trace) -> float:
    ...

def p95_completion_time(trace) -> float:
    ...

def wasted_ci_minutes(trace) -> float:
    ...
```

Write unit tests with hand-built traces whose metric values are known exactly.

---

# 20. CLI

Recommended commands:

```bash
python -m pact.cli.build_data \
  --config configs/datasets/concurrent_swe.yaml
```

```bash
python -m pact.cli.run \
  --experiment configs/experiments/pilot.yaml \
  --method configs/methods/fifo.yaml
```

```bash
python -m pact.cli.evaluate \
  --runs runs/raw \
  --output results/episode_level/pilot.csv
```

```bash
python -m pact.cli.render \
  --input results/final/main_table.csv
```

Makefile:

```make
pilot:
	python -m pact.cli.run \
	  --experiment configs/experiments/pilot.yaml \
	  --method configs/methods/$(METHOD).yaml

evaluate:
	python -m pact.cli.evaluate --runs runs/raw

render:
	python -m pact.cli.render
```

---

# 21. Synthetic scenarios

Create deterministic tiny repositories.

## Scenario 1 — Same file

```text
Agent A -> edits value() in x.py
Agent B -> edits value() in x.py
```

Expected:

```text
NoCoord   overlap
FIFO      serialize by queue
Worktree  edit independently, merge conflict possible
STORM     stale write rejected
CoAgent   invalidation/repair path
PACT      conflict externality price increases
```

## Scenario 2 — Disjoint files

```text
A -> a.py
B -> b.py
```

Expected:

```text
coordination should not destroy useful concurrency
```

## Scenario 3 — Shared CI only

```text
agents edit disjoint files
CI capacity = 1
```

Expected PACT:

```text
congestion price active
file-conflict price near zero / absent
```

## Scenario 4 — Dependency staleness

```text
A reads config.py
A plans write app.py
B changes config.py
A tries app.py write
```

Useful for STORM dependency-state behavior and CoAgent invalidation.

---

# 22. Test strategy

## Unit

Fast, no LLM, no Docker where possible.

Examples:

```text
FIFO ordering
price calculations
potential calculations
version validation
conflict feature extraction
merge-order selection
event serialization
metric calculations
```

## Integration

Use temporary Git repos and fake model client.

Examples:

```text
2-agent shared write
worktree create/merge
CI capacity blocking
STORM rejection/retry
CoAgent notification
```

## End-to-end pilot

Real container + real LLM on tiny task subset.

---

# 23. Fake model client

Develop the coordinator framework without spending API budget.

```python
class FakeModelClient:
    async def complete(self, request):
        return scripted_response(request)
```

Synthetic tests should not depend on nondeterministic LLM behavior.

Only final integration tests use the real provider.

---

# 24. Failure taxonomy

Do not collapse everything into `failed`.

Use:

```text
task_failure
verification_failure
merge_failure
agent_timeout
episode_timeout
model_error
tool_error
container_error
infrastructure_error
baseline_internal_error
```

Statistics should normally count method-caused failures.

Infrastructure retry policy must be separate and auditable.

---

# 25. Security and artifact hygiene

Never commit:

```text
API keys
provider tokens
private repository credentials
full secret-bearing environment dumps
```

`.gitignore` should cover:

```text
.env
runs/raw/**/secrets*
credentials*
```

Logs should redact sensitive headers and tokens.

---

# 26. Codex implementation milestones — FSE static-allocation path

## M0 — Repository and allocation contracts

- [ ] declare `artifact/pact_artifact/coordination/` as owner of allocation contracts, methods,
  runner, event schema and evaluator;
- [ ] keep `artifact/pact_artifact/game/` pure and independent of filesystem/LLM I/O;
- [ ] versioned episode-manifest and JSONL-event schemas;
- [ ] `TaskDemand`, replica topology, candidate-generation metadata and the executable
  task-indexed `pi_i(a) = D_i` equivalence validator from `docs/PLAN.md` §3.1.1;
- [ ] one clean-install test profile and a separate declared data-test profile;
- [ ] no new baseline behavior during M0.

## M1 — Deterministic allocation harness

- [ ] one `AllocationRunner` consuming immutable `CoordinationInstance` objects;
- [ ] deterministic manifest-declared activation order;
- [ ] append-only versioned JSONL event sink;
- [ ] common evaluator consuming JSONL only;
- [ ] hand-built trace fixtures with exact expected metrics.

## M2 — Cheap allocation comparators

- [ ] `IndependentChoice` with independent manifest-seeded tie resolution;
- [ ] `FixedOrderGreedy` with congestion-only incremental objective;
- [ ] unit tests;
- [ ] paired synthetic traces through the common runner and evaluator.

## M3 — Frozen isolation diagnostic

- [ ] do not extend the worktree/real-agent path before submission;
- [ ] retain it only as a documented diagnostic and future-work seam.

## M4 — Conflict-aware allocation

- [ ] `ConflictAwareGreedy` with full incremental cost;
- [ ] decisions reconstructable from manifest, graph and deterministic tie-breaking;
- [ ] predicted-conflict mode deferred.

## M5 — PACT allocation integration

- [ ] manifest-to-`CoordinationInstance` adapter;
- [ ] concrete interaction-graph lifting from `docs/PLAN.md` §3.1.1;
- [ ] PACT behind the same `CoordinationMethod` interface;
- [ ] canonical activation/commit/abort/fallback events;
- [ ] independent-oracle and property tests for every claimed theorem;
- [ ] theorem-to-implementation mapping audit.

## M6 — STORM deferred

- [ ] no implementation work before the confirmatory allocation pipeline is frozen.

## M7 — CoAgent deferred

- [ ] no implementation work before the confirmatory allocation pipeline is frozen.

## M8 — Centralized references

- [ ] `CentralGreedy` with weighted-degree task order and full incremental cost;
- [ ] ILP model using the exact common system-cost convention;
- [ ] solver metadata;
- [ ] objective, best bound, gap, status and runtime;
- [ ] exhaustive-enumeration checks on tiny instances.

## M9 — Result pipeline and pilot freeze

- [ ] all six allocation methods run on the same manifests and budgets;
- [ ] event schema stable;
- [ ] metrics stable;
- [ ] JSONL-to-evaluator-to-statistics-to-manuscript pipeline complete;
- [ ] paper protocol and parameters frozen.

## M10 — Manuscript source

- [ ] anonymous `acmsmall` source and verified bibliography;
- [ ] non-result sections drafted;
- [ ] schema-only generated result inputs, with no placeholder values.

## M11 — Confirmatory execution

- [ ] repository pilot and D1 closure report;
- [ ] frozen main run over task count, continuous density and capacity;
- [ ] statistics from the common evaluator;
- [ ] generated paper tables and figures;
- [ ] clean-checkout reproduction.

---

# 27. Definition of done for a method

A method is complete when a command such as:

```bash
make pilot METHOD=<method>
```

produces:

```text
valid raw trace
valid verification report
common episode-level metrics
method diagnostics
zero schema errors
reproducible configuration metadata
```

and all method-specific synthetic tests pass.

"Code exists" is not definition of done.

---

# 28. Suggested first Codex tasks

Give Codex small bounded tasks in this order.

### Task A

Implement:

```text
core types
event schema
JSONL logger
```

No baseline logic.

### Task B

Implement synthetic temporary-repository fixture and SharedWorkspace.

### Task C

Implement ExperimentRunner with FakeModelClient.

### Task D

Implement NoCoord and FIFO plus tests.

### Task E

Implement common metrics over synthetic traces.

Only after A-E pass should Codex start Worktree / PACT / STORM / CoAgent.

This prevents expensive architecture rewrites.

---

# 29. References for implementation fidelity

Before implementing published systems, inspect the current versions of:

- STORM — *Multi-agent Collaboration with State Management*, arXiv:2605.20563.
- CoAgent — *Concurrency Control for Multi-Agent Systems*, arXiv:2606.15376.
- CAID — *Effective Strategies for Asynchronous Software Engineering Agents*, arXiv:2603.21489; repository `JiayiGeng/CAID`.
- Conflict prediction — Owhadi-Kareshk et al., arXiv:1907.06274.

Pin exact revisions in `artifact/README.md`.

---

# 30. Final architectural rule

Keep these four responsibilities separate:

```text
Agent
    = solves the coding task

Coordinator
    = the mechanism being experimentally compared

Environment
    = files, Git, CI and shared resources

Evaluator
    = computes metrics from traces
```

If those boundaries remain clean, adding a seventh baseline later should require a new coordinator/adapter, not a new experimental framework.
