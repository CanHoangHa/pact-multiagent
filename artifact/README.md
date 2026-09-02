# PACT artifact

This artifact fetches the three public datasets used by the registered evaluation design without
mutating their raw contents. Every snapshot is stored beneath an immutable version directory and
accompanied by source metadata, SHA-256 checksums, licensing information, semantic labels, and the
proposal's planned curation rules.

Run from this directory:

```powershell
python -m src.data.fetch_all --output-root data/raw
```

To resolve and record versions without downloading the large assets:

```powershell
python -m src.data.fetch_all --output-root data/raw --metadata-only
```

`LATEST.json` is only a convenience pointer. Scientific runs must cite the immutable revision
directory and its `manifest.json`. Raw files must never be edited in place; later sampling and label
assignment belong under `data/curated/` with their own derivation manifest.

