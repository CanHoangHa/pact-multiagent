# Gate 0 handoff: locked contracts and parallel workstreams

> The active Pilot-v9/runtime-v5 execution path is now documented in
> `docs/ACTIVE_V5_PILOT_RUNBOOK.md`. Sections below retain historical and
> compatibility context; they are not dispatch commands for the active-v5 run.


## 0. Quick handoff for a four-person run team

### 0.1 What changed to make the paper defensible for FSE

The submission is now a **trace-driven static-allocation study**, not an end-to-end
coding-agent benchmark. A task has an immutable demand and chooses one placement from a
frozen candidate set. Therefore the paper may claim results about modeled social cost,
structural exposure, resource occupancy, equilibrium and allocation quality; it may not
translate those quantities into patch correctness, developer productivity, verified
throughput or latency.

The implementation and manuscript protocol now agree on five points:

1. all methods receive the same manifest, candidates, graph, parameters, budget and
   evaluator; only `CoordinationMethod` changes;
2. the workload-design graph `H` selects episodes, while interaction graph `G` supplies
   prices/exposure; the builder uses a recent demand window and an older disjoint
   co-change window so the two signals are not constructed from the same commits;
3. system conflict cost enumerates each unordered task pair once at `2 gamma`; PACT,
   greedy methods, ILP and evaluator use that same convention;
4. the comparator set is allocation-native: IndependentChoice, FixedOrderGreedy,
   ConflictAwareGreedy, CentralGreedy, ILP and PACT. Temporal names such as FIFO and
   ConflictSerialize stay on the deferred real-agent path;
5. builder-smoke evidence cannot become a result. Confirmatory analysis requires
   `evidence_class=confirmatory`; exact-gap analysis additionally requires an optimal
   ILP status.

All six primary methods and four extra RQ3 arms are implemented. The shared pipeline
runs manifest -> canonical JSONL -> episode CSV -> RQ1/RQ2/RQ3 statistics -> LaTeX table
and RQ1/RQ2/RQ4 figures. Teammates configure machines and execute frozen shards; they do
not change algorithms, schemas, parameters or analysis code.

### 0.2 Why work is divided by manifests, not by methods

Each person receives a **disjoint manifest shard and runs every method** on it. Do not
assign one person “PACT” and another “baselines”: that couples a paired comparison to two
machines and makes a missing method invalidate another person's episodes. Shards should
be balanced round-robin across repository, task count, density and validation capacity.
No manifest checksum may appear in two shards.

The run lead creates four UTF-8 candidate-release files with one frozen manifest path per line:

```text
artifact/interaction_graph_v3/workload_revision_v3/audit_runlists/shard-01.txt
artifact/interaction_graph_v3/workload_revision_v3/audit_runlists/shard-02.txt
artifact/interaction_graph_v3/workload_revision_v3/audit_runlists/shard-03.txt
artifact/interaction_graph_v3/workload_revision_v3/audit_runlists/shard-04.txt
```

Blank lines and lines beginning with `#` are allowed. Freeze these lists in the same
commit as the manifests and parameters. Suggested ownership:

Materialize them only after the candidate physical JSONL shards are available:

```powershell
python artifact/scripts/materialize_audit_v2_runlists.py `
  --source-dir <candidate-physical-jsonl-shard-dir> `
  --output-dir artifact/data/manifests/main/runlists `
  --report artifact/data/manifests/main/runlists/report.json
