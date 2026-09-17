# Runtime v2 integration supplement

`docs/DATA_FLOW_FINAL.md` is an immutable pilot-v7 compiler input. Its SHA-256 must
remain `eefd8085e389b9a01594f0af00b53340c465f52cdb86548e679ae09318b4eeda`.
This supplement records later execution hardening without invalidating that lock.

The post-pilot confirmatory decisions are maintained in
`docs/DATA_FLOW_FINAL_CONFIRMATORY_V2.md`. That versioned continuation may evolve
before its own freeze; it does not alter the immutable pilot-v7 protocol checksum.

## Integrated scope

- Frozen64 candidate/audit sampling frame, production COCHANGE-only G, 9,261
  candidate manifests, eight physical shards and four logical runlists.
- `runtime-confirmatory-v2`: the same six primary methods, four PACT ablations,
  six seed slots and six repetitions, with HiGHS 1.15.1 as the primary ILP backend.
- Pilot-v7 remains the five-repository method-blinded design pilot. Candidate-v3
  does not replace it and is not confirmatory evidence.
- Candidate-v3 JSON payloads are external (~8.45 GB). Git stores graph closure,
  index, runlists, package metadata and checksums only. On a runner, provision the
  payloads at their canonical Git-ignored path under
  `artifact/interaction_graph_v3/workload_revision_v3/episode_manifests_candidate_v3_20260916/`.
- Provision pilot-v7 payloads under the canonical Git-ignored
  `artifact/data/pilot_manifests_v7/manifests/` path and keep its distributable ZIP
  under `artifact/data/exports/`. No cross-checkout path is required.

## Execution hardening

- HiGHS runs in a supervised child process. `process_time_limit_seconds` can kill
  the process tree instead of trusting an in-process API call.
- Native HiGHS path/hash is recorded per run on Windows and Linux. The frozen
  identity contract binds package/library versions rather than a Windows-only DLL.
- `run_slice.py` performs a full fail-fast scan, then executes one cell at a time
  and streams rows to CSV. It no longer materializes a complete shard in memory.
- Resume validates all existing traces before a missing cell starts. Pilot manifests
  still require `--pilot-blinded`; method and outcome values are not printed.
- Package text is LF-normalized before hashing; verification is available through
  `artifact/scripts/verify_benchmark_package.py`.

## Gate order

1. Verify package integrity and solver identity.
2. Run the N=4/N=32, validation-worker-2x resource smoke below.
3. Run the five-repository pilot-v7 shards with `--pilot-blinded --resume`.
4. A results custodian creates the method-blinded summary and applies `pilot_gate`
   exactly once.
5. Only after team/mentor approval may a new compiler freeze confirmatory manifests
   and create `freeze_lock.json`. Full candidate shards remain audit-only.

## Commands delegated to the operator

From the repository root:

```powershell
python -m pip install -e ".[all]"
python artifact/scripts/verify_benchmark_package.py
python artifact/scripts/check_setup.py `
  --protocol artifact/configs/runtime_protocol.yaml `
  --require-solver
python artifact/scripts/run_resource_smoke_v2.py --resume
```

Docker alternative:

```powershell
docker compose -f docker/docker-compose.benchmark.yml build
docker compose -f docker/docker-compose.benchmark.yml run --rm benchmark `
  artifact/scripts/check_setup.py `
  --protocol artifact/configs/runtime_protocol.yaml `
  --require-solver
docker compose -f docker/docker-compose.benchmark.yml run --rm benchmark `
  artifact/scripts/run_resource_smoke_v2.py --resume
```

Do not run the four full candidate runlists until the resource smoke and blinded
pilot gate pass. The smoke writes only audit evidence under
`artifact/results/resource_smoke/runtime-v2/` and raw append-only traces under
`artifact/runs/resource-smoke/`.
