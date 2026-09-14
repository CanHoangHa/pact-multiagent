# Gate 0 handoff: locked contracts and parallel workstreams

**Status: Gate 0 closed. The shared contracts of section 2 are frozen. Fork branches
from this commit.**

All six confirmatory comparators are implemented, registered and exercised end to end on
builder-smoke manifests. The two contracts that were provisional in the previous revision
are now settled by real users rather than by intention: the decision transcript is
produced by PACT and by the whole greedy family, and the episode row carries the solver
status columns the ILP arm needs.

**Scope of this document:** what is locked, what is not, and who owns what next.
**Authority:** `docs/PLAN.md` remains canonical for the science. This file describes only
the engineering contracts a parallel team needs in order not to guess.

---

## 1. What Gate 0 established

One command takes a frozen manifest to an episode row:

```powershell
python artifact/scripts/run_slice.py --manifest artifact/results/d1_closure/manifests/<episode>.json
```

The path it exercises, end to end:

```text
EpisodeManifest (validated on load)
  + artifact/configs/parameters.yaml (checksummed)
      -> coordination.adapt()          -> CoordinationInstance   (identical for every method)
      -> coordination.AllocationRunner -> artifact/runs/**/events.jsonl  (canonical, validated)
      -> coordination.evaluate_trace() -> EpisodeRow             (recomputed, not restated)
      -> coordination.rows_to_csv()    -> artifact/results/episode_level/episode.csv
```

Gate 0 acceptance, all verified on this commit:

| Requirement | Evidence |
|---|---|
| No confirmatory logic imports the legacy `pact` harness | `coordination/` imports only `game` and the standard library; `tests/test_import_strategy.py` enforces the namespace |
| `parameters.yaml` exists with a non-null checksum | `artifact/configs/parameters.yaml`, sha256 carried in every event |
| Trace payloads validated | `coordination/trace/schema.py`, per-event-type contract |
| Raw evidence never overwritten | `AllocationRunner` raises `TraceAlreadyExists`; a test asserts the CLI contains no `unlink()` |
| Method trajectories representable | `DecisionRecord` / `MethodTranscript`, replayed by the runner |
| Evaluator recomputes headline metrics from JSONL | `coordination/evaluator.py`; cross-checks the runner's own figure and reports the discrepancy |
| One command from manifest to CSV | `artifact/scripts/run_slice.py` |
| Smoke output labelled | `evidence_class` column; manifests from the D1 builder carry `builder_smoke` |
| Tests and `git diff --check` pass | full suite green |
| Six methods behind one contract | `METHODS` holds all six; `tests/coordination/test_methods.py` runs every one through the same boundary |
| Invalid transcripts leave no trace | preflight runs before the writer opens; `TranscriptInconsistency` |
| Colliding batches run nothing | `run_slice.py` checks every planned path before the first method |

---

## 2. Locked contracts — do not change on a feature branch

Changing any of these breaks every other workstream. They change by agreement, in a
commit of their own, with the version bumped.

### 2.1 Import namespace

`artifact/` is the single import root; every module is `pact_artifact.<package>`, every
test helper `tests.<module>`. The previous root package was literally named `src`, which
an installed environment would collide on. Enforced by `tests/test_import_strategy.py`.

### 2.2 Package ownership

```text
pact_artifact/game/          pure mechanism mathematics; no I/O, no method, no metric
pact_artifact/coordination/  THE confirmatory artifact
  ├── contracts.py           CoordinationInstance / CoordinationMethod / RunBudget / result
  ├── workload/              Decision D1: demand, placements, predicate, manifest, routability
  ├── trace/                 canonical events, payload contract, deterministic writer
  ├── parameters.py          frozen parameters + delay provider + checksum
  ├── adapter.py             manifest + parameters -> CoordinationInstance (owns the h lift)
  ├── runner.py              AllocationRunner: the only writer of canonical events
  ├── evaluator.py           the only producer of episode rows
  └── methods/               one module per comparator, registered in methods/__init__.py
pact_artifact/pact/          FROZEN legacy real-agent harness; not on the confirmatory path
pact_artifact/data/          workload preparation
pact_artifact/pilot/         FROZEN (PLAN section 8, frozen-scope table)
```

