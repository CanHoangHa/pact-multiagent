# Merge-Bench offline pilot standardization v2: root-cause audit

Audit date: 2026-09-12

This report is written before the v2 derived-artifact repair. Frozen target
artifacts, production replay JSON, and `00_source/official_cases.parquet` are
inputs only; none are modified.

## Evidence path

`production_target_800.../freeze/target_800_freeze.json` points to the
repository replay artifacts. The replay artifact schema is
`pact.mergebench-v2-git-replay/2`. Its authoritative repository counters are
derived from `merges[]` and `blocks[]`:

* `merges_inspected` is the number of candidate merge rows.
* `merges_replayed` is the number of merge rows whose `merge_status` is
  `CLEAN` or `CONFLICT`.
* `merge_failures` is the number of merge rows with another status.
* `conflict_blocks` is a scalar denormalized count; the raw conflict units are
  the objects in `blocks[]`.
* `hunk_count` is the number of objects in `hunks[]`.
* `verified_case_count` counts promoted official records and is not a count of
  replay-verified raw blocks.

The current bridge/repository summary instead reads `conflicting_merges` and
`blocks[]` only. On a representative artifact (`devosoft/avida`), the source
has `conflict_blocks=1209`, `hunk_count=1209`, `merges_inspected=100`,
`merges_replayed=99`, and `status=REPLAY_PARTIAL`; the bridge summary reports
`conflicting_merge_count=0` and `verified_case_count=0`. This is a field
mapping error, not evidence that the repository had no conflicts.

Representative source samples used for direct comparison:

* zero-case repository: `tooxie/shiva-server`, `python/test`,
  `REPLAY_COMPLETE`, `raw_case_count=0`;
* high-case repository: `devosoft/avida`, `cpp/test`,
  `conflict_blocks=1209` and `hunk_count=1209`;
* partial repository: `aquynh/capstone`, `c/test`,
  `merges_inspected=100`, `merges_replayed=98`, `merge_failures=2`,
  `conflict_blocks=26`;
* C# misclassification: `ayende/rhino-mocks`, `csharp/test`, currently
  labeled `c_cpp` in `pilot_cohort_v1.json`;
* held-out repository with raw cases: `rvagg/node-leveldown`, `cpp/test`,
  currently held out and with `raw_case_count=36`.

## Field lineage and actual semantics

| Field | Authoritative source | Current producer | Expected semantics | Root cause / impact |
|---|---|---|---|---|
| ecosystem | freeze/accounting `partition_id` | `pilot_cohort.ecosystem_for_partition` | explicit partition-to-ecosystem mapping | `csharp` was included in the `{c, cpp, csharp}` branch and became `c_cpp`; cohort v1 is affected |
| candidate merge count | artifact `merges[]` / `merges_inspected` | `extract_repository_aggregate` | candidate merge units inspected | name `candidate_count` hides merge unit; v2 will expose `candidate_merge_count` |
| replayed merge count | `merges[].merge_status` or `merges_replayed` | `extract_repository_aggregate` | successfully replayed merge units | current field is usable as a source scalar but lacks validation against merge rows |
| clean/conflict merge count | `merges[].merge_status` | current summary reads `conflicting_merges` | mutually exclusive merge outcomes | source has no authoritative `conflicting_merges` field; current value becomes zero |
| conflicted file count | `blocks[].conflicted_file` grouped by merge, file; merge `conflict_files` is supporting evidence | current summary uses `hunk_count` as `hunk_count` only | distinct conflicted files | not represented in the repository summary |
| raw conflict block count | `blocks[]` | bridge v1 streams `blocks[]` | one replay-produced block/raw case | bridge v1 is correct for block-bearing artifacts, but summary fallback does not handle all source variants and name `raw_cases` is under-specified |
| replay-verified block count | `blocks[].replay_verified` | current summary reads top-level `verified_case_count` | raw blocks with verified candidate reproduction | `verified_case_count` is official promotion count, so it is always zero in current raw artifacts |
| official exact raw match | bridge disposition per raw block | `match_raw_case` | raw-case disposition under exact content evidence | v1 stores counts but not enough evidence/ID-set breakdown |
| unique official case IDs | IDs in exact matches, separately from ambiguous candidates | bridge report `official_unique_matches` | exact-ID numerator for official coverage | v1 value 277 is `258` exact IDs plus `19` IDs appearing only among ambiguous candidates; it is not 277 verified IDs |
| raw distribution | compact repository summary | `pilot_coverage` | replayed raw-conflict-case distribution | schema is named `pilot-coverage`, which can be confused with test coverage; no test coverage is present |
| merge modeling rows | `merges[]` | no current producer | one row per unique verified CLEAN/CONFLICT merge | absent; current `iter_merge_episodes` emits episode rows but no canonical table or exclusion ledger |
| graph features | pre-cutoff parent footprints/history/resources | no current canonical producer | value plus support/status and cutoff evidence | no merge-level feature-support table; existing Python resources are built from resolved content and cannot be used for graph features without leakage audit |
| delay model | `class_aware.py` | scaffold only | incremental contention delay | formula is implemented/documented but no controlled workload was run or fitted |

## Bridge accounting evidence

The authoritative official source has 12,331 unique `case_id` rows. Streaming
the existing compact bridge produced:

* `EXACT_VERIFIED`: 263 raw cases;
* `AMBIGUOUS`: 17 raw cases;
* `UNRESOLVED_NO_EXACT_EVIDENCE`: 22,473 raw cases;
* exact-match ID set: 258 IDs;
* ambiguous-candidate-only ID set: 19 IDs;
* union of exact and ambiguous candidate IDs: 277 IDs;
* official IDs not appearing in either set: 12,054.

Therefore `official_unique_matches=277` is larger than `exact_verified=263`
because it counted the union of IDs in exact and ambiguous candidate lists.
The v2 report will rename these quantities and report the numerator as 258
exact unique IDs, with 19 ambiguous-only IDs kept separate.

## Downstream consequences

The affected derived artifacts are `pilot_cohort_v1.json`,
`repository_summary.jsonl`, `bridge_report.json`,
`enrichment_manifest.json`, and `coverage_target100_800_v1.json`. Frozen
production artifacts remain valid raw evidence, but v1 summaries must not be
used as canonical modeling inputs until regenerated under v2 semantics.

