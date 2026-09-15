# Full-suite root-cause report — discovery-fit v1

## Fresh baseline

The repository's official test command is:

```text
python -m unittest discover -s tests -p 'test*.py' -v
```

The fresh baseline run in this working tree completed with exit code `0`:
**209 tests passed** before the new discovery-fit tests were added. The final
fresh run completed with exit code `0`: **220 tests passed**. The previously
reported import failure is therefore not present in the current source state.

## Root cause

The historical failure was:

```text
ModuleNotFoundError: No module named
'src.data.benchmark.concurrent_swe.workload_revision.optimizer'
```

The test imports real APIs `optimize` and `lower_bound`; an empty compatibility
module or skipped test would not preserve workload-revision semantics. The
current working tree contains the substantive
`src/data/benchmark/concurrent_swe/workload_revision/optimizer.py` implementation,
and the optimizer tests execute successfully. This is a missing-production-
module state, not a test-discovery or Python-environment issue.

The related empty-domain bug in `workload_revision.search.infeasibility` was
also covered by the existing regression test for an unattainable overlap
count; it passes in the fresh suite.

## RED → GREEN evidence

- Historical RED: the import traceback above occurred before the optimizer
  implementation was available in the working tree.
- Current GREEN: `test_optimizer` and the full discovery run both execute the
  real optimizer implementation; no optimizer import or empty-domain failure
  remains.
- Discovery-fit RED: the new tests initially failed with
  `ModuleNotFoundError` because `discovery_fit.py` did not exist.
- Discovery-fit GREEN: the focused suite now passes **11/11** after adding the
  explicit formula parser, masked scoring, repository split gate, identity
  validation, metrics, and CLI wiring.

## Files changed for this task

- `src/data/mergebench_v2/discovery_fit.py`: explicit formula-config-driven,
  discovery-only runner.
- `src/data/mergebench_v2/pilot.py`: `discovery-fit` CLI subcommand.
- `tests/test_discovery_fit.py`: regression tests.

No frozen target artifacts, production replay payloads, official source data,
or artifact v1 were modified.

## Remaining status

The supplied prompt contains a formula placeholder rather than the actual
Interaction Graph formula. Consequently no real discovery score/metric
artifact is generated until a formula config is supplied. This is recorded as
`FORMULA_MISSING`, not inferred as a model or a successful fit.
