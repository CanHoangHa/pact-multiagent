# PACT artifact

## Import strategy (M0)

`artifact/` is the **single import root**. Every module is addressed as `pact_artifact.<package>`
and every test helper as `tests.<module>`:

```python
from pact_artifact.coordination.workload import build_manifest      # not `from pact.workload import ...`
from pact_artifact.game import system_cost                  # not `from game import ...`
from tests.game.fakes import LinearDelayProvider  # not `from game.fakes import ...`
```

`pyproject.toml` puts exactly one entry on `pythonpath`, and
`tests/test_import_strategy.py` fails if another style reappears. The three styles this
replaced (`artifact.src.*`, bare `pact.*`, bare `game.*` resolved through the tests
directory) each needed a different `sys.path` and produced duplicate module objects when
mixed.

Install and run:

```powershell
python -m pip install -e ".[test]"      # confirmatory path: no pandas, no pyarrow
python -m pip install -e ".[all]"       # plus data, analysis and solver extras
python -m pytest                        # the Makefile's `make test`
```

Data-pipeline tests carry `@pytest.mark.requires_data` and skip cleanly without the
`data` extra rather than failing collection.

## Confirmatory allocation run

All six primary methods and all four additional RQ3 ablation arms are implemented. A
teammate only needs to install the extras, obtain frozen manifests, choose a unique run
ID, and run the common entry point:

```powershell
python artifact/scripts/run_slice.py `
  --manifest <frozen-manifest.json> `
  --methods primary `
  --run-id <unique-run-id>
```

For team shards, replace repeated `--manifest` flags with
`--manifest-list docs/runlists/shard-01.txt`; the list accepts blank lines and `#`
comments. See `docs/HANDOFF.md` for the four-person run protocol.

Use `--methods ablations` for the four additional RQ3 arms: `pact_no_prices`,
`pact_congestion_only`, `pact_conflict_only`, and `pact_log_linear`. The deterministic
`pact` control is already in `primary`. Raw JSONL is append-only; re-running requires a
new run ID.

Before assigning cells, each teammate verifies the local environment and frozen inputs:

```powershell
python artifact/scripts/check_setup.py --require-solver --manifest <frozen-manifest.json>
```

After all episode CSV files are available, regenerate the analysis, manuscript table and
figures with one command (repeat `--input` rather than manually merging files):

```powershell
python artifact/scripts/reproduce_results.py `
  --input <primary-episode.csv> `
  --input <ablation-episode.csv> `
  --adjusted-model
```

All rendering stages refuse non-confirmatory evidence by default. The smoke-only
override keeps the evidence label and never evaluates the confirmatory decision.

## Decision D1 workload construction (`pact_artifact/coordination/workload/`)

The vertical slice of `docs/PLAN.md` section 3.1.1:

```text
TaskDemand (D_i)  ->  CandidateGeneration/ReplicaTopology  ->  placements (A_i)
      ->  validate_candidate_set (pi_i(a) = D_i)  ->  routable_conflict  ->  EpisodeManifest
