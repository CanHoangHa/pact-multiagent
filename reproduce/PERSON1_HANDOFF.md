# Handoff to package assembly stream

Use the schemas and policy in this directory as the contract for `rc1`. The
current external staging remains proposed and must not be renamed to `final`
until all final gates pass.

## Align the proposed lock

`PACKAGE_LOCK.proposed.json` must use:

- `schema: pact.replication-package-lock/v1`;
- `status: PROPOSED`;
- `comparison_policy_version: pact.replication-comparison-policy/v1`;
- all four family IDs, even while some identity values are `TBD`;
- `raw_missing_policy.analysis_reproduction_minimum: JOURNAL_CSV_ONLY`;
- `raw_missing_policy.raw_replay_requires: RAW_COMPLETE`;
- `raw_missing_policy.missing_raw_is_analysis_pass: true`.

Each family carries separate `source_revision`, `execution_revision`, protocol,
manifest and parameters checksums, `repo_tree_sha256`, counts, ordered methods,
and image identity. Shard-varying identities live under
`shard_contracts[01..04]`; each contains `release_id`, `release_checksum`,
`cell_plan_checksum`, semantic `manifest_list_checksum`, and byte-level
`runlist_file_sha256`.
Log-linear and established-baseline families additionally carry
`release_set_checksum`.

Image identity has distinct fields and none may be inferred from a file
name:

```json
{
  "image_id": "sha256:...",
  "image_config_digest": "sha256:...",
  "image_index_digest": "sha256:...",
  "image_manifest_digest": "sha256:...",
  "release_execution_image": "sha256:...",
  "tar_sha256": "...",
  "tar_size_bytes": 123
}
```

`image_index_digest` is optional only for archives whose root descriptor is
already the platform manifest. For a nested multi-platform archive, record the
root/selected OCI index separately from the actual `linux/amd64` manifest.
The final verifier opens every `docker_image_tar` and checks the OCI index,
platform manifest, config, layers, and outer TAR hash. Do not put an OCI index
digest or the SHA of Docker-save `manifest.json` into
`image_manifest_digest`.

## Artifact-manifest roles

Use one entry per file. Required role cardinalities for final verification:

| Role | Count |
|---|---:|
| `primary_episode_csv` | 4 |
| `core_ablation_episode_csv` | 4 |
| `log_linear_episode_csv` | 4 |
| `log_linear_cell_plan_lock` | 4 |
| `established_episode_csv` | 4 |
| `operator_closure_archive` | 16 |
| `frozen_inputs_archive` | 1 |
| `runtime_protocol` | 1 |
| `docker_image_tar` | 4 |
| `expected_primary_summary` | 1 |
| `expected_core_ablation_summary` | 1 |
| `expected_log_linear_summary` | 1 |
| `expected_pact_reference_report` | 1 |
| `expected_established_summary` | 1 |
| `smoke_contract` | 1 |
| `full_rerun_contract` | 1 |

Every family-specific file entry includes `family_id`; every shard file also
includes two-digit `shard`. Preserve original operator closure archives as
`operator_closure_archive` payloads. A normalized extracted view may be added,
but must not replace or rewrite the receipt archive. Established evaluated CSVs
are derived from those immutable closures with
`artifact/scripts/rebuild_established_baseline_rows.py`; do not substitute raw
trace paths or extension metadata for the four canonical CSVs.

The smoke/full contracts use `pact.replication-rerun-contract/v1`, bind the
final submission commit, contain argv arrays rather than shell strings, and
declare output postconditions. Smoke execution is required for clean-room
acceptance. Full benchmark execution is optional before submission, but the
full contract must be present and dry-run successfully.

`ARTIFACT_MANIFEST.json` hashes every payload except itself and
`SHA256SUMS.txt`. `SHA256SUMS.txt` hashes every payload plus
`ARTIFACT_MANIFEST.json`, and never hashes itself. Paths are relative POSIX
paths, sorted by byte order, with no symlinks or case-colliding names.

## Commands at handoff

While intake is incomplete:

```bash
uv run python reproduce/verify_package.py \
  --package-root /mnt/f/paper/pact-replication-work/package-staging \
  --phase intake \
  --report /mnt/f/paper/pact-replication-work/reports/intake-verification.json
```

Expected result is exit `3 / INCOMPLETE` until missing inputs are resolved. An
exit `2 / INVALID` means the identity/schema is inconsistent and must be fixed
before more payload is copied.

For immutable `rc1`, create `PACKAGE_LOCK.json` with `status: LOCKED`, create
the final raw-availability file, manifest and sums, then run `--phase final`.
Do not edit `rc1` after publishing it; corrections create `rc2`.
