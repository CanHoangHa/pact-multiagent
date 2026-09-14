# PACT Merge-Bench offline pilot

This pilot consumes frozen replay artifacts. It does not rerun Git replay and
does not mutate target20/100/200/400/800 freezes.

## Bridge and raw-case identity

`src.data.mergebench_v2.pilot_bridge` streams one JSON block at a time and
writes compact JSONL indexes under an explicit pilot output directory. The
authoritative conflict/resolution payload remains in the replay artifact and
is referenced by `source_artifact_path`.

The raw identity is:

`repository_uid + merge_commit + conflicted_file + block_index + conflict_sha256`

Official mapping is exact only: language must match, the newline-normalized
marker block must occur in the official conflict snippet, and the
newline-normalized official answer must occur in the full resolved artifact.
The bridge emits `EXACT_VERIFIED`, `AMBIGUOUS`, or
`UNRESOLVED_NO_EXACT_EVIDENCE`; it never performs fuzzy matching.

## Pilot cohort

`pilot_cohort.py` selects 8 repositories per ecosystem (Python, Java, JS/TS,
C/C++), with 6 discovery and 2 held-out repositories per ecosystem. Selection
is deterministic by SHA-256 and duplicate-free by `repository_uid`. Expensive
case enrichment is bounded to 8 raw cases per repository (at most 256).

The discovery formula is not selected from held-out repositories. Missing
graph features retain an explicit support mask and are not converted to zero.

## Enrichment stages

`pilot_prepare.py` emits a resumable manifest for:

1. N=50 history with cutoff enforcement;
2. co-change evidence;
3. capability-gated AST/static resources;
4. test discovery;
5. coverage evidence;
6. historical replay episodes;
7. quality and integrity audit.

Unavailable tools are recorded as `NOT_RUN` or `UNSUPPORTED`.

## Graph and delay gates

`pilot_graph.py` searches a deterministic nonnegative simplex using grouped
repository evaluation and AUPRC. Formula selection is discovery-only until
explicitly frozen, followed by one held-out evaluation.

`src.delay_calibration.class_aware` models resource classes with
`q=max(0,k/C-1)` and `d_r=alpha_r*q+beta_r*q^2`, constrained to nonnegative
parameters. If contention is not identifiable it emits
`NO_IDENTIFIABLE_DELAY_CURVE` rather than claiming a fitted law.

## Commands

From `artifact/`:

```powershell
..\.venv\Scripts\python.exe -m src.data.mergebench_v2.pilot bridge `
  --freeze <absolute-freeze.json> `
  --artifact-root <absolute-artifact-root> `
  --official-source <absolute-official_cases.parquet> `
  --output-dir <absolute-pilot-output>
```

The `cohort`, `prepare`, and `coverage` subcommands consume only the compact
outputs and write derived pilot artifacts. No command in this module starts
the production replay pipeline.
