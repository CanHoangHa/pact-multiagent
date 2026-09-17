# Pilot manifest payload v6

Git tracks the compact pilot metadata in this directory: compile report, lock, manifest
index, four shard lists and this README. The 1,080 deterministic gzip files under
`manifests/` are generated payloads and are intentionally ignored by Git.

Obtain `pilot_manifests_v6_bundle.zip` from the data maintainer. From the repository
root, verify the ZIP against `artifact/data/pilot_manifests_v6_bundle.sha256`, then run:

```powershell
Expand-Archive A:\path\to\pilot_manifests_v6_bundle.zip artifact\data -Force
```

After extraction, `artifact/data/pilot_manifests_v6/manifests/` must contain 1,080
`.json.gz` files. Verify every `pilot_lock.json.outputs` SHA-256 entry before dispatch.

These files carry `evidence_class=pilot`. They are inputs for the method-blinded pilot,
not confirmatory evidence and not benchmark results. Run each shard with
`--pilot-blinded --resume`; the runner fails before execution when PuLP/CBC is absent.
Do not inspect raw trace/CSV outcomes until the method-blinded summary is recorded and
the one-time pilot expansion gate has been applied.
