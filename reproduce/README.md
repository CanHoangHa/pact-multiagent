# PACT replication tooling

This directory is the implementation owned by the reproduction-tooling stream.
It does not assemble benchmark payloads and never modifies an immutable package.

Metadata handoffs created under an older proposed schema are first received
immutably and normalized into the current intake view:

```powershell
uv run python reproduce/normalize_intake_metadata.py `
  --archive A:\Downloads\pact-repro-metadata-handoff-v0.zip `
  --expected-sha256 2411a5b119a7ddf1758d9d1c4261e06606fb4b044f69f740ed0e2b6858076557 `
  --output-root A:\workspace\pact\replication-intake\metadata-handoff-v0-2411a5b1
```

Known release identities can then be filled from checksum-bound release ZIPs.
Nested ZIP notation uses `outer.zip!entry.zip`; extraction is limited to the
manifest index, runlists, release descriptors and cell-plan locks and occurs in
a disposable temporary directory:

```powershell
uv run python reproduce/enrich_intake_proposal.py `
  --proposal-root A:\workspace\pact\replication-intake\metadata-handoff-v0-2411a5b1\normalized `
  --output-root A:\workspace\pact\replication-intake\metadata-handoff-v0-2411a5b1\enriched-v3-archives `
  --release-archive "primary-r2=A:\path\confirmatory_v6_active_v5_runtime_r2.zip" `
  --release-archive "ablation-core-r2=A:\path\complete-kit.zip!confirmatory_v6_active_v5_ablation_core_r2.zip" `
  --release-archive "established-baseline-r1=A:\path\established-r1.zip"
```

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

Person 3 follows `PERSON3_CLEAN_ROOM.md`. A completed analysis tree can be
checked again without rerunning analysis via:

```bash
python reproduce/compare_reproduction_output.py \
  --package-root /replication/package-rc1 \
  --actual-root /replication/reproduced-rc1 \
  --report /replication/reports/comparison.json
```

## Closure archive intake

Receive each operator archive into an immutable intake directory before using
it in `RAW_AVAILABILITY.json`. The inspector checks the canonical runlist,
expected raw/method counts, and (when requested) the identity header of every
raw trace. A missing operator-transmitted checksum is recorded separately from
content verification and must not be represented as transport verification.

```bash
python reproduce/intake_closure_archive.py \
  --archive /intake-candidate/shard-02.zip \
  --output-root /replication-intake/closures/established-baseline-r1/shard-02 \
  --package-lock /replication-intake/metadata/enriched/PACKAGE_LOCK.proposed.json \
  --release-package /release/confirmatory-v6-established-baseline-exploratory-r1.zip \
  --family-id established-baseline-r1 \
  --shard 02 \
  --scan-event-identities
```

When raw traces were intentionally deleted after a completed run, verify the
released CSV, journal and deletion seal instead:

```bash
python reproduce/intake_results_closure.py \
  --archive /intake-candidate/primary-shard-03-results.zip \
  --output-root /replication-intake/closures/primary-r2/shard-03 \
  --package-lock /replication-intake/metadata/enriched/PACKAGE_LOCK.proposed.json \
  --release-package /release/confirmatory_v6_active_v5_runtime_r2.zip \
  --family-id primary-r2 \
  --shard 03
```

This path verifies all CSV identities and cell keys, journal/CSV counts, and
the hashes recorded by the deletion seal. It produces
`JOURNAL_CSV_ONLY`; it never pretends that deleted raw traces are available.

Apply only verified receipts to a new derived proposal; never modify the prior
proposal in place:

```bash
python reproduce/apply_closure_receipts.py \
  --proposal-root /replication-intake/metadata/enriched-v3 \
  --output-root /replication-intake/metadata/enriched-v4 \
  --receipt-root /replication-intake/closures/established-baseline-r1/shard-01 \
  --receipt-root /replication-intake/closures/established-baseline-r1/shard-02
```
