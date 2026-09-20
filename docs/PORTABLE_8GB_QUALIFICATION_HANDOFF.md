# PORTABLE 8 GB Qualification Handoff

## Purpose

Collect bounded `PORTABLE qualification evidence` on an 8 GB host before any
decision to freeze the PORTABLE resource profile. This is an operational
qualification, not a scientific run, a full pilot, or the final freeze.

Gate B is prior state and is not reopened by this handoff. Do not change
runtime, calibration semantics, the resource contract, Docker design, or the
pilot protocol while executing it.

## Current Verified State

- Checkout: `feat/pilot-data-manifests`, `HEAD` and
  `origin/feat/pilot-data-manifests` at
  `bca9100edf6260dfa764d5463cd8e8efb7f2a34f`.
- `a07881e69d6132a95824718700fea385f1ec4f97` still resolves as a local commit
  object. No current branch or tag contains it. Its root tree is byte-identical
  to `bca9100...`: `825f2cd03c4c086834f3a3c611c05fdc80ba579a`.
- Calibration fixture version in code: `2026-09-20.v1`.
- Default three-worker plan identity: `42f0bac628093f3f6e9970c007edd2cf51a1714499a0b57ace00a8312c54b5f4`.
  The default plan contains four synthetic fixtures for each of workers 1, 2,
  and 4; it is not itself the requested three-block experiment.
- Resource contract: `artifact/configs/resource_contract_portable.json`.
  Current state is `profile=PORTABLE`, `outer_workers=1`,
  `calibration_state=NOT_CALIBRATED`; current contract identity is
  `0f3adeeae7a72789265f565d42684551609067acd66c14cd8627595f0f09a730`.
- The repository does not contain a checked-in `artifact/results/resource_calibration`
  result set. The reported current-host result that workers=4 is the strongest
  candidate therefore remains prior evidence to review, not independently
  reproduced by this note.
- The qualified image is described as
  `pact-multiagent:benchmark-highs-v2` with reported identity
  `sha256:3f8bde3b5e0b13fd5c30b392ac552a2e8d68bf4d02fb3cd8c6516949fcfc4ff0`.
  The local Docker socket was not accessible during this inspection, so the
  digest type and local image presence remain unverified.

## Dataset / Fixture Requirement

No external research dataset is needed. Use only the repository-local synthetic
fixtures implemented in
`artifact/pact_artifact/coordination/calibration_fixtures.py`:

- `golden_small` (ORDINARY)
- `calibration_large_graph` (LARGE_GRAPH)
- `calibration_ilp` (ILP_CONSTRUCTION)
- `calibration_trace_io` (TRACE_IO)

Required inputs are the checked-out config/golden assets. Do not substitute
SWE-smith, Merge-Bench, TravisTorrent, or pilot data.

## What Has Already Been Done

- The bounded calibration harness and fixture worker are present.
- The canonical fixture command is
  `python -m pact_artifact.cli calibrate --execute-fixtures`.
- Worker candidates are restricted by the harness to 1, 2, and 4; REFERENCE
  remains outer_workers=1.
- The PORTABLE contract is intentionally still uncalibrated. This handoff does
  not freeze or edit it.

## Unresolved Provenance Questions

1. Publish or otherwise make `a07881e...` reachable by an unambiguous ref if it
   is the authoritative calibration provenance. A minimal option is a tag such
   as `calibration-a078` pointing at that exact commit. Do not rewrite history
   or force-push for this purpose.
2. Inspect the sender image and determine whether the reported `sha256:3f8b...`
   is the Docker Image ID, a RepoDigest, a manifest digest, a config digest, or
   another identity. Do not assume `RepoDigests` contains it.
3. Establish a reproducible transfer path for the exact image. Until a canonical
   registry path exists, `docker save`/`docker load` is the minimal candidate.
4. Verify the receiver's loaded image against the sender evidence. Do not
   rebuild on the 8 GB host and call it the qualified image without proving
   identity equivalence.
5. The current-host three-block result and any prior image evidence must be
   attached to the final pre-pilot code/image review; they are not supplied by
   this checkout as a complete result bundle.

## What The Next Owner Must Do

1. Start from a clean checkout of the final pre-pilot code state. Record exact
   `HEAD`, branch/ref, `git status`, and the tree comparison for `a07881e...`
   and `bca9100...`.
2. Resolve commit provenance and image provenance before running the screen.
3. Transfer the exact qualified image, then record sender and receiver
   `docker image inspect`, `docker version`, and `docker info` outputs.
4. Run the nine isolated conditions below. Use the canonical fixture command;
   do not introduce a new runner or new fixtures.
5. Validate every condition and preserve raw outputs/logs. Return the evidence
   for a bounded PORTABLE freeze decision; do not freeze it locally.

## 8 GB Qualification Shape

Each command runs the four fixtures for one worker condition. Use a distinct
`--fixture-root` and `--output` for every block/worker pair. The order is:

```text
block 1: workers 1, 2, 4
block 2: workers 2, 4, 1
block 3: workers 4, 1, 2
```

From the repository root, the nine command shapes are:

