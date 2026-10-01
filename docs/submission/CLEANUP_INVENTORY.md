# Pre-submission cleanup inventory

Inventory date: 2026-09-30 (Asia/Saigon)

Base branch and revision:

- branch: `origin/dev`
- revision: `a8d721858e55b3d14d408c4e70f725abc4200e23`
- tracked paths: 1,352
- logical tracked-tree payload: 437,755,653 bytes

This inventory was created before organizational cleanup. It contains no new
experiment result and does not inspect or report method outcomes.

## Cleanup boundary

Allowed in the cleanup change:

- organize runbooks with `git mv`;
- restore an already reviewed replacement runbook lost from the merged tree;
- add status/navigation documents;
- add narrow ignore rules for external payloads and local run output;
- update links affected by those organizational changes.

Explicitly excluded:

- algorithm, parameter, evaluator or result changes;
- changing the canonical manuscript without separate team sign-off;
- deleting TARs, checksums, audit artifacts or remote branches;
- rewriting Git history;
- reading or publishing blinded shard outcomes.

## Runbook inventory decisions

- `CONFIRMATORY_V6_ABLATION_CORE_R2_RUNBOOK*` remains active for the PACT
  ablation family. It is not an ALNS/DGLS runbook.
- `ESTABLISHED_BASELINE_EXPLORATORY_R1_RUNBOOK.md` remains active for the
  stratified PACT-ALNS-DGLS release contract.
- The log-linear R1 runbook explicitly declares itself superseded. Its reviewed
  R2 replacement was restored from revision `937a8e6` and indexed as active.
- Ablation R1 PowerShell and Ubuntu runbooks were moved to the audit archive;
  core R2 and log-linear R2 are their split replacements.
- Primary runtime R2 runbooks remain at their root paths to preserve existing
  handoff references, but are indexed historical/audit-only.

## Tracked and external confirmatory payloads

`artifact/data/confirmatory_v6_frozen` has no tracked files in the base tree and
is an external checksummed payload.

The following compact runtime-r2 files remain tracked and are intentionally not
covered by the broad payload ignore rules:

- `manifest_index.jsonl`;
- `releases/shard-01/release.json` through `shard-04/release.json`;
- `runlists/shard-01.txt` through `shard-04.txt`;
- `source_metadata.json`.

Only local `archives/` and `locks/` below runtime-r2 are ignored. Docker TARs,
the frozen dataset payload, materialized exploratory releases, readiness data
and resource-qualification output remain external to Git.

## Established-baseline image identity

The reviewed operator handoff is recorded without modification in
`artifact/docker/extension-baselines-32f3f784.image.json` and identifies:

- source revision: `32f3f7840b25c08e612a64ba2fad4ccf9326119c`;
- image ID: `sha256:a2a1b66cb4357720b1217ea42157f378946429964c60882e24cc118a9dd4d807`;
- TAR SHA-256: `e161dd252da860f16303dc0296b206a40ae8c0d8a3969e6d049f8bd65879cf23`;
- release-set SHA-256: `0ca396ddb391394ea9ce9a0b4cfcb5eaa2c44af716ba2b01c84b62f73519b109`.

The build sidecar records pre-dispatch state (`NOT_RUN`/`NOT_DISPATCHED`). It
must remain immutable build provenance. Completion belongs in a separate
closure/submission manifest, not in a retroactively edited image sidecar.

## Manuscript inventory

The tree currently contains `main.tex`, `main_revised_1.tex` and
`main_revised_2.tex`. No file is renamed or archived in this cleanup. A separate
review must first prove a clean build, resolve all bibliography/figure/table
inputs, find every reference to the revised filenames and compare the produced
PDF with the team-approved submission.

## Repository history and remote branches

Remote branch deletion is outside this cleanup. Branches must be checked for
the correct merge target, closed PR state and workflow/tag references before a
separate deletion operation.

## Validation status

Checks run from the cleanup worktree:

- Markdown links added or changed by the cleanup: PASS;
- canonical image sidecar JSON parse: PASS;
- ignore-rule probes: PASS (TAR/payload/output ignored; runtime release JSON
  and image sidecar remain eligible for tracking);
- `git diff --check`: PASS;
- runtime and algorithm code/config diff versus `origin/dev`: none;
- test-only compatibility changes are documented below;
- focused release-contract and established-baseline tests: PASS;
- `make test`: PASS (`1,890 passed, 153 skipped`).

A companion test-only fix updates the selected log-linear fixture to carry its
required `selection_identity`, marks the five real batch-lock tests POSIX-only,
and adds a Windows test proving that the runner still fails closed without
`fcntl`. Runtime and algorithm code are unchanged; the POSIX tests continue to
execute on the pinned Linux runtime.

The `main_revised_2.tex` candidate did not complete its clean MiKTeX build in
this environment: `pdflatex` stopped making progress while loading packages
before producing a PDF or BBL, and the cleanup process terminated only the two
processes it started. Therefore manuscript canonicalization remains unverified
and outside this change.
