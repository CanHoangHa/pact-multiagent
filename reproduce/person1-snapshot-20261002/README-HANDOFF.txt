PACT Person 1 metadata snapshot — 2026-10-02

Tooling identity:
  branch: feat/reproducibility-tooling
  commit: e83b4bde079ef1fd4f6f4fef8e8c1e2910be8f19

Contents:
  source-proposed/  Exact proposed control files copied from the 15 GB staging tree.
  normalized-base/ Mechanical conversion to the current shard_contracts schema.
  enriched/        Derived proposal enriched from canonical Primary, Ablation Core,
                   and Established release packages using the current tooling.
  receipts/        Seven verified immutable intake receipts.
  reports/         Intake, validation, missing-input, and tooling reports.

The large payload is intentionally not duplicated in this metadata handoff. Its
paths, sizes, and SHA-256 values are recorded in the proposed artifact manifest.

Expected verifier result for enriched/ is INCOMPLETE, not INVALID. Remaining
missing identities are the canonical Log-linear R2 package/image, nine operator
closures, and the final submission source tree identity.

README-HANDOFF.txt is part of this snapshot and is included in SHA256SUMS.txt.
No checksum entry in this handoff refers to an absent file.
