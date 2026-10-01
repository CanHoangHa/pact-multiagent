# PACT replication tooling

This directory is the implementation owned by the reproduction-tooling stream.
It does not assemble benchmark payloads and never modifies an immutable package.

## Verification phases

`intake` validates a proposed identity lock while missing inputs are still being
collected. Exit code `3` means incomplete, not scientifically invalid.

```powershell
./reproduce/verify_package.ps1 `
  -PackageRoot C:\pact-replication\package-staging `
  -Phase intake `
  -Report C:\pact-replication\reports\intake-verification.json
```

`final` requires `PACKAGE_LOCK.json` with status `LOCKED`, all four family
identities, 16 raw-availability records, an exhaustive artifact manifest, and
`SHA256SUMS.txt`. It hashes every payload and streams canonical released CSVs
to check cell identities, counts, methods, duplicates and non-finite values. It
also verifies each Docker TAR's archive, OCI manifest and config digests.

```powershell
./reproduce/verify_package.ps1 `
  -PackageRoot C:\pact-replication\package-rc1 `
  -Phase final `
  -Report C:\pact-replication\reports\rc1-verification.json
```

Exit codes are stable: `0` PASS, `2` invalid/tampered, `3` incomplete/missing,
and `4` usage/environment error. Reports must be written outside the package.

## Analysis reproduction

After final verification passes, the analysis wrapper resolves only allowlisted
roles from `ARTIFACT_MANIFEST.json` and calls repository-owned analysis scripts.
Use `-DryRun` first to inspect the exact commands.

```powershell
./reproduce/reproduce_analysis.ps1 `
  -PackageRoot C:\pact-replication\package-rc1 `
  -OutputRoot C:\pact-replication\reproduced-rc1 `
  -SourceRoot A:\workspace\pact-multiagent `
  -DryRun
```

Required analysis roles are four each of `primary_episode_csv`,
`core_ablation_episode_csv`, `log_linear_episode_csv`, and
`log_linear_cell_plan_lock`; one `runtime_protocol`; and at least one
`workload_archive`. It also requires the four expected summary/report roles so
the run ends in a semantic PASS/FAIL instead of merely generating files.
Established-baseline analysis is added when four
`established_extension_metadata` entries and one
`established_selection_lock` are present; their parent directories become the
four batch roots and selector root.

The normative tolerance rules are in `comparison-policy-v1.json`. Raw absence
is reported independently from capabilities: CSV/journal may support analysis
reproduction, while raw replay requires `RAW_COMPLETE` evidence.
