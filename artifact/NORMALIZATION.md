# Dataset normalization

Run from the repository root after the version-pinned fetch and raw audit:

```powershell
python -m pact_artifact.data.normalize --raw-root artifact/data/raw --output-root artifact/data/normalized --metadata-root artifact/data/metadata
python -m pact_artifact.data.validate_normalized --metadata-root artifact/data/metadata
```

For the TravisTorrent calibration dataset alone (without requiring raw SWE-Smith or Merge-Bench
manifests), run:

```powershell
python -m pact_artifact.data.repair_travistorrent
```

The normalizer is deterministic for a fixed set of source manifests. Outputs are Zstandard-compressed
Parquet files. Raw files are read-only; normalized bytes are locally ignored by Git, while
`data/metadata/normalization_manifest.json` and `normalization_audit.json` are commit-friendly locks.

## Output tables

- `swe_smith_instances.parquet`: repository/short commit, files parsed from patches, tests, language,
  eligibility, and lineage for every SWE-Smith instance.
- `merge_bench_cases.parquet`: language/split, conflict snippet, developer answer, duplicate group,
  normalization and replay eligibility. The public release lacks repository/file/merge provenance, so
  every row is honestly labeled ineligible for historical replay.
- `travis_jobs.parquet`: lossless selected calibration fields at source-row granularity.
- `travis_builds.parquet`: build-level derivation grouped by `tr_build_id`; maximum duration is retained
  and job count/summed duration are reported separately.
- `travis_projects.parquet`: project-level counts, eras and size strata.
- `travis_source_rows.parquet`: all 66 raw columns as strings plus `source_row_id` and manifest lineage.
- `travis_delay_sample.parquet`: deterministic 50,000-build sample stratified by project-size × era,
  with inverse-probability weights and project-level train/validation/test folds.
- `repositories.parquet`: union registry across normalized sources.
- `required_commits.parquet`: 222 short SWE-Smith commit IDs to resolve before selective cloning.

The schema, row count, checksum and transformation rules for every output are recorded in the
normalization manifest. Never infer missing repository provenance from conflict text.

`data/metadata/travis_torrent_repair.json` is the Travis-only repair and validation report. The
observed build population is reported separately from the Proposal's historical population target;
no rows are duplicated to force agreement.
