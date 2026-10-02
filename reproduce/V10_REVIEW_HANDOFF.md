# Staging V10 — PROPOSED_NOT_RC1

Branch: `feat/reproducibility-tooling`.
Base commit: `fec1fe856a34c7392a791b0aa7d7a4666703a5cb`.
Local fixes are **not committed or pushed**. This is not the final submission source.

## Completed

- Intake all four reference JSONs from the exact Git commit. Preserve their
  original bytes as historical references. Verify summary CSV SHA-256s against
  all four staged shards before accepting each family reference.
- Derive reporting-only copies with an explicit amendment record. Preserve
  statistical values, bootstrap settings, scope and analysis protocol identity.
  Label Log-linear exploratory according to its existing family lock.
- Reproduction applies the package reporting lock before manuscript rendering;
  original analyzer JSONs are retained as `.legacy.json` audit outputs.
- Allow input path relocation only in policy-allowlisted records with the same
  valid SHA-256. Metrics, other provenance, types and non-finite checks remain
  strict. This does not replace package file SHA verification.
- Fix historical exact-lock Log-linear analysis entry and frozen ZIP manifest
  parsing. Do not interpret freeze metadata JSON as workload episodes.
- Run focused regression tests: **50 passed**. `git diff --check`: PASS.
- Recompute complete Log-linear and Established analyses from staged CSVs:
  **semantic comparison PASS**, no differences. These are PRE-RC checks, not
  clean-room acceptance or execution reproduction.
- Re-run PACT reference validation: 139,968 Primary/Core reference cells and
  5,832 Log-linear overlapping cells agree; the reproduced report matches the
  committed reference report semantically.
- Deep proposal audit: 198 files / 18,978,381,812 bytes checked; all four image
  identities and 1,292,760 result rows checked; errors and warnings empty.

Original V8/V9 inputs, operator closure archives, CSVs, journals, experiment
locks and runtime image identities are unchanged.

## Still incomplete

Machine-readable intake is INCOMPLETE only for:

1. `submission_source.tree_sha256` and an approved final commit/source archive.
2. A `smoke_contract` bound to that final source.
3. A `full_rerun_contract` bound to that final source.

`rerun_smoke.py` and `rerun_full.py` already exist in the base commit. Missing
contracts are not missing scripts. Do not fill contracts with dummy steps or
mark smoke PASS without executing the intended canonical cells.

Remaining acceptance gates: Primary/Core full analysis comparison, full
table/figure reproduction, paper build, execution smoke and clean-room test.
No full benchmark rerun is requested or required merely by this handoff.

## Next action for the team

Review and commit the local tooling patch (including the untracked reporting
module, helpers and tests). Follow the repository's test requirement before
committing. Integrate the approved publication-ready manuscript and tooling,
then freeze the resulting approved source commit/tree/archive. Do not lock the
old `acc1b051` candidate simply because it is already recorded in the proposal.

Populate and validate the two execution contracts against that final source
and the existing runtime release/image identities. Run the pending acceptance
gates; publish immutable RC1 only after they pass. Tag only the accepted source.

## Evidence

External diagnostic files alongside the package:

- `v10-tooling-refresh.json`: final manifest/checksum and exact local source hashes.
- `v10-readiness-checked.json`: deep hashes, image and row audit.
- `v10-focused-tests-final.xml`: focused test results.
- `v10-small-analysis-final/report.json`: the two complete exploratory comparisons.
- `v10-pact-reference-reproduced.json`: fresh cross-family PACT agreement check.
- `v10-reference-intake.json`: initial reference provenance; subsequent tooling
  refresh is explicitly recorded, and the current receipt is inside the package.

V10 can be sent for team review now, labelled **PROPOSED_NOT_RC1**.