A method may import `contracts`, `game` and nothing else from the harness. A method never
writes events, never computes a metric, and never reads a file. A method that has a
decision trajectory worth auditing reports it as data — see 2.3 — and the runner turns
that data into events.

`CoordinationInstance` freezes two additional pieces of method-neutral episode
structure. `activation_order` is the exact order used by FixedOrderGreedy and
deterministic PACT; `task_interactions` is the symmetric task-level `c_ij` map used by
CentralGreedy for weighted-degree ordering. Methods must not reconstruct either from
dictionary order or from an arbitrary concrete candidate.

### 2.3 Method contract

```python
class MyMethod:
    @property
    def name(self) -> str: ...
    def run(self, instance: CoordinationInstance, budget: RunBudget) -> CoordinationResult: ...
```

Register it in `coordination/methods/__init__.py::METHODS`. `run_coordination` validates
the result against the instance: every final bundle must belong to its frozen candidate
set and `decisions` must respect the budget. A method that is not in the registry cannot
produce a trace, which is deliberate.

The comparator semantics are executable contracts, not tuning choices:

* IndependentChoice resolves equal-cost placements with a task-local draw derived from
  `(manifest seed, task id)`; it never uses one shared lexicographic tie;
* sequential greedy congestion is the system increment
  `(n+1)d_r(n+1) - n d_r(n)`;
* conflict-aware and central greedy add `2 gamma c_ij`, matching the common evaluator;
* CentralGreedy orders by descending `sum_j c_ij`, then task ID.

**Decision transcript.** `CoordinationResult.transcript` is an optional tuple of
immutable `DecisionRecord` values — `ACTIVATION`, `CANDIDATE_SCORED`, `COMMITTED`,
`REJECTED`, each with the task, action, resources, optional cost, optional structured
failure code and scalar `detail`. This resolves the contradiction the earlier draft
carried: a method still writes nothing, and PACT still gets a canonical trajectory in the
trace, because the runner replays the transcript into events.

* a one-shot allocator leaves the transcript empty and produces an **outcome trace**;
* PACT fills it and produces the same outcome trace **plus** the trajectory: activation
  order, the selected candidate score at every activation, CAS aborts
  (`failure_code="cas_version_conflict"`), ticket
  fallbacks (`detail={"commit_mode": "ticket"}`);
* `validate_coordination_result` rejects a transcript whose last commit for a task
  disagrees with the final allocation, so the trace and the result cannot tell two
  different stories;
* indices must be dense and ordered, and every task must belong to the instance;
* per kind: `CANDIDATE_SCORED` needs an action and a cost, `REJECTED` needs an action,
  `COMMITTED` needs an action and resources. Resources must lie inside the task's frozen
  candidate set, and the action identifier must be the one those resources imply —
  derive it with `workload.demand.action_id_for_resources`, never by hand;
* **the whole transcript is preflighted before the trace file is opened.** A transcript
  that fails leaves no `events.jsonl` at all. A method that *raises* is different: it
  ran, so a failure trace records that it ran.

Decide per method whether the trajectory is evidence. It is for PACT — convergence and
the CAS path are claims in the paper — and it is not for a one-shot allocator.

### 2.4 Canonical resource identifiers

```text
repository resource : repo:<abstract path>@w<workspace id>
validation worker   : validation_worker[<worker id>]
action id           : w<workspace id>/v<worker id>
```

Owned by `coordination/workload/demand.py`; validated in the trace schema. No other
spelling may appear in an event.

### 2.5 Trace contract

