# Dataset provenance and active scope

The acquisition code preserves the original proposal's dataset provenance, while the
active confirmatory protocol is the trace-driven static-allocation scope documented in
`docs/DATA_FLOW_FINAL.md`. Proposal files are historical provenance and do not override
the active scope.

## Commands

From the repository root after installing the package:

```powershell
python -m pip install -r requirements-data.txt
python -m pact_artifact.data.fetch_all --output-root artifact/data/raw
python -m pact_artifact.data.audit --raw-root artifact/data/raw --metadata-root artifact/data/metadata
python -m pact_artifact.data.repair_travistorrent --raw-root artifact/data/raw --output-root artifact/data/normalized --metadata-root artifact/data/metadata
```

The final confirmatory boundary is compiled separately:

```powershell
python -m pact_artifact.data.confirmatory --help
```

Its complete input contract is in
`pact_artifact/data/confirmatory/README.md`. It requires strict SWE-Smith tasks,
cross-checked Graph H edges, an independently frozen Graph G weight specification, the
frozen parameter file, and the active protocol checksum.

The fetch is resumable: existing files are reused only after source size and available source MD5
checks pass. SHA-256 is always recorded. `--force` replaces cached assets; `--metadata-only` resolves
versions and planned assets without downloading them.

## Version contract

- SWE-Smith is pinned by the immutable Hugging Face Git revision.
- Merge-Bench is pinned by GitHub release ID and asset ID; the moving-looking `main` tag is not used as
  the scientific identity.
- TravisTorrent is pinned by Figshare article version, DOI version, and file ID.
- The repaired TravisTorrent file is Figshare article `19314170` v1, file `34303124`,
  `final-2017-01-25.csv.gz`, with an expected SHA-256 recorded in the manifest.
- `data/metadata/raw_data_audit.json` is the commit-friendly lock/audit record for locally ignored raw
  bytes.

## Label contract

Raw bytes are immutable. Dataset-level labels describe role and proposal scope. Instance-level labels
are deferred until normalization and must follow `data/metadata/labeling_policy.json`; in particular,
missing values remain unknown rather than being guessed.

`data/metadata/validation_findings.json` records observed population mismatches against the proposal.
These findings must be reconciled before corpus sizes are generated into the manuscript.

## Active versus deferred datasets

- SWE-Smith plus pinned repository snapshots and approved Git/static evidence form the
  active confirmatory data path.
- Merge-Bench is retained for the deferred historical merge-conflict replay extension.
- TravisTorrent and controlled delay-pilot outputs are retained for a deferred empirical
  wall-clock calibration extension.
- `artifact/configs/parameters.yaml` contains declared dimensionless parameters for the
  active static study. They are not fitted from TravisTorrent and must not be described
  as seconds, CI minutes, or calibrated wall-clock delay.

## Current SWE-Smith static-allocation G audit (2026-09-16)

The current study follows `docs/PLAN.md` and `docs/HANDOFF.md`; the acquisition/proposal
references above are historical context. Interaction G is COCHANGE-only, with 1,135
resources and 16,170 edges across 64 repositories. Original graph bytes are preserved.

The original v2 promotion attempt remains **BLOCKED_PENDING_GIT_HISTORY_POLICY** and is
preserved as audit evidence under
`artifact/interaction_graph_v2/workload_revision_v2/cochange_graph_official_freeze_v1_20260916/`.
A separate official G release was rebuilt from the original DAG with
`git --no-replace-objects` at
`artifact/interaction_graph_v3/workload_revision_v3/cochange_graph_production_v3_dag_20260916/`;
it is PASS/FROZEN/NOT_RUN with the same 1,135 resources and 16,170 COCHANGE edges, and
zero future-ancestry evidence. Existing candidate metadata and all existing manifest
bytes remain unchanged; current v2/v3 manifests are still bound to the old G until a
future manifest release is explicitly built.

All 1,029 existing confirmatory-v3 G views match the preserved graph. Confirmatory
execution remains NOT_RUN. Input validation is not experiment evidence. The workstream
scope review is `docs/audits/2026-09-16-audit-v2-workload-data-scope.md`.
The independent H/D_i/A_i closure audit is
`artifact/interaction_graph_v3/workload_revision_v3/workload_input_closure_audit_v1_20260916/`.
