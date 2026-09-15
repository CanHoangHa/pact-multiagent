# Dataset provenance and labels

The acquisition pipeline follows `Proposal/PLAN.md` section 2 and the registered design in
`Proposal/main.pdf` section 5.1.

## Commands

From the repository root after installing the package:

```powershell
python -m pip install -r requirements-data.txt
python -m pact_artifact.data.fetch_all --output-root artifact/data/raw
python -m pact_artifact.data.audit --raw-root artifact/data/raw --metadata-root artifact/data/metadata
python -m pact_artifact.data.repair_travistorrent --raw-root artifact/data/raw --output-root artifact/data/normalized --metadata-root artifact/data/metadata
```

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