Event schema `1.1.0`. Every event carries `run_id`, `episode_id`, `method`, `seed`,
`manifest_checksum`, `parameters_checksum`, a writer-assigned monotonic `sequence`, a
timestamp, `event_type`, `outcome`, and optional structured `failure_code`.

`coordination/trace/schema.py::EVENT_CONTRACTS` states per event type which fields and
metadata keys are mandatory. The rule behind every entry: the evaluator must be able to
**recompute** paper metrics from `manifest + parameters + events.jsonl`. In particular
`placement_committed` must carry `task_id`, `action_id`, canonical `resources`,
`decision_index`/`workspace_id`/`worker_id`, and `final`.

`final` separates the settled allocation from trajectory commits. A method with a
trajectory commits a task several times; exactly one commit per task carries
`final: true`, is written by the runner after the trajectory, and is what the evaluator
scores. Earlier commits are audit history and are never summed into a metric.

**Raw traces are append-only.** The writer refuses to truncate an existing file and
`AllocationRunner.run` raises `TraceAlreadyExists` before opening one. Nothing in the
repository may delete a raw trace to re-run: a repeated run takes a new `run_id`, which
is also what keeps the two runs comparable instead of one silently replacing the other.
Derived CSV under `artifact/results/` may be regenerated freely. The reader rejects a
broken sequence and identity drift within one trace.

`run_slice.py` checks **every** planned trace path before running the first method, so a
batch that would collide halfway through runs nothing and writes nothing, and exits 3. A
half-written batch is the one state where "re-run with a new run id" stops being a clean
instruction.

### 2.6 Clock injection

`AllocationRunner(..., clock_factory=...)` takes a **factory** returning a clock, not a
clock: each run needs its own clock state, and sharing one counter would make the second
run's timestamps depend on the first. Pass `counting_clock`, never `counting_clock()`.

### 2.7 Parameter identity

`parameters_checksum` names the **effective** parameter set, not the YAML file. A gamma
sweep point changes no byte of the file, so a file-only digest would make two runs
indistinguishable; `file_checksum` is carried separately for provenance. Gamma may only
take a pre-registered sweep value.

Manifests bind to the parameter **file**, not to an effective parameter set:
`EpisodeManifest.parameters_file_checksum`, enforced in `adapt()`. **This is the decision
of record for the gamma sweep** — the sweep grid is declared inside `parameters.yaml`, so
one frozen manifest serves every pre-registered sweep point, and runs stay
distinguishable because the trace carries the *effective* `parameters_checksum` in its
identity. Binding to the effective set instead would have required one re-frozen manifest
per gamma: three copies differing in one hex string, and an invitation to regenerate
manifests mid-run.

A manifest whose `evidence_class` is anything other than `builder_smoke` — including an
unlabelled one — must carry the binding, and a mismatch is refused. Builder-smoke
manifests are exempt because they are built before parameters are chosen and may never be
quoted as results. Manifest schema is `1.1.0`.

### 2.8 Episode row

`coordination/evaluator.py::EPISODE_COLUMNS` is the frozen column order for
`episode.csv`. Adding a column is a contract change; paired analysis depends on it.
The row includes activation, trajectory-commit, CAS-abort and ticket-fallback counts
recomputed from canonical events rather than copied from method diagnostics.

Solver columns (`solver_status`, `solver_objective`, `solver_best_bound`, `solver_gap`,
`solver_runtime_seconds`, `solver_is_exact`) are empty strings for methods that have no
solver — an honest absence, never an imputed zero. **A row's `modeled_social_cost` is not
an optimality reference unless `solver_status == "optimal"`.** A `timed_out` row carries
an incumbent; an `unavailable` row carries the frozen starting allocation and no objective
claim at all. Filter on the status, never on the method name.

### 2.9 Exposure definitions

Settled in `docs/PLAN.md` section 3.1.1 after measurement:

* `routable_conflict_share` (pairwise envelope) is a **feasibility flag**. It is
  identically 1.0 for any episode with interaction under `W >= 2`. Never rank anything by
  it.
* **normalized realized exposure** `X(a)/X_max` is the graded quantity reported against
  allocations.
* the **joint** achievable minimum is a secondary workload diagnostic and always carries
  its status (`exact` or `heuristic_upper_bound`).

---

## 3. What is deliberately not done yet

| Missing | Owner (section 4) | Note |
|---|---|---|
| A real MILP backend | Optimization | `pulp` is not installed, so the ILP arm falls back to exhaustive enumeration and reports `unavailable` above ~20k joint actions. Install the `solver` extra before any run that needs an optimality reference |
| Frozen confirmatory workload | Workload/data | current manifests are `builder_smoke` from commit footprints, not verified instances |
| Delay calibration | Workload/data | parameters are declared, not calibrated; PLAN 3.4 forbids calling them calibrated |

---

## 4. Workstreams

Core integration locked the contracts in section 2; the rest can now run in parallel.
Evaluation integrates once a second method exists.

| Workstream | Owns | Touches |
|---|---|---|
| Core integration | contracts, adapter, runner, resource ids, event contracts, transcript vocabulary, budgets | `coordination/{contracts,adapter,runner,trace}` |
| Comparators | operational setup only; all five non-PACT implementations and frozen semantics are done | manifests/run IDs, no code changes |
| Optimization | install the `solver` extra and verify CBC availability | environment setup, no algorithm changes |
| PACT | operational setup only; all five RQ3 variants are registered | manifests/run IDs, no code changes |
| Workload/data | frozen task pool, delay calibration and checksums; the D1 builder already separates recent demand history from the older interaction-evidence window | `pact_artifact/data/`, manifest inputs |
| Evaluation | run `scripts/analyze.py`, `scripts/render_results.py` and `scripts/render_figures.py` on completed cells | result paths, no analysis-code changes |
| Manuscript | wording and schema; no builder-smoke value becomes a finding | `manuscript/` |

Rules of engagement:

1. a comparator branch touches `methods/` and its tests, nothing else;
2. any change to section 2 goes to core integration first;
3. no run output is quoted anywhere until its `evidence_class` is `confirmatory`.

---

## 5. Definition of "ready for real E2E"

Minimum smoke that unblocks the confirmatory sprint:

```text
1 frozen manifest
  x 6 methods
  -> 6 canonical JSONL traces
  -> 1 common evaluator
  -> paired episode-level CSV
  -> 1 generated schema-only table
```

That pipeline now runs, for all six methods, on `builder_smoke` manifests:

```powershell
python artifact/scripts/run_slice.py `
  --manifest artifact/results/d1_closure/manifests/pact-multiagent-n8-e000.json `
  --methods primary `
  --run-id six-smoke
```

The four additional ablation arms can use the same run ID because deterministic `pact`
is emitted only by `primary`:

```powershell
python artifact/scripts/run_slice.py `
  --manifest <frozen-manifest.json> `
  --methods ablations `
  --run-id <same-cell-run-id> `
  --output artifact/results/episode_level/<cell>-ablations.csv
```

Once cell CSVs are collected, one command produces statistics, the generated LaTeX
tables and all three pre-declared result figures:

```powershell
python artifact/scripts/reproduce_results.py `
  --input <cell-primary.csv> `
  --input <cell-ablation.csv> `
  --adjusted-model
```

The remaining blockers are inputs and environment setup, not method implementation: a
frozen confirmatory workload, calibrated/frozen parameters, and an installed MILP
backend. The paired RQ1 analysis, RQ2 exact-ILP gaps, RQ3 ablation contrasts, LaTeX
tables and RQ1/RQ2/RQ4 figures are implemented under `artifact/scripts/`. Nothing from a
`builder_smoke` run may be quoted as a finding, and the `evidence_class` column exists so
that a table or figure cannot lose the distinction.
