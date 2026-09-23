# Confirmatory data compiler

> **Active-path notice:** the post-gate production-G commands below are retained
> only as historical documentation. They are rejected by the CLI. The active
> pre-pilot path is `build_candidate_g40.py` → `write_candidate_g40_provenance.py`
> → `package_candidate_g40.py` → `write_candidate_g40_release.py`; after the
> method-blinded gate, `select_confirmatory_view.py` only slices ranks 1–20/1–40.

## Candidate preparation

Before freezing G or invoking this compiler, build the Frozen64 repository-level
split, within-repository continuous-density workload candidates, blinded search
stability evidence, and projected resource universe:

```powershell
python -m pact_artifact.data.confirmatory.preparation `
  --config artifact/configs/confirmatory_data_v1.json
```

The command is intentionally fail-closed and writes the versioned candidate root
declared by the config (currently `artifact/data/confirmatory_inputs_v6_candidate/`).
Its outputs remain
`CANDIDATE_NOT_FROZEN` while the decision record is
`PROPOSED_FOR_TEAM_FREEZE`; they are not benchmark results and cannot be promoted
by this command. Primary episodes contain only `N in {4, 8, 16, 32}`. The emitted
`resource_projection.parquet` is the bounded input for the independent Git
co-change G builder. `search_stability.parquet` is method-blind structural evidence;
it records the preregistered 4096 hard cap and the 2048/4096 stability evidence;
4096 is not represented as proof of a plateau.

Candidate preparation may emit multiple distinct task sets for each
`(repository,N)` at different positions in that repository/N's observed delta
range. `delta` drives this candidate coverage. `rho` is always retained as a
structural diagnostic but never breaks a delta-selection tie. If requested targets
collapse to the same observed delta, only one workload at that delta is retained and
the repository/N support is marked `DENSITY_SUPPORT_COLLAPSED` instead of being
silently presented as distinct density conditions.

Build candidate G only after the method-blinded pilot gate:

```powershell
python artifact/scripts/build_and_freeze_production_g.py `
  --phase candidate `
  --pilot-gate <pilot-expansion-decision.json>
```

This extractor scans ordinary ancestor commits, excludes the pinned base commit,
projects every commit to the selected resource universe before pair generation,
and computes exact co-change Jaccard weights. Primary G uses a 365-day lookback,
excludes merge commits and commits changing more than 100 files, and follows renames
backward at 50% similarity. It also emits separate 730-day and include-large
sensitivity Parquet files.

The v6 preparation registers the outcome-independent maximum ranking: five pilot,
twenty initial confirmatory, twenty preselected expansion repositories and fifteen
unused reserves. The gate materializes only the selected 20/40 confirmatory cohort;
pilot repositories never enter production G. After candidate audit and team approval
change both statuses to `FROZEN`, promotion is a separate command:

```text
python artifact\scripts\build_and_freeze_production_g.py --phase freeze --check-only
python artifact\scripts\build_and_freeze_production_g.py --phase freeze
```

The extractor still writes candidate evidence.  A separate verifier re-hashes every
input/output, checks the selected 20/40 repositories and every edge against the frozen resource
projection, rejects future evidence and only then emits
`interaction_weights_frozen.json` and `g_freeze_report.json`.

After the five-repository method-blinded pilot has produced its summary, apply the
registered expansion rules with:

```json
{
  "schema": "pact.method-blinded-pilot-summary/v1",
  "method_blinded": true,
  "pilot_repository_count": 5,
  "estimated_power_at_initial_repositories": 0.0,
  "monte_carlo_error_to_between_repository_variation": 0.0
}
```

```powershell
python artifact/scripts/run_pilot_gate.py `
  --decision-record docs/protocol/static_allocation_v1/decision_record.json `
  --summary <method-blinded-pilot-summary.json> `
  --output <pilot-expansion-decision.json>
```

The gate rejects winner/ranking/effect fields, decides only 20 versus 40 repositories
and 6 versus 12 activation seeds, checksum-binds all inputs and refuses overwrite.

## Pilot compilation

Pilot runs use the same manifest contract and runner as confirmatory runs, but they
must not cross the confirmatory freeze boundary. Compile only the repository-level
pilot partition with:

```powershell
python -m pact_artifact.data.confirmatory.pilot_compile `
  --tasks artifact/data/confirmatory_inputs_v5_candidate/selected_tasks.parquet `
  --episodes artifact/data/confirmatory_inputs_v5_candidate/episodes_pilot_candidate.parquet `
  --h-edges artifact/interaction_graph_v1/benchmark_sampling/task_overlap_edges.parquet `
  --interaction artifact/data/confirmatory_g_v5_candidate/interaction_weights_candidate.json `
  --parameters artifact/configs/parameters.yaml `
  --protocol docs/DATA_FLOW_FINAL.md `
  --code-revision <40-character-commit> `
  --output-root artifact/data/pilot_manifests_v5 `
  --shards 4
