# V7 staging review — 2026-10-02

This review preserves the original staging ZIP. It does not promote the
proposal to RC1 or certify experiment outcomes.

## Read-only ZIP audit

```bash
python reproduce/review_staging_archive.py \
  --archive /path/package-staging-v7.zip \
  --report /path/outside-package/v7-review.json
```

The default mode streams every manifested payload to check SHA-256, size and
ZIP CRC without extracting it. `--metadata-only` checks structure and declared
checksums but explicitly reports zero verified payload bytes. Neither mode
runs benchmark cells, imports code supplied inside the ZIP, or changes the ZIP.
Exit codes: 0 byte review only; 2 integrity error; 3 incomplete; 4 input/environment
error. No exit code constitutes clean-room or RC1 acceptance.

## Findings to address in a new derived staging version

- A full streamed run checked all 115 manifested files (18,939,181,931 bytes).
  Their SHA-256 and sizes matched, and ZIP CRC reads completed. The overall
  review nevertheless returned `INVALID` because of the extra file below;
  byte matches are not evidence of analysis or execution reproduction.
- The V7 byte review found one unmanifested file:
  `artifact/scripts/__pycache__/verify_runtime_image_archive.cpython-314.pyc`.
  An exhaustive allowlist must reject this. Exclude generated Python caches
  from the next staging version and regenerate its manifest/checksum list;
  do not modify the received V7 archive or the original operator closures.
- The manifest does not expose the analysis roles required by the current
  `reproduce_analysis.py`: workload archive, four log-linear locks, established
  metadata/selector, and expected summaries. Some inputs may exist inside
  nested release archives; that is not equivalent to resolving them through
  the current allowlisted role interface. Bind canonical extracted views or
  implement checksum-bound nested-role resolution before claiming analysis PASS.
- `smoke_contract`, `full_rerun_contract`, and final submission tree identity
  remain open. No smoke subset is selected by this review.
- `README-HANDOFF.txt` still identifies staging v5, and some status inventories
  and `PACKAGE_LOCK.unresolved_blockers` retain earlier unresolved statements.
  Reconcile them against current receipts without treating populated fields
  alone as proof of verification.
- Three staging-migration scripts import `upgrade_person1_staging`, which is
  not supplied in V7. Supply it if those scripts are intended to be runnable;
  otherwise label the scripts audit-only, not reproduction entry points.

## Ownership and remaining gates

Person 1 owns derived staging/allowlist updates and canonical evidence intake.
Person 2 owns evaluated Established rows and the contract-bound smoke/full
entry points. The new ZIP review tool does not duplicate those pending scripts.
Final source identity waits for approved paper/tooling merges. Actual analysis,
smoke, paper build, and independent clean-room reports must come from real runs,
not from metadata or unit-test success.
