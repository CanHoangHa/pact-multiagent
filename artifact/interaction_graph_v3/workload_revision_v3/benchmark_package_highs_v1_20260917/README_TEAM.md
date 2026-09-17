# Candidate shard handoff: HiGHS primary backend

This is an audit-only handoff package for the trace-driven static-allocation
benchmark. It is not confirmatory output. Confirmatory execution remains `NOT_RUN`.

The package includes the protocol, parameters snapshot, COCHANGE-only G inputs,
the 8 physical audit shards, 4 logical audit-v2 runlists, candidate index and a
candidate-only HiGHS pilot. The 9,261 manifest JSON files are an immutable external
release because they are about 8.45 GB; mount/copy the exact release root named in
`package_manifest.json` before running any shard.

From the repository root, after the candidate release is present:

```powershell
python -m pip install -e ".[all]"
python artifact/scripts/check_setup.py `
  --protocol artifact/configs/runtime_protocol.yaml `
  --require-solver `
  --manifest-list artifact/interaction_graph_v3/workload_revision_v3/audit_runlists/shard-01.txt
```

Replace `shard-01` with the assigned logical shard. Do not dispatch a complete
list yet. First select the frozen five-repository pilot subset, execute it with
`--pilot-blinded --resume`, and apply the checked-in pilot gate. Full candidate
shards are engineering/audit workloads only and may be assigned after the gate
and resource smoke pass. Do not edit manifests, parameters, runlists, protocol,
or method settings after observing results; preserve raw JSONL traces.

The four logical shards pair the eight physical files as `(00,04)`, `(01,05)`,
`(02,06)`, `(03,07)`. The source release is candidate evidence; shard execution
must remain labelled non-confirmatory until the separate confirmatory freeze gate
is opened.