```

Build manifests from a real repository and emit the D1 closure report:

```powershell
python artifact/scripts/build_d1_report.py --repo . --episodes 4 --tasks 8
```

Outputs land in `artifact/results/d1_closure/`: one validated manifest per episode plus
`d1_closure_report.json`, which records evidence for each of the five closure
conditions. Manifests built this way are **builder evidence, not the frozen confirmatory
workload** — their tasks are historical commit footprints, not verified benchmark
instances, and the report labels itself `builder_smoke`.

## Datasets

This artifact fetches the three public datasets used by the registered evaluation design without
mutating their raw contents. Every snapshot is stored beneath an immutable version directory and
accompanied by source metadata, SHA-256 checksums, licensing information, semantic labels, and the
proposal's planned curation rules.

Run from this directory:

```powershell
python -m pact_artifact.data.fetch_all --output-root data/raw
```

To resolve and record versions without downloading the large assets:

```powershell
python -m pact_artifact.data.fetch_all --output-root data/raw --metadata-only
```

`LATEST.json` is only a convenience pointer. Scientific runs must cite the immutable revision
directory and its `manifest.json`. Raw files must never be edited in place; later sampling and label
assignment belong under `data/curated/` with their own derivation manifest.

## SWE-Smith / ConcurrentSWE-Bench review guide

The SWE-Smith benchmark and overlap audits are implemented under
`pact_artifact/data/benchmark/concurrent_swe/`. Run the commands below from this
`artifact` directory.

### Fast smoke tests

```powershell
python -m unittest tests.test_overlap_calibration tests.test_overlap_feasibility
```

The tests are `tests/test_overlap_calibration.py` and
`tests/test_overlap_feasibility.py`. They check deterministic episode
construction, N-dependent discrete `delta` targets, the `delta`/`rho`
definitions and graph diagnostics, actual-witness support counting, and the
absence of LOW/MEDIUM/HIGH threshold labels. Expected result: seven tests,
`OK`.

### Benchmark and overlap-audit code

| Module | What it checks | Output/status |
| --- | --- | --- |
| `pact_artifact/data/benchmark/concurrent_swe/build.py` | Selects 64 stratified repositories; builds Task-Overlap Graph H, overlap edges, summaries, and initial constructability | `interaction_graph_v1/benchmark_sampling/`; `PROTOCOL_AMBIGUOUS`; task pool not frozen |
| `pact_artifact/data/benchmark/concurrent_swe/task_overlap.py` | H primitives: `build_overlap`, `density`, `normalize_files` | Imported by the builder |
| `pact_artifact/data/benchmark/concurrent_swe/constructability.py` | Episode-constructability primitives | Imported by builder/frontier audit |
| `pact_artifact/data/benchmark/concurrent_swe/calibration.py` | Structural N-dependent calibration pilot | `overlap_calibration/`; `CALIBRATION_EXECUTION_HARNESS_MISSING` |
| `pact_artifact/data/benchmark/concurrent_swe/feasibility_frontier.py` | Random null versus constructable frontier for N=4,8,16,32,64; computes `delta` and `rho` | `overlap_feasibility/`; `STRUCTURAL_ONLY` |
| `pact_artifact/data/benchmark/concurrent_swe/feasibility_confirmatory.py` | Earlier stronger confirmatory search | Runtime-stopped before publishing cells; `INCONCLUSIVE_RUNTIME_STOP` |
| `pact_artifact/data/benchmark/concurrent_swe/confirmatory_adaptive.py` | Checkpointed/resumable process-parallel confirmatory search | `overlap_feasibility_confirmatory/`; completed with four workers |
| `pact_artifact/data/benchmark/concurrent_swe/half_region_check.py` | Focused N=64 check for `delta` in [0.45,0.55) | `overlap_feasibility_confirmatory/delta_half_check/`; completed |
| `pact_artifact/data/benchmark/concurrent_swe/population_sensitivity.py` | 129-repository audit and 10,000 stratified resamples | `overlap_population_sensitivity/`; completed; no three-region design supported |

Command-line entry points:

```powershell
python -m pact_artifact.data.benchmark.concurrent_swe.build
python -m pact_artifact.data.benchmark.concurrent_swe.calibration
python -m pact_artifact.data.benchmark.concurrent_swe.feasibility_frontier
python -m pact_artifact.data.benchmark.concurrent_swe.confirmatory_adaptive --workers 4
python -m pact_artifact.data.benchmark.concurrent_swe.half_region_check --workers 4
python -m pact_artifact.data.benchmark.concurrent_swe.population_sensitivity --workers 4
```

The confirmatory/population scripts use per-cell checkpoints. Preserve their
`checkpoints/` directories when resuming an interrupted run.

### Results to review first

```text
interaction_graph_v1/benchmark_sampling/benchmark_sampling_design_audit.json
interaction_graph_v1/overlap_feasibility/feasibility_manifest.json
interaction_graph_v1/overlap_feasibility_confirmatory/adaptive_confirmatory_summary.json
interaction_graph_v1/overlap_feasibility_confirmatory/delta_half_check/half_region_summary.json
interaction_graph_v1/overlap_population_sensitivity/selection_sensitivity_summary.json
interaction_graph_v1/overlap_calibration/calibration_manifest.json
```

The sampling audit records 64 repositories, 25,806 candidate tasks, and
826,744 overlap edges. H uses
`target_files(i) ∩ target_files(j) != empty`; H is the workload-design graph
and is intentionally separate from the PACT Interaction Graph G.

Current interpretation: retain raw `delta` as a continuous primary metric,
use N-conditioned construction targets for coverage, and retain `rho` as a
secondary diagnostic. Do not claim globally equivalent LOW/MEDIUM/HIGH
absolute strata, reselect the frozen 64 repositories, or freeze the final
3,000 tasks before protocol approval.

### Scope boundary

These are structural benchmark/audit tools. The common static-allocation harness and
all registered methods are implemented under `pact_artifact/coordination/`. A real
coding-agent SWE-Smith execution harness is intentionally deferred, so patch conflicts,
build/test failures, retries, wall-clock completion delay, and episode success are
outside the current FSE study rather than missing implementation. The
`pact_artifact/data/mergebench_v2/smoke_runner.py` module belongs to the deferred
Merge-Bench replay arm and is not a SWE-Smith static-study smoke test.

## Full overlap-audit conclusion (2026-09-05)

This section records the review conclusion from
`PACT_overlap_audit_conclusion_2026-09-05.md` in full operational form.

### Audited question

The original proposal specified `N = 4, 8, 16, 32, 64`, overlap strata
LOW/MEDIUM/HIGH, and

```text
delta(E) = fraction of episode tasks sharing at least one target file
          with another task in the same episode
