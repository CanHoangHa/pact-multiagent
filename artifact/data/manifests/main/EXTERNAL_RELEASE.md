# Candidate manifest release

The 9,261 candidate manifest JSON files are an immutable external input and
must not be committed to Git. Mount or copy them at:

```text
artifact/data/manifests/main/episode_manifests_candidate_v3_20260916/
```

Before any shard run, use the bounded handoff package and its preflight:

```powershell
python artifact/scripts/check_setup.py `
  --protocol artifact/configs/runtime_protocol.yaml `
  --require-solver `
  --package-manifest artifact/data/manifests/main/benchmark_package_highs_v1_20260917/package_manifest.json `
  --manifest-list artifact/data/manifests/main/runlists/shard-01.txt
```

The preflight checks the external index SHA-256
`8c8dc360012060300989a8ced7b21797e6341834a2768d7144df8be286ebfa34`, the
9,261 index rows, all indexed manifest paths and the two release reports.
`git check-ignore` must report the external release root; raw manifests are
never staged by `git add .`.
