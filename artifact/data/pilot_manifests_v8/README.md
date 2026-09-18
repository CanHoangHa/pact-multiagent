# Pilot manifest payload v8

Git tracks the compact metadata in this directory. The 1,080 deterministic gzip
manifests are distributed in `pilot_manifests_v8_bundle.zip` and remain ignored by
ordinary Git history.

This runtime-confirmatory release carries the v7 manifest payload unchanged. It is
bound to merge revision
`be1021eab65b08d8508a69e0d2469739b8b871f0` and to the post-merge data/execution
protocol. Before use, verify the separately distributed ZIP against
`artifact/data/pilot_manifests_v8_bundle.sha256` and run
`artifact/scripts/verify_pilot_bundle.py`.

Every shard must be executed with `artifact/configs/runtime_protocol_v3.yaml` plus
`--pilot-blinded --resume`. ILP has one exact cell per episode; stochastic and runtime
methods retain the six-seed, six-repetition grid. The v7 payload remains frozen.
Do not inspect raw trace/CSV outcomes before the method-blinded summary and pilot gate
have been recorded.

Do not dispatch a shard until `artifact/scripts/resource_smoke_ilp_v3.py` reports
`PASS` in Linux Docker for the exact commit being distributed. The earlier checked-in
synthetic ILP report is diagnostic evidence only; it does not replace this public-path
smoke over four real pilot manifests.