```

The builder binds manifest files to the candidate `manifest_index.parquet` using the
canonical-LF checksum view and records raw-byte checksums separately; it does not
rewrite CRLF release files.

| Person | Independent run responsibility | Secondary check after own shard |
|---|---|---|
| 1 / run lead | shard 01, all primary + ablation arms | freeze commit/checksums and confirm the four lists are disjoint |
| 2 / solver check | shard 02, all primary + ablation arms | audit every ILP row; exact comparisons use only `solver_status=optimal` |
| 3 / provenance check | shard 03, all primary + ablation arms | sample JSONL identity, dense sequence, manifest/parameter checksums and evidence class |
| 4 / results check | shard 04, all primary + ablation arms | collect eight CSVs and run the shared statistics/table/figure command |

Secondary checks do not block independent execution: every person can complete and
return their shard without waiting for another person.

### 0.3 Machine sanity check

Run from the repository root at the exact frozen commit:

```powershell
python -m pip install -e ".[all]"
python -m pytest artifact/tests/game artifact/tests/coordination -q
python artifact/scripts/check_setup.py `
  --protocol artifact/configs/runtime_protocol.yaml `
  --require-solver `
  --package-manifest artifact/data/manifests/main/benchmark_package_highs_v1_20260917/package_manifest.json `
  --manifest-list artifact/data/manifests/main/runlists/shard-01.txt
git diff --exit-code
```

Replace `01` with the assigned shard. Acceptance is: tests pass, Git and the
configured HiGHS backend are
available, every manifest binds to the frozen parameter file and explicit runtime
protocol, and the worktree has no local code/config edits. Save the JSON printed by
`check_setup.py` with the shard logs. The `--protocol` argument is mandatory in
production; there is no silent fallback to `manifest.seed`, `manifest.activation_order`,
or legacy `main.yaml` settings.
On Windows without GNU Make, `python -m pytest` is the supported equivalent of
`make test`.

### 0.4 Builder-smoke test before confirmatory execution

Smoke only checks plumbing. It must use a unique run ID and the explicit
non-confirmatory override only at the reporting stage:

```powershell
$SmokeId = "smoke-$env:USERNAME-01"
$SmokeManifest = "artifact/results/d1_closure/manifests/pact-multiagent-n8-e000.json"

python artifact/scripts/run_slice.py `
  --protocol artifact/configs/runtime_protocol.yaml `
  --compatibility legacy-manifest `
  --manifest $SmokeManifest --methods primary --run-id $SmokeId `
  --output "artifact/results/smoke/$SmokeId-primary.csv"

python artifact/scripts/run_slice.py `
  --protocol artifact/configs/runtime_protocol.yaml `
  --compatibility legacy-manifest `
  --manifest $SmokeManifest --methods ablations --run-id $SmokeId `
  --output "artifact/results/smoke/$SmokeId-ablations.csv"

python artifact/scripts/reproduce_results.py `
  --protocol artifact/configs/runtime_protocol.yaml `
  --input "artifact/results/smoke/$SmokeId-primary.csv" `
  --input "artifact/results/smoke/$SmokeId-ablations.csv" `
  --analysis-scope ALL `
  --allow-nonconfirmatory `
  --summary "artifact/results/smoke/$SmokeId-summary.json" `
  --table "artifact/results/smoke/$SmokeId-results.tex" `
  --figures "artifact/results/smoke/$SmokeId-figures"
```

Acceptance is 6 primary rows, 4 additional ablation rows, readable JSONL traces, a
summary whose decision is `not_evaluated_nonconfirmatory`, a LaTeX fragment marked
`NON-CONFIRMATORY SMOKE OUTPUT`, and a figure manifest containing source SHA-256 values.
Never quote the smoke values.

An external trial release labelled `evidence_class=pilot` may be exercised only with
the explicit `--pilot-blinded` flag on both preflight and execution. This flag keeps the
pilot label on every trace and CSV and does not relax parameter or protocol checksum
binding; a pilot release without the exact bound parameter snapshot must still fail.
Pilot output remains non-confirmatory and must not be passed to analysis as a paper
result.

The engineering smoke reports deliberately use `benchmark_readiness=
BLOCKED_STATISTICAL_GATE_NOT_RUN`; a successful solver/backend check is not a
statistical pilot gate. A registered pilot analysis is produced separately:

Use the canonical `pact_artifact.data.confirmatory.pilot_summary` command documented in
`artifact/pact_artifact/data/confirmatory/README.md`. It computes the registered power
and Monte-Carlo diagnostics itself and emits no method name, winner, observed effect,
ranking or public reversible label. Then apply the canonical gate exactly once:

```powershell
python artifact/scripts/run_pilot_gate.py `
  --decision-record docs/protocol/static_allocation_v1/decision_record.json `
  --summary artifact/results/pilot-v7-method-blinded-summary.json `
  --output artifact/results/pilot-v7-gate-decision.json
```