```bash
python -m pact_artifact.cli calibrate --execute-fixtures --profile PORTABLE --workers 1 --resource-contract artifact/configs/resource_contract_portable.json --fixture-root <out>/block-1-workers-1 --output <out>/block-1-workers-1/screening_result.json
python -m pact_artifact.cli calibrate --execute-fixtures --profile PORTABLE --workers 2 --resource-contract artifact/configs/resource_contract_portable.json --fixture-root <out>/block-1-workers-2 --output <out>/block-1-workers-2/screening_result.json
python -m pact_artifact.cli calibrate --execute-fixtures --profile PORTABLE --workers 4 --resource-contract artifact/configs/resource_contract_portable.json --fixture-root <out>/block-1-workers-4 --output <out>/block-1-workers-4/screening_result.json
python -m pact_artifact.cli calibrate --execute-fixtures --profile PORTABLE --workers 2 --resource-contract artifact/configs/resource_contract_portable.json --fixture-root <out>/block-2-workers-2 --output <out>/block-2-workers-2/screening_result.json
python -m pact_artifact.cli calibrate --execute-fixtures --profile PORTABLE --workers 4 --resource-contract artifact/configs/resource_contract_portable.json --fixture-root <out>/block-2-workers-4 --output <out>/block-2-workers-4/screening_result.json
python -m pact_artifact.cli calibrate --execute-fixtures --profile PORTABLE --workers 1 --resource-contract artifact/configs/resource_contract_portable.json --fixture-root <out>/block-2-workers-1 --output <out>/block-2-workers-1/screening_result.json
python -m pact_artifact.cli calibrate --execute-fixtures --profile PORTABLE --workers 4 --resource-contract artifact/configs/resource_contract_portable.json --fixture-root <out>/block-3-workers-4 --output <out>/block-3-workers-4/screening_result.json
python -m pact_artifact.cli calibrate --execute-fixtures --profile PORTABLE --workers 1 --resource-contract artifact/configs/resource_contract_portable.json --fixture-root <out>/block-3-workers-1 --output <out>/block-3-workers-1/screening_result.json
python -m pact_artifact.cli calibrate --execute-fixtures --profile PORTABLE --workers 2 --resource-contract artifact/configs/resource_contract_portable.json --fixture-root <out>/block-3-workers-2 --output <out>/block-3-workers-2/screening_result.json
```

Do not run a full pilot, Batch C, Docker rebuild, or cross-host speed
comparison. Evaluate stability and safety within the 8 GB host: worker scaling,
memory behavior, solver stability, and resource violations.

## Pass / Fail Signals

Before considering the evidence usable, check all of the following for all 9
conditions:

- fixture version, plan identity, and resource-contract identity match the
  qualified inputs;
- `completed_cells == 4`, `stopped_on_failure == false`, every cell is
  `completed`, and every `admission_failures` list is empty;
- effective worker count equals the requested worker count;
- no abnormal exit, invalid output, OOM, PID/resource exhaustion, or unexpected
  swap;
- CPU throttling is recorded accurately and is reviewed as a resource signal,
  not silently discarded;
- ILP has the expected solver status under the existing fixture contract and
  does not show solver degradation/failure;
- telemetry fields that are unavailable remain unavailable; they must not be
  interpreted as zero.

Any failed or ambiguous condition is a qualification failure until diagnosed
with preserved evidence. `output_valid=true` alone is not sufficient to promote
an ILP or resource condition.

## Evidence To Preserve

Keep, per sender and receiver where applicable:

- exact Git `HEAD`, branch/ref, `git status`, and commit/tree comparison;
- Docker image inspect output, Docker version/info, and the image transfer
  record;
- host OS, WSL/Docker backend, CPU topology, effective VM/Docker memory, swap,
  and cgroup version;
- fixture version, plan identity, resource-contract identity, and any qualified
  image identity;
- all 9 `screening_result.json` files, raw fixture outputs, and stdout/stderr
  or failure logs;
- solver status/diagnostics and telemetry payloads, including unavailable
  telemetry reasons.

## What Not To Do

Do not modify runtime, calibration, fixtures, methods, scheduler, resource
contract, release/provenance framework, or Docker build. Do not add worker
candidates or datasets. Do not rerun the pilot, run Batch C, push, tag, or
freeze PORTABLE without the final pre-pilot review. Do not stage unrelated dirty
files.

## Definition Of Done

The handoff is complete only when commit and exact-image provenance are resolved,
the receiver verifies the transferred image, all 9 conditions have passed the
checks above, and the complete evidence bundle is returned for the final
PORTABLE freeze decision. This does not itself authorize that freeze.

## Commands To Re-verify Current State

These commands are read-only checks; the calibration and Docker commands are
intentionally not run as part of this documentation task:

```bash
git rev-parse --show-toplevel
git rev-parse HEAD
git status --short --untracked-files=no
git branch -a --contains bca9100edf6260dfa764d5463cd8e8efb7f2a34f
git branch -a --contains a07881e69d6132a95824718700fea385f1ec4f97
git rev-parse a07881e69d6132a95824718700fea385f1ec4f97^{tree}
git rev-parse bca9100edf6260dfa764d5463cd8e8efb7f2a34f^{tree}
git show-ref --tags
PYTHONPATH=artifact python3 -c 'from pact_artifact.coordination.calibration import build_calibration_plan; print(build_calibration_plan().identity)'
PYTHONPATH=artifact python3 -c 'import json; from pact_artifact.coordination.resource_contract import resource_contract_from_payload; p=json.load(open("artifact/configs/resource_contract_portable.json")); c=resource_contract_from_payload(p); print(c.identity, c.calibration_state.value)'
docker image inspect pact-multiagent:benchmark-highs-v2 --format '{{json .}}'
docker version
docker info
```

## Checklist

- [ ] exact commit reachable
- [ ] exact qualified image identified
- [ ] image transferable
- [ ] receiver image verified
- [ ] 9/9 conditions executed
- [ ] 9/9 conditions validated
- [ ] provenance evidence collected
- [ ] result returned for PORTABLE freeze decision