```

This path requires every episode row to declare `partition: pilot`, requires the G
specification to declare `status: CANDIDATE`, and labels every manifest
`evidence_class=pilot`. It emits `pilot_compile_report.json` and `pilot_lock.json`;
it never emits `freeze_report.json` or `freeze_lock.json`. PACT and every baseline
then consume the same `manifests/*` files or `shards/shard-*.txt` lists.
Pilot manifests use deterministic gzip (`manifests/*.json.gz`) because the generated
placement grids are highly repetitive; `run_slice.py` loads them transparently and
the lock binds the compressed bytes as well as each manifest's canonical checksum.

The generated `manifests/` payload is intentionally excluded from ordinary
Git history. Distribute the current versioned bundle separately and verify it
against its tracked `artifact/data/pilot_manifests_<version>_bundle.sha256` before
extraction. Bundles v5 and v6 are superseded. Bundle v5 hashed its compile report
before Git normalized CRLF to LF, while v6 predates the integrated runtime-cell
execution contract. Do not dispatch either bundle even though their manifest payloads
are intact. Use v7 for pilot execution.
Git retains the compile report, pilot lock, manifest index, shard lists, and
extraction instructions.

Relative paths inside a shard list are resolved from that list's directory, so a
shard can be run directly from the repository root:

```powershell
python artifact/scripts/run_slice.py `
  --protocol artifact/configs/runtime_protocol.yaml `
  --manifest-list artifact/data/pilot_manifests_v7/shards/shard-01.txt `
  --methods primary `
  --parameters artifact/configs/parameters.yaml `
  --run-id pilot-v7-shard-01 `
  --runs-root artifact/runs/pilot-v7 `
  --output artifact/results/pilot-v7-shard-01.csv `
  --resume `
  --pilot-blinded
```

The `primary` alias runs the same six methods—five baselines plus PACT—on every
manifest in the shard. Selecting `primary` or any set containing `ilp` now fails before
the first trace unless PuLP and the protocol-selected solver are runnable. Runtime v2
uses PuLP 3.2.1 with HiGHS 1.15.1. `--resume` validates every existing
trace and reuses only complete, identity-matching evidence; a partial, corrupt or
mismatched trace stops the whole batch before any missing pair runs. `--pilot-blinded`
is mandatory for pilot manifests and prints only aggregate progress, never method
names or outcome values. The runtime protocol expands each `(episode, method)` into
36 registered cells (six seed slots by six repetitions), and resume validation binds
every trace to that exact runtime cell.

Before assigning a shard, verify the distributed archive without extracting it:

```powershell
python artifact/scripts/verify_pilot_bundle.py `
  --bundle artifact/data/exports/pilot_manifests_v7_bundle.zip `
  --expected-sha256 a78ce04ffefd870b9067b99989a5fc4c5957630b2cc9cca1937545a1339ee561
```

Acceptance is `status=PASS`, 1,080 loaded/bound manifests, zero lock mismatches, LF-only
locked text, and disjoint shard sizes `[269,269,271,271]`. The machine-readable
pre-dispatch record is `docs/protocol/static_allocation_v1/PILOT_EXECUTION_READINESS.json`.

After all four primary CSVs are sealed, a results custodian—not a person making design
choices—creates the only pilot summary that may cross the blinding boundary:

```powershell
python -m pact_artifact.data.confirmatory.pilot_summary `
  --input artifact/results/pilot-v7-shard-01.csv `
  --input artifact/results/pilot-v7-shard-02.csv `
  --input artifact/results/pilot-v7-shard-03.csv `
  --input artifact/results/pilot-v7-shard-04.csv `
  --manifest-index artifact/data/pilot_manifests_v7/manifest_index.jsonl `
  --decision-record docs/protocol/static_allocation_v1/decision_record.json `
  --protocol artifact/configs/runtime_protocol.yaml `
  --output artifact/results/pilot-v7-method-blinded-summary.json
```

The command requires exactly the frozen six primary methods for every episode, pairs
the registered comparison within manifest, globally swaps its label orientation, and
never emits an observed mean, winner, ranking or method-labelled statistic. It reports
only conservative power under the registered 10% SESOI and stochastic Monte Carlo
error relative to between-repository variation. Do not open the raw CSVs or traces until
the summary has been recorded and the one-time pilot gate has been applied.

## Frozen compilation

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
      "independent_of_h": true,
      "zero_independent_edge_policy": "reject or retain_as_declared_control"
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
equal the task or H artifact hashes. By default every episode must contain at least one
selected off-diagonal G edge. A frozen policy may set
`zero_independent_edge_policy: retain_as_declared_control`; such episodes are retained
with an explicit control class and excluded from claims that require independent G
evidence. A positive direct same-file collision is labelled
`collision_only_no_independent_g_evidence`; only an episode for which the compiler
finds neither an independent edge nor positive direct collision is labelled
`zero_interaction_control`.

## Run

From the repository root after installing the project:

```powershell
python -m pact_artifact.data.confirmatory `
  --tasks artifact/data/confirmatory_inputs/tasks.parquet `
  --episodes artifact/data/confirmatory_inputs/episodes.parquet `
  --h-edges artifact/interaction_graph_v1/benchmark_sampling/task_overlap_edges.parquet `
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