The gate report checksum-binds its decision record, blinded summary and sealed source
report, and refuses to overwrite an existing output. Confirmatory setup must receive
this report through `check_setup.py --pilot-gate-report`; otherwise it fails closed.

### 0.5 Independent candidate shard run for each person

Use one globally unique run ID but the **same ID for primary and ablations within a
shard**. The method sets do not overlap: deterministic PACT belongs to `primary`, while
`ablations` contains only the four additional arms.

The checked-in `docs/runlists/shard-*.txt` files are retained as historical audit
provenance and point at the protected confirmatory-v3 release. The runtime preflight
must reject them; use the v3 candidate-release runlists under
`artifact/data/manifests/main/runlists/`. The full candidate manifest JSON release is
an external immutable input under
`artifact/data/manifests/main/episode_manifests_candidate_v3_20260916/`; it is ignored
by Git and is checked by `check_setup.py --package-manifest`. Do not repoint
historical lists to confirmatory manifests or execute a shard as a workaround.

```powershell
$Shard = "01"
$RunId = "fse27-shard-$Shard-attempt-01"
$List = "artifact/data/manifests/main/runlists/shard-$Shard.txt"

if (-not (Test-Path $List)) { throw "candidate audit runlist has not been materialized" }

python artifact/scripts/check_setup.py `
  --protocol artifact/configs/runtime_protocol.yaml `
  --require-solver `
  --package-manifest artifact/data/manifests/main/benchmark_package_highs_v1_20260917/package_manifest.json `
  --manifest-list $List

python artifact/scripts/run_slice.py `
  --protocol artifact/configs/runtime_protocol.yaml `
  --manifest-list $List --methods primary --run-id $RunId --resume `
  --journal "artifact/results/episode_level/shard-$Shard-primary.journal.jsonl" `
  --output "artifact/results/episode_level/shard-$Shard-primary.csv"

python artifact/scripts/run_slice.py `
  --protocol artifact/configs/runtime_protocol.yaml `
  --manifest-list $List --methods ablations --run-id $RunId --resume `
  --journal "artifact/results/episode_level/shard-$Shard-ablations.journal.jsonl" `
  --output "artifact/results/episode_level/shard-$Shard-ablations.csv"

$ManifestCount = (Get-Content $List | Where-Object {
  $_.Trim() -and -not $_.Trim().StartsWith("#")
}).Count

if ((Import-Csv "artifact/results/episode_level/shard-$Shard-primary.csv").Count `
    -ne 216 * $ManifestCount) { throw "primary row count mismatch" }
