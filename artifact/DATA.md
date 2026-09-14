# Dataset provenance and labels

The acquisition pipeline follows the active protocol in `docs/PLAN.md` and retains the
original design in `docs/proposal/main.pdf` as historical provenance.

## Commands

From `artifact/`:

```powershell
python -m pip install -r requirements-data.txt
python -m pact_artifact.data.fetch_all --output-root data/raw
python -m pact_artifact.data.audit --raw-root data/raw --metadata-root data/metadata
```

The fetch is resumable: existing files are reused only after source size and available source MD5
checks pass. SHA-256 is always recorded. `--force` replaces cached assets; `--metadata-only` resolves
versions and planned assets without downloading them.

## Version contract

- SWE-Smith is pinned by the immutable Hugging Face Git revision.
- Merge-Bench is pinned by GitHub release ID and asset ID; the moving-looking `main` tag is not used as
  the scientific identity.
- TravisTorrent is pinned by Figshare article version, DOI version, and file ID.
- `data/metadata/raw_data_audit.json` is the commit-friendly lock/audit record for locally ignored raw
  bytes.

## Label contract

Raw bytes are immutable. Dataset-level labels describe role and proposal scope. Instance-level labels
are deferred until normalization and must follow `data/metadata/labeling_policy.json`; in particular,
missing values remain unknown rather than being guessed.

TravisTorrent is not a calibration input for the FSE static-allocation study. Decision
P1 in `docs/PLAN.md` freezes dimensionless declared delay coefficients instead. The
dataset remains available only for a future coding-benchmark extension that directly
measures execution time or CI consumption.

`data/metadata/validation_findings.json` records observed population mismatches against the proposal.
These findings must be reconciled before corpus sizes are generated into the manuscript.
