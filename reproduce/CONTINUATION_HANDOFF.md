# Replication continuation handoff — PROPOSED_NOT_RC1

## Where to continue

Branch: `feat/reproducibility-tooling`.
Base HEAD: `fec1fe856a34c7392a791b0aa7d7a4666703a5cb`.
The supplied source overlay contains **uncommitted local changes**. No commit,
push, final source freeze, tag or RC publication was performed.

Use a clean checkout at this exact base before applying `tracked-changes.patch`
and copying files listed as untracked in `SOURCE_STATE.json`. Alternatively,
copy the complete `source/` overlay into that clean checkout. Do not overwrite
another person's dirty checkout. Review the diff before committing.

The large input package is the existing `package-staging-v10.zip`, SHA-256:
`487d26e9907573bacc7da1e11d16eda68fd91d81a57e4cc93270914678bcdffa`.
It is not repeated in this small ZIP and was not modified by this continuation.
No scientific CSV, journal, closure archive, release lock or image was changed.

## Verified work

- Full Primary/Core/Log-linear analysis and manuscript table/figure generation
  ran successfully (first command exit 0). Established analysis also exited 0.
- Semantic reference comparisons passed for Primary, Log-linear, PACT reference
  consistency and Established. **Core comparison failed**, as detailed below.
- `make test` with an explicitly scoped test selection: **51 passed**, zero
  failures/errors. This is not a claim of a full-suite pass.
- `git diff --check`: PASS.
- Lossless compact CSV storage reduces analysis memory without dropping fields,
  changing numeric text, filtering cells or changing statistical formulas.
- Smoke and full plans were built against actual V10 releases and exact TAR
  SHA/config/released execution identities: 30 and 1,292,760 cells respectively.
  **These were dry plans, not Docker execution.**
- The approved publication source ZIP passed all 22 internal source checksums;
  its contents were not edited. Compilation and visual review are unfinished.

## Remaining work, in order

### 1. Resolve the genuine Core reference discrepancy

See `reports/full-analysis/report.json` and the original/reproduced Core summaries.
Only these three compared values differ:

| Method | Historical reference | Current analyzer |
| --- | --- | --- |
| pact_no_prices | null | 0.6237376262373763 |
| pact_congestion_only | null | 0.12868713128687131 |
| pact_conflict_only | null | 0.12868713128687131 |

They are `holm_adjusted_p` fields. The current committed analyzer already applies
Holm to `CORE_ABLATION`/`ABLATION_CORE` (analysis.py, `_holm` and its scope branch).
The local compact-reader/reporting patches did not introduce this formula.
Preserve the historical reference and decide with the statistics/paper owner
whether the current source is the intended frozen analysis revision. If yes,
approve a new derived reference and record its provenance/amendment; otherwise
recover the exact historical analysis revision. **Do not ignore these fields,
widen tolerance or copy actual into expected just to manufacture a PASS.**

### 2. Finish the paper build in a clean output directory

Input publication ZIP SHA:
`9714d438715773f0e6ae8e75e6616e8bd80141650ba754be24f83e03f6db7ffb`.

```powershell
python reproduce/verify_publication_source.py --archive '<publication-source.zip>' --output-root '<new-paper-check-directory>'
```

This uses pdflatex/BibTeX/pdflatex/pdflatex without shell escape. Local MiKTeX
initially lacked binhex, psnfss, comment, enumitem, mathtools, placeins and upquote.
Those build dependencies were installed, and the package metadata was refreshed.
The last attempted compile still failed before the upquote installation; it has
not been rerun since that installation. No successful paper build is claimed.
Check unresolved references/citations, render the resulting PDF and inspect it
visually. Do not replace the approved paper with diagnostic generated fragments
without the paper owner's review.

### 3. Review and execute the proposed small wiring smoke

`execute_release_recipe.py` and `runtime_smoke_cells.py` are **candidate adapters**:
unit tests and actual-data dry planning passed, but compatibility with all four
historical image runners still needs live Docker validation. The host Docker
engine was started and reports 27.5.1; no image load or smoke run was performed.

The sample chooses the lexicographically first authorized N=4 manifest per family
in shard 01, using manifest identity/stratum only (no outcomes). Primary/Core/Log
use one authorized control with 6/4/2 methods. Established uses all six actual
locked controls and three methods (18 cells): the locked seed slots are **0,2,4**,
not the earlier prose suggestion 0,1,2. Total 30 cells. This is wiring smoke,
not stratified readiness, a throughput estimate or scientific evidence.

The runtime adapter verifies the full original plan before bounded execution;
it does not rewrite the release lock or claim full-shard closure. Established
uses its canonical readiness-list route. Reviewed source helpers are mounted
separately; canonical method implementations and budgets stay inside old images.
Preserve the config digest versus released execution identity distinction,
especially Primary's `bea6037...` config and `f37aa8ed...` release identity.

Missing execution dependency found in V10: the original pilot gate. Exact bytes
are included under `supplement/shared/pilot-v9-gate-decision.json`, SHA:
`837f8f23a0d7294a71733dd0a572d738a8bf7dde99eb265d01244459737f733b`.
Intake it into the NEXT proposal as role `frozen_pilot_gate` and regenerate that
proposal's manifest/checksums. Never mutate distributed V10 in place.

Explicit diagnostic command (never claim final clean-room acceptance):

```powershell
python reproduce/execute_release_recipe.py --package-root '<extracted-v10>' --kind smoke --diagnostic-proposal --pilot-gate-file '<pilot-v9-gate-decision.json>' --output-root '<new-smoke-output>' --execute
```

If an adapter fails, keep container logs and partial outputs; fix the adapter,
not the historical algorithms/budgets/locks. `EXECUTION_COMPLETED` means only
execution/identity/count/finite-objective checks. It deliberately does **not**
claim reference semantic comparison or final acceptance. Verify raw traces,
solver feasibility/proof and semantic comparison using the established policy.
The full entry point was dry-planned only. **Do not run the full benchmark on
this 8 GB laptop to finish this handoff.**

### 4. Review/commit/merge, then bind contracts and run RC clean-room

The two files under `contracts/` are explicitly unbound templates. They do not
count as `smoke_contract`/`full_rerun_contract` and cannot pass final validation.
After reviewing and merging tooling plus approved paper/Data Availability, select
the final submission commit, create/check its source archive and tree SHA-256,
then generate contracts from an exact clean checkout:

```powershell
python reproduce/build_rerun_contracts.py --source-root '<clean-final-checkout>' --submission-commit '<full-40-character-commit>' --output-root '<new-contract-directory>'
```

Intake the bound contracts with roles `smoke_contract` and `full_rerun_contract`.
The final recipe also requires the hash-bound pilot gate. Rerun final package
verification, analysis reproduction, paper build and execution smoke in a clean
RC checkout/directory. Only then issue immutable RC1 and the final tag. Full-rerun
support does not require executing 1,292,760 cells before the deadline.

## Quick message for the team

Đã bàn giao source overlay trên base fec1fe8 của feat/reproducibility-tooling;
chưa commit/push. Analysis và bảng/figure chạy xong, 4/5 reference khớp. Core lệch
đúng 3 Holm p-value (reference null, analyzer có số), cần người phụ trách thống kê
chốt reference/revision, không bỏ qua mismatch. Có adapter + template smoke/full
và pilot gate đúng SHA; adapter mới chỉ unit-test/dry-plan, chưa chạy Docker.
51 focused tests PASS. Tiếp theo: xử lý Core mismatch → build/QA paper → live
smoke → review/merge/freeze final source → bind contracts → clean-room RC1.
