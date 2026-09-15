# Branch-change footprints v3

This derived namespace is reconstructed read-only from the existing Git cache. A footprint is `ChangedPaths(unique merge-base, parent)` using `git diff --no-renames --name-status -z`. Paths are repository-relative and lossless UTF-8 with surrogate escapes; rename detection is disabled, so a rename is represented as old-path deletion plus new-path addition.

The extraction uses only recorded parent commits, a unique merge-base, and their trees. It does not read resolved merge content, use post-merge features, fetch objects, or mutate the cache. `branch_change_file_jaccard` is an overlap signal, not a conflict probability or an Interaction Graph edge weight.

`NOT_APPLICABLE/EMPTY_UNION` is distinct from extraction failure. See `extraction_ledger.jsonl`, `integrity_report.json`, and `support_report.json`.
