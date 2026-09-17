# Pilot manifest payload v7

Git tracks the compact metadata in this directory. The 1,080 deterministic gzip
manifests are distributed in `pilot_manifests_v7_bundle.zip` and remain ignored by
ordinary Git history.

This release supersedes v6. It is bound to merge revision
`be1021eab65b08d8508a69e0d2469739b8b871f0` and to the post-merge data/execution
protocol. Before use, verify the separately distributed ZIP against
`artifact/data/pilot_manifests_v7_bundle.sha256` and run
`artifact/scripts/verify_pilot_bundle.py`.

Every shard must be executed with the checked-in runtime protocol plus
`--pilot-blinded --resume`. Each `(episode, method)` expands to 36 runtime cells.
Do not inspect raw trace/CSV outcomes before the method-blinded summary and pilot gate
have been recorded.
