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
`frozen_inputs_archive`. It also requires the four expected summary/report roles so
the run ends in a semantic PASS/FAIL instead of merely generating files.
Established-baseline analysis requires four canonical
`established_episode_csv` files and the established `release_archive`. If the
operator closures contain only raw traces, create those CSVs with the canonical
evaluator first:

```bash
uv run python artifact/scripts/rebuild_established_baseline_rows.py \
  --closure 01=/intake/established-shard-01.7z \
  --closure 02=/intake/established-shard-02.zip \
  --closure 03=/intake/established-shard-03.zip \
  --closure 04=/intake/established-shard-04.zip \
  --package-lock /staging/PACKAGE_LOCK.proposed.json \
  --release-package /staging/established-release.zip \
  --frozen-inputs-archive /staging/confirmatory_v6_frozen.zip \
  --parameters /staging/parameters.yaml \
  --protocol /staging/runtime_protocol_v5.yaml \
  --output-root /new/established-evaluated \
  --analysis-output /new/established-evaluated/established_baselines.json
```

The replay validates every trace header against its shard contract and emits
exactly 4,374 canonical episode rows per shard (17,496 total).
Compressed 7z/TAR.GZ closures are expanded one shard at a time; reserve at
least 10 GiB in `--scratch-root`. The temporary expansion is removed after
each shard and the original closure is never modified.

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

## Smoke and full-rerun contracts

### Historical result/v5 CSV release proof

Primary r2, Ablation-core r2 and Log-linear r2 were produced by frozen
images whose CSV schemas omit `release_checksum`. The execution recipe
accepts this omission only for the exact family/source/config/execution-image
tuples listed in `LEGACY_RELEASE_TRACE_PROFILES`. A present but empty or wrong
CSV checksum is still rejected; unknown producers receive no compatibility
exception.

For each legacy row the recipe requires its newly executed, complete
`events.jsonl`, with a stable identity and contiguous sequence. It checks the
release checksum, descriptor ID and canonical lock checksum against the
verified release/lock pair, the full control key and CSV identity, and terminal
completion/cost against the evaluated row. No result or trace is rewritten.
The pinned historical Primary image predates `inference_class`; its original
schema-2 payload is validated without inserting that field. Other producers
retain current canonical event validation. This is release-provenance checking,
not a replacement metric evaluator or an alternate-optimum comparison policy.

Missing raw evidence fails this execution gate. Analysis-only reproduction of
previously released CSVs has a separate policy and is not upgraded to raw replay.
Tooling changes require a new clean source revision and newly bound package
contracts before another formal clean-room run. Do not modify an immutable RC
or describe a patched-source diagnostic against an old RC as clean-room PASS.

`rerun_smoke.py` and `rerun_full.py` never invent benchmark commands. The
final package must include one checksum-bound `smoke_contract` and one
`full_rerun_contract` using schema
`pact.replication-rerun-contract/v1`. Both commands are dry-run by default;
execution requires the explicit `--execute` flag:

```bash
uv run python reproduce/rerun_smoke.py \
  --package-root /replication/package-rc1 \
  --source-root /clean/pact-multiagent \
  --output-root /replication/smoke-rc1 \
  --report /replication/reports/smoke.json

uv run python reproduce/rerun_smoke.py \
  --package-root /replication/package-rc1 \
  --source-root /clean/pact-multiagent \
  --output-root /replication/smoke-rc1 \
  --report /replication/reports/smoke.json \
  --execute
```

The runner accepts only argument arrays (no shell strings), allowlists the
executable, enforces timeouts, writes outside the immutable package, and checks
the declared output postconditions. `rerun_full.py` has the same interface;
running it is optional for submission, but its contract must document the full
benchmark path.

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
