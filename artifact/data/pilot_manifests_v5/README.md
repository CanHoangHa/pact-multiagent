# Pilot manifest payload v5 — superseded

Do not dispatch this version. The 1,080 manifest payloads remain structurally valid,
but `pilot_compile_report.json` in the distributed ZIP used CRLF while the tracked Git
copy uses LF, so its byte checksum cannot pass after a clean checkout. Use v6, which
also binds the blinded-summary, resume, solver and resource-smoke hardening.

Git tracks the compact pilot metadata in this directory: the compile report, lock,
manifest index, and four shard lists. The 1,080 files under `manifests/` are generated
binary payloads and are intentionally ignored by Git.

Obtain `pilot_manifests_v5_bundle.zip` from the data maintainer, then extract it from
the repository root with:

```powershell
Expand-Archive A:\path\to\pilot_manifests_v5_bundle.zip artifact\data -Force
```

After extraction, `artifact/data/pilot_manifests_v5/manifests/` must contain 1,080
`.json.gz` files. Compare the ZIP's SHA-256 with
`artifact/data/pilot_manifests_v5_bundle.sha256` before running a shard.

These files are `evidence_class=pilot`. They are inputs for the method-blinded pilot,
not confirmatory evidence and not benchmark results.
