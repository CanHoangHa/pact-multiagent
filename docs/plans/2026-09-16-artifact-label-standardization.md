# Artifact-label standardization plan

**Date:** 2026-09-16  
**Reference contract:** `origin/audit-v2` at `38c603068b515deeda7c08c679a61b937454408e`  
**Scope:** SWE-Smith trace-driven static allocation artifacts and the COCHANGE-only Interaction Graph release

## Decision

Do not use one overloaded `status` or `evidence_class` field to represent provenance, validation, freezing, or execution. Future artifact reports will use six orthogonal fields under a versioned label object:

```json
{
  "label_schema": "pact.artifact-labels/v1",
  "artifact_role": "source|derived|audit|release|manifest|pilot",
  "evidence_class": "builder_smoke|candidate|official|confirmatory|audit_only",
  "validation_status": "NOT_VALIDATED|PASS|FAIL|BLOCKED",
  "freeze_status": "UNFROZEN|FROZEN|SUPERSEDED",
  "execution_status": "NOT_RUN|RUNNING|COMPLETE|FAILED",
  "supersedes": []
}
```

`evidence_class` describes evidentiary maturity; `validation_status` describes a check result; `freeze_status` describes mutability; and `execution_status` describes runtime execution. `official` is reserved for a release whose inputs and independent closure audit passed. `confirmatory` is reserved for the frozen confirmatory workload/manifests. A frozen artifact may still have `execution_status=NOT_RUN`.

## Current inventory and mapping

| Artifact family | Current ambiguity | Normalized mapping for future sidecar |
|---|---|---|
| Task-pool freeze | `evidence_class=candidate`, `status=FROZEN_CANDIDATE` | `artifact_role=release`, `evidence_class=candidate`, `validation_status=PASS`, `freeze_status=FROZEN`, `execution_status=NOT_RUN` |
| Density episode workload | `evidence_class=candidate`, report `PASS` | `artifact_role=derived`, `evidence_class=candidate`, `validation_status=PASS`, `freeze_status=UNFROZEN`, `execution_status=NOT_RUN` |
| H source | legacy report/status vocabulary | `artifact_role=source`, `evidence_class=official` only after H closure audit; otherwise `candidate` |
| Dᵢ/Aᵢ source | `evidence_class=candidate`, build `status=PASS` | `artifact_role=derived`, `evidence_class=candidate`, `validation_status=PASS`, `freeze_status=UNFROZEN`, `execution_status=NOT_RUN` |
| G v2 production | `evidence_class=candidate` despite PASS temporal/build checks | retain historical sidecar as-is; map to `artifact_role=release`, `evidence_class=candidate`, `validation_status=PASS`, `freeze_status=UNFROZEN` |
| New raw-DAG G v3 | no previous canonical label | `artifact_role=release`, `evidence_class=official`, `validation_status=PASS`, `freeze_status=FROZEN`, `execution_status=NOT_RUN` |
| Candidate manifests v2/v3 | candidate release plus canonical/LF checksum distinction | `artifact_role=manifest`, `evidence_class=candidate`, `validation_status=PASS` or `FAIL` per byte/checksum axis, `freeze_status=FROZEN` only where explicitly frozen |
| Confirmatory manifests v2/v3 | frozen release, execution absent | `artifact_role=manifest`, `evidence_class=confirmatory`, `validation_status=PASS`, `freeze_status=FROZEN`, `execution_status=NOT_RUN` |
| Audit reports | `evidence_class=audit_only` mixed with `status` | `artifact_role=audit`, `evidence_class=audit_only`, `validation_status=PASS|FAIL|BLOCKED`, `execution_status=NOT_RUN` |
| Runtime/ILP pilots | report fields mix solver outcome and execution | `artifact_role=pilot`, `evidence_class=candidate`, `validation_status=PASS|FAIL`, `execution_status=COMPLETE|FAILED`; never promote performance to protocol evidence |

The mapping is descriptive only. It must not rewrite historical JSON, Parquet, manifest bytes, checksums, or confirmatory `NOT_RUN` state.

## Implementation steps

1. Inventory every JSON report and release manifest for the six fields, legacy values, schema version, input/output checksums, and supersession references. Include `artifact/interaction_graph_v1`, `artifact/interaction_graph_v2`, the new v3 G/audit directories, and runtime pilot directories.
2. Add a pure label validator in `artifact/pact_artifact/data/benchmark/` that rejects unknown enum values, overloaded `status`, missing execution state, and impossible combinations (`freeze_status=FROZEN` with mutable release claims, or `evidence_class=confirmatory` without frozen validation).
3. Add a sidecar normalizer that writes `<artifact>.labels.json` and a single supersession index. It must be append-only and refuse to overwrite a historical report or release directory.
4. Make new builders emit the canonical label object. Keep legacy top-level fields only as compatibility metadata, with explicit `legacy_mapping` and no silent interpretation.
5. Add cross-artifact checks: checksums bind the exact source/output files; `supersedes` is explicit; a new G release cannot claim manifest binding unless a new manifest release is produced; confirmatory execution remains `NOT_RUN`.
6. Update documentation and CI tests. Do not change `parameters.yaml`, task pool, episodes, H/Dᵢ/Aᵢ source files, existing G releases, candidate-v3 bytes, or confirmatory-v3 bytes as part of this migration.

## Acceptance criteria

- Every new report uses `pact.artifact-labels/v1` and all six axes.
- Historical artifacts remain byte-identical; normalization is visible through sidecars only.
- `candidate`, `official`, and `confirmatory` are not interchangeable.
- PASS validation, frozen lifecycle, and NOT_RUN execution are independently queryable.
- Compatibility paths are explicit and never fall back to `manifest.seed` or `manifest.activation_order` as runtime controls.
- `make test` and `git diff --check` pass before the label implementation is committed.
