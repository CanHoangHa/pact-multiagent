# Confirmatory data compiler

This package implements the fail-closed boundary described in
`docs/DATA_FLOW_FINAL.md`:

```text
strict SWE-Smith tasks + frozen episode plan + Graph H + frozen Graph G
    -> bound EpisodeManifest files + index + disjoint shards + freeze lock
```

It does not choose an Interaction Graph weight formula. The input G file must already
be approved and have `status: FROZEN`; this prevents an exploratory co-change formula
from silently becoming confirmatory evidence.

## Inputs

`--tasks` accepts JSON, JSONL or Parquet rows. Required fields are
`instance_id`, `repository_id`, a full `base_commit_full`, `eligible: true`, non-empty
`target_files`, non-empty `fail_to_pass`, and optional `pass_to_pass`.
Target files and G resources must be normalized repository-relative POSIX paths.

`--episodes` accepts JSON, JSONL or Parquet rows. Each row declares
`repository_id`, full `base_commit_full`, `task_ids`, `N`, `workspace_replicas`,
`validation_worker_multiplier`, `seed`, and non-empty `source_refs`. Stored `delta` and
`rho`, when present, are checked against values reconstructed from the tasks and H.

`--h-edges` accepts Graph H rows with `repository_id`, `task_i`, `task_j`, and
`shared_target_files`. Every selected-task pair is recomputed and matched exactly.

`--interaction` is a JSON object using this contract:

```json
{
  "schema": "pact.confirmatory-interaction/v1",
  "status": "FROZEN",
  "weight_policy": {
    "name": "team-approved-policy-name",
    "version": 1,
    "normalization": "document the exact normalization",
    "truncation": "document caps or none",
    "collision_policy": "document same-resource weights",
    "independent_of_h": true
  },
  "source_artifacts": [
    {"path": "relative/or/absolute/evidence.parquet", "sha256": "..."}
  ],
  "repositories": [
    {
      "repository_id": "owner/name",
      "revision": "40-character-commit",
      "default_collision": 1.0,
      "collision": {},
      "windows_disjoint": true,
      "edges": [
        {
          "left": "src/a.py",
          "right": "src/b.py",
          "weight": 0.4,
          "evidence_types": ["COCHANGE"],
          "evidence_refs": ["cochange_edges.parquet:logical-row-id"],
          "evidence_timestamp": "2025-01-01T00:00:00Z",
          "cutoff_timestamp": "2026-01-01T00:00:00Z",
          "future_leakage": false
        }
      ]
    }
  ]
}
```

Allowed evidence types are `IMPORT`, `CALL`, `COCHANGE`, and `COVERAGE`. COCHANGE
requires `windows_disjoint: true`. Source files are re-hashed, and their hashes may not
equal the task or H artifact hashes. Every episode must contain at least one selected
off-diagonal G edge with one of these evidence types. A positive same-file collision
default alone is structural bookkeeping and is not accepted as independent G evidence.

## Run

From the repository root after installing the project:

```powershell
python -m pact_artifact.data.confirmatory `
  --tasks artifact/data/confirmatory_inputs/tasks.parquet `
  --episodes artifact/data/confirmatory_inputs/episodes.parquet `
  --h-edges artifact/data/interaction_graph_v1/benchmark_sampling/task_overlap_edges.parquet `
  --interaction artifact/data/confirmatory_inputs/interaction_weights.json `
  --parameters artifact/configs/parameters.yaml `
  --protocol docs/DATA_FLOW_FINAL.md `
  --code-revision <40-character-commit> `
  --output-root artifact/data/confirmatory_v1 `
  --shards 4
```

Primary runs accept only `N` in `{4, 8, 16, 32}`. `--allow-scaling-n64` opens the
optional N=64 gate, but topology size limits still apply.

The output directory must be absent or empty. The compiler never replaces an existing
run. On success it contains:

- `manifests/*.json`;
- `manifest_index.jsonl`;
- `shards/shard-*.txt`;
- `freeze_report.json`;
- `freeze_lock.json`.
