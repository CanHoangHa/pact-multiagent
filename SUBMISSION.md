# Submission entry points

This document provides repository navigation and frozen package identities for
submission preparation. It deliberately contains no shard-level outcomes and
does not unblind pilot, confirmatory or exploratory results.

## Manuscript

The team is reviewing `manuscript/main_revised_2.tex` as the submission
candidate. It has not been renamed to `main.tex`; canonical manuscript sign-off
is a separate review gate.

Build the candidate from the repository root:

```bash
cd manuscript
mkdir -p build
pdflatex -interaction=nonstopmode -halt-on-error -output-directory=build main_revised_2.tex
bibtex build/main_revised_2
pdflatex -interaction=nonstopmode -halt-on-error -output-directory=build main_revised_2.tex
pdflatex -interaction=nonstopmode -halt-on-error -output-directory=build main_revised_2.tex
```

Generated tables and figures are part of the manuscript build contract; do not
replace them with hand-entered values.

## Runbooks and evidence classes

Use [`docs/RUNBOOK_INDEX.md`](docs/RUNBOOK_INDEX.md) to select a runbook. The
submission currently distinguishes:

- confirmatory primary runtime R2: frozen historical evidence;
- PACT ablation core R2: its own release family and runbook;
- log-linear sensitivity R2: exploratory;
- established-baseline R1 (`pact`, `alns`, `dgls`): stratified exploratory.

Do not generalize exploratory extensions as full-grid confirmatory evidence.

## External established-baseline package

The established-baseline payload is distributed outside Git. Verify all of the
following before use:

- tracked build sidecar:
  [`artifact/docker/extension-baselines-32f3f784.image.json`](artifact/docker/extension-baselines-32f3f784.image.json);
- image tag: `pact-multiagent:extension-baselines-32f3f784`;
- image ID: `sha256:a2a1b66cb4357720b1217ea42157f378946429964c60882e24cc118a9dd4d807`;
- image TAR SHA-256: `e161dd252da860f16303dc0296b206a40ae8c0d8a3969e6d049f8bd65879cf23`;
- source revision: `32f3f7840b25c08e612a64ba2fad4ccf9326119c`;
- release-set SHA-256: `0ca396ddb391394ea9ce9a0b4cfcb5eaa2c44af716ba2b01c84b62f73519b109`;
- frozen-data lock SHA-256: `23c3ea3474c9e0c9533ed82a9308f89a67795ca8acdd7d7d8954e0e01f412c8f`;
- selector identity: `d26aa7bf25115382b845c0f007ff32388ea3a3a491773f60c62b8d5cbe83119b`;
- selector lock SHA-256: `b75d75a85f6186b05ad801b7c60d659c913070a37f48e37ab8fc9b7ab785cb26`.

The `uv.lock` and `docker/Dockerfile.benchmark` input checksums in the image
sidecar are byte-level checksums of the CRLF checkout used for that build. Do
not LF-normalize those files and retain the same image metadata; a normalized
checkout requires a new image and provenance record.

The TAR, datasets, materialized release and run outputs are intentionally not
stored in Git. Operator handoffs and closure packages must carry their own
checksums. Image-build metadata is not proof that a shard completed.

## Reproduction and validation

- setup and common execution: [`artifact/README.md`](artifact/README.md);
- runbook status: [`docs/RUNBOOK_INDEX.md`](docs/RUNBOOK_INDEX.md);
- cleanup inventory:
  [`docs/submission/CLEANUP_INVENTORY.md`](docs/submission/CLEANUP_INVENTORY.md);
- tests: `make test`;
- whitespace/path sanity: `git diff --check`.

Before creating a submission tag, verify that the tracked tree is clean, the
paper builds in a clean checkout, every external package checksum matches and
all required shard closure packages have passed blinded integrity checks.
