# Runtime Protocol Separation Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add an explicit runtime contract and read-only validation path while preserving all existing confirmatory inputs byte-for-byte.

**Architecture:** Add immutable runtime specification and stable seed derivation, thread them through adapter/runner/trace identity, and keep manifest seed/order as named legacy provenance. Add full read-only manifest validation and a confirmatory execution guard.

**Tech Stack:** Python, dataclasses, SHA-256, pytest, existing JSON/JSONL/Parquet codecs.

**Spec:** `docs/superpowers/specs/2026-09-16-runtime-protocol-separation-design.md`

## Global Constraints

- Do not modify or regenerate the 1,029 confirmatory manifests, their index, H, G, D_i/A_i, or `parameters.yaml`.
- Do not execute allocation methods against the 1,029 confirmatory manifests.
- Do not invent final seed counts, order policy, gamma policy, or ILP settings.
- New runtime code must fail clearly when a required RuntimeRunSpec is absent.
- All checks against confirmatory artifacts are read-only.

---

### Task 1: Runtime contract and deterministic seed derivation

**Files:**
- Create: `artifact/pact_artifact/coordination/runtime.py`
- Modify: `artifact/pact_artifact/coordination/contracts.py` only for shared type exports if required
- Test: `artifact/tests/test_runtime_protocol.py`

**Interfaces:**
- `RuntimeRunSpec` is frozen and validates protocol version, namespace, non-negative slot, valid task permutation, method ID, gamma, and solver settings.
- `derive_runtime_seed(namespace, episode_id, seed_slot, purpose, method_id=None) -> int` uses canonical UTF-8 SHA-256 domain-separated material.
- `activation_order_checksum(order) -> str` returns a canonical SHA-256 digest.

- [ ] Write failing tests for deterministic derivation, purpose/method separation, immutable spec, and invalid orders.
- [ ] Run `pytest artifact/tests/test_runtime_protocol.py -v` and observe expected missing-symbol failures.
- [ ] Implement the minimal frozen contract and helpers without reading files or Git state.
- [ ] Re-run the focused tests and verify pass.

### Task 2: Adapter and runner runtime override

**Files:**
- Modify: `artifact/pact_artifact/coordination/adapter.py`
- Modify: `artifact/pact_artifact/coordination/runner.py`
- Modify: `artifact/pact_artifact/coordination/contracts.py`
- Test: `artifact/tests/test_runtime_protocol.py`

**Interfaces:**
- `adapt(manifest, parameters, runtime_spec=...)` requires a runtime spec for the new path.
- `AllocationRunner(..., runtime_spec=...)` uses `runtime_spec.effective_seed` and runtime order.
- Legacy operation is explicit and separately named; the new protocol has no implicit manifest fallback.

- [ ] Add failing tests proving runtime seed replaces `manifest.seed`, runtime order replaces manifest order, and absent runtime spec fails.
- [ ] Run the focused tests and confirm failure is caused by current manifest consumption.
- [ ] Add runtime-spec validation and pass runtime order into `CoordinationInstance`.
- [ ] Change `RunBudget` and `RunIdentity` construction to use runtime values.
- [ ] Run focused runtime tests and existing adapter/runner tests.

### Task 3: Trace runtime identity

**Files:**
- Modify: `artifact/pact_artifact/coordination/trace/schema.py`
- Modify: `artifact/pact_artifact/coordination/trace/events.py`
- Modify: `artifact/pact_artifact/coordination/trace/writer.py`
- Modify: `artifact/pact_artifact/coordination/runner.py`
- Modify: `artifact/pact_artifact/coordination/evaluator.py` only for compatible field handling
- Test: `artifact/tests/test_runtime_protocol.py`

**Interfaces:**
- Trace identity distinguishes runtime seed, namespace, slot, activation-order checksum, effective parameter checksum, and legacy construction provenance.
- Existing input checksums remain present and unchanged.

- [ ] Write failing trace identity tests against a synthetic fixture.
- [ ] Run them and confirm missing runtime identity fields.
- [ ] Implement canonical runtime identity serialization and event metadata.
- [ ] Verify old synthetic trace readers remain compatible where schema compatibility is intended.

### Task 4: Confirmatory execution guard

**Files:**
- Create: `artifact/pact_artifact/coordination/confirmatory_guard.py`
- Modify: `artifact/pact_artifact/coordination/runner.py` or batch entrypoint at the narrowest call boundary
- Test: `artifact/tests/test_runtime_protocol.py`

**Interfaces:**
- Guard consumes the read-only confirmatory index and rejects matching manifest ID/checksum before method invocation.
- Synthetic and explicitly non-confirmatory manifests remain runnable.

- [ ] Write failing guard tests for a matching current confirmatory manifest and an allowed synthetic manifest.
- [ ] Run the tests and confirm the guard is absent.
- [ ] Implement a pure guard with no artifact mutation and invoke it before method execution.
- [ ] Run focused tests.

### Task 5: Full read-only confirmatory validator

**Files:**
- Create: `artifact/pact_artifact/data/benchmark/concurrent_swe/validate_confirmatory_manifests.py`
- Test: `artifact/tests/test_confirmatory_manifest_validation.py`

**Interfaces:**
- Validator reads the current index, shards, manifests, task pool, H node/edge files, production G, D/A artifacts, temporal report, and parameters file.
- It returns a report object and writes only to an explicitly supplied new report destination.
- It never imports or invokes allocation methods.

- [ ] Add fixture tests for checksum/index, task membership, H edge embedding, G closure, D/A topology, routability, parameter binding, evidence class, and leakage checks.
- [ ] Run the validator tests and observe failures for missing validator behavior.
- [ ] Implement read-only checks and structured failures.
- [ ] Run fixture tests and then run the validator against the 1,029 manifests without executing methods.

### Task 6: Provenance discrepancy report

**Files:**
- Create: `artifact/pact_artifact/data/benchmark/concurrent_swe/write_provenance_discrepancy.py`
- Test: `artifact/tests/test_confirmatory_manifest_validation.py`

**Interfaces:**
- Report records original task-pool report checksum, historical HEAD/MERGE_HEAD, current HEAD/status, and an explicit non-rewrite statement.
- It creates a new report only; it never updates the historical freeze artifact.

- [ ] Write failing tests for preserved historical values and current identity capture.
- [ ] Implement report generation with explicit source/output paths.
- [ ] Run tests and inspect only the new report output.

### Task 7: Documentation and verification

**Files:**
- Modify: `artifact/pact_artifact/coordination/README.md`
- Modify: `docs/PLAN.md` only if required to document compatibility semantics
- Test: existing coordination/runtime suites

- [ ] Document manifest legacy fields, RuntimeRunSpec ownership, seed derivation encoding, and the no-fallback rule.
- [ ] Run focused tests, coordination tests, read-only validator, and non-confirmatory synthetic pilot only.
- [ ] Hash all 1,029 manifest payloads and the index before/after verification.
- [ ] Run `git diff --check`.
- [ ] Report remaining protocol decisions and `READY_FOR_RUNTIME_FREEZE`.