if ((Import-Csv "artifact/results/episode_level/shard-$Shard-ablations.csv").Count `
    -ne 144 * $ManifestCount) { throw "ablation row count mismatch" }
```

Do not delete or overwrite raw traces. If a run fails, preserve its trace/log, diagnose
the environment or input, and retry the whole shard with `attempt-02`. Do not tune a
method or edit a manifest after seeing outcomes. Return the shard's raw run directory,
two CSV files and setup log to person 4.

### 0.6 Final aggregation by person 4

Pass all eight CSV files to one command; repeated `--input` flags replace manual CSV
merging:

```powershell
python artifact/scripts/reproduce_results.py `
  --protocol artifact/configs/runtime_protocol.yaml `
  --input artifact/results/episode_level/shard-01-primary.csv `
  --input artifact/results/episode_level/shard-01-ablations.csv `
  --input artifact/results/episode_level/shard-02-primary.csv `
  --input artifact/results/episode_level/shard-02-ablations.csv `
  --input artifact/results/episode_level/shard-03-primary.csv `
  --input artifact/results/episode_level/shard-03-ablations.csv `
  --input artifact/results/episode_level/shard-04-primary.csv `
  --input artifact/results/episode_level/shard-04-ablations.csv `
  --analysis-scope ALL `
  --adjusted-model
```

Stop rather than publish if any shard is absent, a manifest/method pair is duplicated,
evidence classes are mixed, HiGHS was unavailable, or the planned grid was changed. The
remaining pre-run gates are external inputs: the separately protected confirmatory
release, verification of the frozen parameter rationale/sensitivity grid and checksum
binding, and an installed HiGHS backend. Empirical delay calibration is not part of
this static study.

---

## 1. What Gate 0 established

One command takes a frozen manifest to an episode row:

```powershell
python artifact/scripts/run_slice.py --protocol artifact/configs/runtime_protocol.yaml --compatibility legacy-manifest --manifest artifact/results/d1_closure/manifests/<episode>.json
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
indistinguishable; comment-only edits do not change this effective digest.
`file_checksum` is carried separately for provenance and is computed from canonical
UTF-8 text with LF line endings, so the same frozen file has the same identity on
Windows, Linux and macOS. Gamma may only take a pre-registered sweep value.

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
| Parameter freeze verification | Run lead | record the final `parameters.yaml` file checksum, bind every confirmatory manifest to it, and verify the complete gamma/capacity grid; do not calibrate from TravisTorrent |

---

## 4. Workstreams

Core integration locked the contracts in section 2; the rest can now run in parallel.
Evaluation integrates once a second method exists.

| Workstream | Owns | Touches |
|---|---|---|
| Core integration | contracts, adapter, runner, resource ids, event contracts, transcript vocabulary, budgets | `coordination/{contracts,adapter,runner,trace}` |
| Comparators | operational setup only; all five non-PACT implementations and frozen semantics are done | manifests/run IDs, no code changes |
| Optimization | install the `solver` extra and verify HiGHS availability | environment setup, no algorithm changes |
| PACT | operational setup only; all five RQ3 variants are registered | manifests/run IDs, no code changes |
| Workload/data | frozen SWE-Smith task pool, H/G provenance and checksums; the static delay parameters are already decided by PLAN Decision P1 | `pact_artifact/data/`, manifest inputs |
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
  --protocol artifact/configs/runtime_protocol.yaml `
  --compatibility legacy-manifest `
  --manifest artifact/results/d1_closure/manifests/pact-multiagent-n8-e000.json `
  --methods primary `
  --run-id six-smoke
```

The four additional ablation arms can use the same run ID because deterministic `pact`
is emitted only by `primary`:

```powershell
python artifact/scripts/run_slice.py `
  --protocol artifact/configs/runtime_protocol.yaml `
  --compatibility legacy-manifest `
  --manifest <frozen-manifest.json> `
  --methods ablations `
  --run-id <same-cell-run-id> `
  --output artifact/results/episode_level/<cell>-ablations.csv
```

Once cell CSVs are collected, one command produces statistics, the generated LaTeX
tables and all three pre-declared result figures:

```powershell
python artifact/scripts/reproduce_results.py `
  --protocol artifact/configs/runtime_protocol.yaml `
  --input <cell-primary.csv> `
  --input <cell-ablation.csv> `
  --analysis-scope ALL `
  --adjusted-model
```

The remaining blockers are inputs and environment setup, not method implementation: a
frozen confirmatory workload, recorded parameter rationale/checksum binding, and an
installed MILP backend. Empirical delay calibration is deferred and is not a blocker.
The paired RQ1 analysis, RQ2 exact-ILP gaps, RQ3 ablation contrasts, LaTeX
tables and RQ1/RQ2/RQ4 figures are implemented under `artifact/scripts/`. Nothing from a
`builder_smoke` run may be quoted as a finding, and the `evidence_class` column exists so
that a table or figure cannot lose the distinction.
