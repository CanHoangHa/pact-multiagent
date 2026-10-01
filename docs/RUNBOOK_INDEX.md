# Runbook status index

This index is the submission-facing authority for runbook status. A version
suffix alone does not establish that a runbook is current. Every execution must
also pass the release, source, image and checksum gates in the selected runbook.

## Status vocabulary

- **active**: the current instructions for that release family.
- **superseded**: retained for audit only; do not dispatch or resume from it.
- **historical/audit-only**: documents a completed or earlier protocol and is
  not a current dispatch instruction.

## Active runbooks

| Release family | Runbook | Status note |
| --- | --- | --- |
| PACT full-grid price ablation core R2 | [PowerShell](CONFIRMATORY_V6_ABLATION_CORE_R2_RUNBOOK.md) / [Ubuntu](CONFIRMATORY_V6_ABLATION_CORE_R2_RUNBOOK_UBUNTU.md) | Active for the PACT ablation family. This is not the ALNS/DGLS extension. Verify the exact release and image identity before use. |
| Log-linear exploratory sensitivity R2 re-release | [Ubuntu](CONFIRMATORY_V6_LOG_LINEAR_SENSITIVITY_R2_RERELEASE_UBUNTU.md) | Active replacement for log-linear R1. Exploratory; never describe it as confirmatory evidence. |
| Established-baseline exploratory R1 | [PowerShell/materialization](ESTABLISHED_BASELINE_EXPLORATORY_R1_RUNBOOK.md) | Active contract for the stratified PACT-ALNS-DGLS extension. Use the separately checksummed operator handoff for the frozen image and release package. |

## Superseded runbooks

The superseded documents are retained under
[`docs/archive/runbooks/`](archive/runbooks/README.md). They must not be used to
dispatch or resume a current release.

## Historical and audit-only runbooks

| Scope | Runbook | Status note |
| --- | --- | --- |
| Confirmatory primary runtime R2 | [PowerShell](../CONFIRMATORY_V6_RUNTIME_R2_RUNBOOK.md) / [Ubuntu](../CONFIRMATORY_V6_RUNTIME_R2_RUNBOOK_UBUNTU.md) | Historical operator record for the frozen primary release. Retained at the repository root to preserve existing handoff paths. |
| Active-v5 pilot | [Pilot runbook](ACTIVE_V5_PILOT_RUNBOOK.md) | Pilot/audit-only after the confirmatory release was frozen. |
| Production-G freeze | [Freeze runbook](PRODUCTION_G_FREEZE_RUNBOOK.md) | Historical data-freeze procedure, not a benchmark dispatch instruction. |

## Safety rules

- Never mix output from different release families, image identities or source
  revisions.
- Never use a superseded runbook merely because its files are still present.
- Do not add shard-level outcomes to this index while analysis is blinded.
- If the operator handoff and this index disagree, stop and resolve the
  provenance mismatch before running anything.
