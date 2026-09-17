# Experiment Input Compatibility Design

## Goal

Make the PACT artifact runner usable for explicit local pilot/candidate experiments while preserving the audit-v2 contracts for provenance, parameter binding, evidence classes, and reproducibility.

## Current root causes

1. `EpisodeManifest.from_path()` reads every file as plain UTF-8, so the external pilot release's `.json.gz` manifests fail before validation.
2. Manifest-list entries are interpreted relative to the process working directory only; release lists need a deterministic resolver that supports both repository-root paths and paths relative to the list file.
3. Production `run_slice.py` rejects `evidence_class=pilot`, even though pilot execution is useful as a non-confirmatory trial.
4. The external pilot release binds to parameter file checksum `f241db...`, while the current repository parameter snapshot is `30fba9...`. This mismatch must remain a hard failure unless the caller supplies the exact bound snapshot.
5. Release and documentation paths contain mixed v2/v3/pilot terminology. A consistency scan is needed so stale references are found and corrected without rewriting provenance records.

## Design

### Manifest and path compatibility

- Read `.json` as UTF-8 text and `.json.gz` as UTF-8 bytes after gzip decompression.
- Add one shared manifest-path resolver. Absolute paths are accepted as-is. Relative paths are tried against the repository/process root first, then against the manifest-list parent; ambiguity or absence produces an actionable error.
- Use the resolver in both `run_slice.py` and `check_setup.py`, preserving existing repository-root runlists.

### Evidence-class policy

- Keep default production execution limited to `candidate` and `synthetic`.
- Add an explicit `--allow-pilot` opt-in to `run_slice.py` and `check_setup.py`.
- With the flag, `pilot` manifests may execute, but every trace/CSV retains `evidence_class=pilot` and downstream confirmatory analysis continues to reject it.
- Do not accept `confirmatory` through this opt-in; it remains governed by the confirmatory guard and frozen release requirements.

### Identity and version checks

- Keep parameter and protocol checksums strict; never coerce a pilot manifest to the current parameters.
- Add a read-only version/reference validator covering executable paths, release directory names, protocol version strings, and documented runlist targets.
- Treat immutable historical provenance files as evidence, not mutable configuration. The validator may report them as historical but must not rewrite their recorded paths or hashes.

### Tests and operational validation

- Add regression tests for plain/gzip manifests, list-relative paths, pilot opt-in/default rejection, and strict parameter mismatch.
- Add tests for the version/reference validator with one valid and one stale reference.
- Validate one external pilot manifest and one local candidate manifest through `check_setup.py`.
- Run focused tests and the full coordination/setup test set. Do not run the full benchmark as part of the code change.

## Non-goals

- No data regeneration, manifest rewriting, checksum bypass, or confirmatory freeze.
- No commit of the multi-gigabyte local graph/cache or `.pytest-temp-*` directories.
- No changes to PACT or baseline allocation semantics.
