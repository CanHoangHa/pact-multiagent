# Gate 0 handoff: locked contracts and parallel workstreams

**Status:** Gate 0 complete — the vertical slice runs end to end and the shared contracts
in section 2 are frozen. Teams can fork branches from this commit.

Two contracts are frozen but not yet exercised by a second implementation: the decision
transcript (2.3) has one synthetic user in the tests and no production user until PACT
adopts it, and ILP solver statuses will likely add fields to the episode row (2.8). The
evaluation workstream should treat the row schema as extensible in those two places and
stable everywhere else.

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

**Decision transcript.** `CoordinationResult.transcript` is an optional tuple of
immutable `DecisionRecord` values — `ACTIVATION`, `CANDIDATE_SCORED`, `COMMITTED`,
`REJECTED`, each with the task, action, resources, optional cost, optional structured
failure code and scalar `detail`. This resolves the contradiction the earlier draft
carried: a method still writes nothing, and PACT still gets a canonical trajectory in the
trace, because the runner replays the transcript into events.

* a one-shot allocator leaves the transcript empty and produces an **outcome trace**;
* PACT fills it and produces the same outcome trace **plus** the trajectory: activation
  order, candidate scores, CAS aborts (`failure_code="cas_version_conflict"`), ticket
  fallbacks (`detail={"commit_mode": "ticket"}`);
* `validate_coordination_result` rejects a transcript whose last commit for a task
  disagrees with the final allocation, so the trace and the result cannot tell two
  different stories;
* indices must be dense and ordered, and every task must belong to the instance.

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

### 2.6 Clock injection

`AllocationRunner(..., clock_factory=...)` takes a **factory** returning a clock, not a
clock: each run needs its own clock state, and sharing one counter would make the second
run's timestamps depend on the first. Pass `counting_clock`, never `counting_clock()`.

### 2.7 Parameter identity

`parameters_checksum` names the **effective** parameter set, not the YAML file. A gamma
sweep point changes no byte of the file, so a file-only digest would make two runs
indistinguishable; `file_checksum` is carried separately for provenance. Gamma may only
take a pre-registered sweep value.

Manifests bind to parameters by checksum. `adapt()` enforces it: a manifest whose
`evidence_class` is anything other than `builder_smoke` — including an unlabelled one —
must name the effective parameter checksum it was frozen against, and a mismatch is
refused. Builder-smoke manifests are exempt because they are built before parameters are
chosen and may never be quoted as results.

### 2.8 Episode row

`coordination/evaluator.py::EPISODE_COLUMNS` is the frozen column order for
`episode.csv`. Adding a column is a contract change; paired analysis depends on it.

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
| `FixedOrderGreedy`, `ConflictAwareGreedy` | Comparators | contract is ready; see `methods/independent_choice.py` as the reference implementation |
| `CentralGreedy`, ILP with status/bound/gap | Optimization | ILP objective must use the `2 gamma` convention of PLAN 3.2 |
| PACT emitting canonical events | PACT | contract is ready (2.3); `coordination/pact.py` must translate engine activations into `DecisionRecord` values and register in `METHODS` |
| Paired statistics, tables, figures | Evaluation | `scripts/analyze.py` does not exist; PLAN section 6.5 is the spec |
| Frozen confirmatory workload | Workload/data | current manifests are `builder_smoke` from commit footprints, not verified instances |
| Delay calibration | Workload/data | parameters are declared, not calibrated; PLAN 3.4 forbids calling them calibrated |
| Demand window separated from interaction-evidence window | Workload/data | `repository.py` takes explicit windows but the builder currently passes the same history to both |

---

## 4. Workstreams

Core integration locked the contracts in section 2; the rest can now run in parallel.
Evaluation integrates once a second method exists.

| Workstream | Owns | Touches |
|---|---|---|
| Core integration | contracts, adapter, runner, resource ids, event contracts, transcript vocabulary, budgets | `coordination/{contracts,adapter,runner,trace}` |
| Comparators | IndependentChoice (done), FixedOrderGreedy, ConflictAwareGreedy | `coordination/methods/` only |
| Optimization | CentralGreedy, ILP, timeout/status handling, exact small-instance checks | `coordination/methods/` + solver extra |
| PACT | instrument the adapter through the same event interface; theorem/property gates | `coordination/pact.py`, `game/` tests |
| Workload/data | frozen task pool, window separation, delay calibration, checksums | `pact_artifact/data/`, `coordination/workload/repository.py` |
| Evaluation | common evaluator extensions, paired statistics, tables, figures | `coordination/evaluator.py`, `scripts/` |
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

Today that pipeline runs for **1 method**, on a `builder_smoke` manifest. The blocking
work is comparator count and the frozen workload, not the harness.
