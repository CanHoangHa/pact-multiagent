# Reproduction stream status

## Implemented

- Immutable package identity and raw-availability contracts.
- Separate `intake` and `final` verification phases with stable exit codes.
- Exact SHA-256/size verification and exhaustive allowlist enforcement.
- Four-family identity, method, shard and cell-count gates.
- Streaming released-row checks for duplicates, methods, identity and non-finite values.
- Frozen semantic comparison policy and JSON/CSV comparators.
- Cross-platform wrappers for verification and analysis reproduction.
- Analysis orchestration for primary, core ablation, log-linear and established baselines.
- Source-commit/clean-tree gate and expected-vs-reproduced summary comparison.
- Immutable raw and deletion-seal closure intake with derived proposal updates.
- Fresh-checkout, same-host tooling test completed successfully.
- Established-baseline raw replay to canonical episode CSV, including
  heterogeneous ZIP, nested TAR.GZ and 7z operator closures.
- Nested OCI-index verification with separate index, linux/amd64 manifest and
  config identities.
- Checksum-bound smoke/full rerun contract runners (dry-run by default).

## Blocked on package intake

The following cannot honestly be marked PASS until Person 1 supplies a locked
RC package:

- Running `verify_package --phase final` against the real payload.
- Running analysis reproduction and comparing released summaries.
- Independent-machine smoke execution.
- Final report with package SHA, elapsed time and resource usage.

No placeholder PASS report is generated for these blocked gates. The first
real candidate should be published as immutable `rc1`; any correction creates
`rc2` rather than mutating `rc1`.