rho(E)   = 2 * induced_overlap_edges / (N * (N - 1))
```

The audit asked whether three common absolute `delta` regions could retain the
same LOW/MEDIUM/HIGH meaning for every N. The proposal had not specified
numeric cutoffs or a repository-to-condition assignment rule.

### Population and frozen design

- SWE-Smith: 59,136 normalized tasks; Python-curated scope: 50,902 tasks and
  131 repositories.
- Historical snapshot audit: 129 usable Python repositories. The excluded
  repositories are `tobymao/sqlglot` and `vi3k6i5/flashtext`, both excluded
  because the historical snapshot was unavailable; neither was replaced by
  HEAD.
- Frozen evaluation set: 64 repositories selected before overlap-feasibility
  results, stratified SMALL/MEDIUM/LARGE = 21/21/22.
- On those repositories, H contains 25,806 candidate tasks, 826,744 overlap
  edges, and 173 isolated tasks.

### Findings

`delta` changes strongly with concurrency and saturates toward one at high N.
Structural feasibility on the frozen set is:

| N | Feasible repositories |
|---:|---:|
| 4 | 64 |
| 8 | 64 |
| 16 | 62 |
| 32 | 60 |
| 64 | 57 |

At N=64, the median constructable `delta` range is approximately 0.09375,
while the random IQR is approximately 0.015625. The secondary `rho` metric
retains more structural variation (median constructable range approximately
0.7535), but it has not replaced `delta` as the primary metric.

The stronger checkpointed confirmatory search recovered intermediate N=64
support that the initial greedy search underestimated:

| Absolute delta region | N=64 support | N=32 support |
|---|---:|---:|
| [0.80, 0.85) | 30 | 44 |
| [0.85, 0.90) | 35 | 47 |
| [0.90, 0.95) | 44 | 52 |

These are not common regions across all N because small N has coarse,
discrete attainable values. A focused candidate third region, `[0.45,0.55)`,
has frozen-set support 52, 49, 36, 26, and 13 repositories at N=4, 8, 16,
32, and 64 respectively; it therefore fails the approximately 20-repository
reference at N=64.

### Population and resampling confirmation

Across all 129 usable repositories, `[0.45,0.55)` support is 107/129 (82.9%),
96/129 (74.4%), 71/127 (55.9%), 47/120 (39.2%), and 26/108 (24.1%) for
N=4, 8, 16, 32, and 64. The frozen set is 13/57 (22.8%) at N=64, only
1.27 percentage points from the population rate.

In 10,000 stratified resamples preserving 21 SMALL, 21 MEDIUM, and 22 LARGE,
N=64 support had median 13, p10=11, p90=15, p95=16, minimum 8, and maximum
19. No resample reached support >=20, and none supported all three absolute
regions across every N. Verdict: `FROZEN64_RESULT_ROBUST_TO_POPULATION`.

All 26 population repositories supporting `delta` approximately 0.5 at N=64
are LARGE. Reselecting repositories to rescue the low-overlap condition would
therefore confound overlap with repository size. The frozen 64 must not be
reselected.

### Decision and protocol amendment requested

The evidence supports stopping the search for three common absolute
LOW/MEDIUM/HIGH `delta` thresholds. The recommended amendment is:

1. Retain raw `delta(E)` as the primary, pre-specified overlap metric.
2. Analyze overlap continuously in the primary statistical analysis.
3. Use N-conditioned target values only to ensure workload coverage across
   feasible ranges; do not call them globally equivalent LOW/MEDIUM/HIGH
   conditions.
4. Retain `rho(E)` as a secondary structural, saturation, and sensitivity
   diagnostic.
5. Keep the frozen 64 repositories unchanged.

A possible model for later consideration is `Y ~ Method + N + delta +
Method:delta + (1|repository)`, but the final statistical model requires
team/GVHD approval.

### Required post-approval work

After approval: freeze the overlap protocol; define N-conditioned coverage;
select and freeze exactly 3,000 SWE-Smith tasks; freeze manifests containing
episode id, repository, base commit, N, task ids, actual `delta`, actual
`rho`, target files, construction method, and seed; build G only for that
workload; extract the frozen interaction evidence; record the final declared parameter
file checksum; install and verify CBC; run the registered gamma/capacity sensitivity
grid; then run every baseline and PACT through the existing common harness.

### Other datasets and overall state

Merge-Bench remains frozen/deferred: its official 12,331 cases and streaming
reproduction are validated, but the official-case-to-provenance bridge is
unresolved and a 50-repository Java pilot found zero official exact matches.
It must not block the primary SWE-Smith experiment. TravisTorrent is retained only as a
possible source for a future real coding-benchmark calibration; it is not used to fit
the dimensionless delay coefficients of the static-allocation study.

```text
SWE-Smith normalization/population             COMPLETE
Historical snapshot audit                      COMPLETE
Frozen 64-repository evaluation set            COMPLETE
Task-Overlap Graph H                           COMPLETE
Structural overlap audits                      COMPLETE
Population sensitivity and resampling          COMPLETE
Global three-tier absolute-delta design        UNSUPPORTED
Overlap protocol amendment                     PENDING team/GVHD approval
Final 3,000-task pool and manifests            NOT FROZEN
Production Interaction Graph G evidence        NOT COMPLETE
Static delay parameter definition              FINAL BY PROTOCOL (Decision P1)
Parameter checksum/manifest binding             PENDING CONFIRMATORY FREEZE
Static common allocation harness               COMPLETE
Real coding-agent execution harness            DEFERRED (NOT AN FSE BLOCKER)
Static confirmatory experiment                 NOT STARTED
Merge-Bench replay                             DEFERRED
```
