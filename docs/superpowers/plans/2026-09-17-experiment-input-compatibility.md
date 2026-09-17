# Experiment Input Compatibility Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Enable explicit local pilot/candidate experiment runs with `.json` and `.json.gz` manifests, deterministic runlist path resolution, strict identity binding, and corrected operational version references.

**Architecture:** Keep manifest I/O and path resolution in the workload package so `run_slice.py` and `check_setup.py` share one contract. Add a narrow `--allow-pilot` opt-in at the CLI boundary; default production behavior remains candidate/synthetic-only and all downstream analysis continues to distinguish pilot evidence. Validate version references through a small operational checker and leave immutable provenance records untouched.

**Tech Stack:** Python 3.14, pytest, stdlib `gzip`/`pathlib`/`hashlib`, existing PACT coordination runner and YAML protocol loader.

**Spec:** `docs/superpowers/specs/2026-09-17-experiment-input-compatibility-design.md`

## Global Constraints

- `.json.gz` must decode as UTF-8 after gzip decompression; plain `.json` behavior must remain unchanged.
- Relative manifest paths must support repository-root runlists and list-relative release files without silently selecting an ambiguous path.
- `pilot` execution requires explicit `--allow-pilot`; `confirmatory` is never enabled by that flag.
- Parameter and protocol checksum mismatches remain hard failures.
- No manifest, graph, cache, or provenance file is rewritten by the compatibility layer.
- Do not stage or commit `interaction_graph_v2`, `interaction_graph_v3`, or `.pytest-temp-*` artifacts.
- Preserve the existing uncommitted edits in `artifact/tests/test_check_setup.py` and `artifact/tests/test_materialize_candidate_physical_shards.py`.

---

### Task 1: Add manifest decompression and shared path resolution

**Files:**
- Modify: `artifact/pact_artifact/coordination/workload/manifest.py:1-30,279-281`
- Test: `artifact/tests/coordination/workload/test_manifest.py`

**Interfaces:**
- Produces `resolve_manifest_path(raw_path, base_dir=None) -> Path` for CLI callers.
- `EpisodeManifest.from_path(path)` accepts plain JSON and gzip-compressed JSON based on the `.gz` suffix.

- [ ] **Step 1: Write failing tests**

```python
def test_from_path_reads_gzip_manifest(tmp_path):
    import gzip

    payload = make_manifest().to_json()
    path = tmp_path / "episode.json.gz"
    path.write_bytes(gzip.compress(json.dumps(payload).encode("utf-8")))

    loaded = EpisodeManifest.from_path(path)

    assert loaded.episode_id == payload["episode_id"]


def test_resolve_manifest_path_supports_list_relative_path(tmp_path):
    release = tmp_path / "release"
    manifests = release / "manifests"
    manifests.mkdir(parents=True)
    target = manifests / "episode.json"
    target.write_text(json.dumps(make_manifest().to_json()), encoding="utf-8")

    assert resolve_manifest_path("manifests/episode.json", base_dir=release) == target


def test_resolve_manifest_path_rejects_ambiguous_relative_path(tmp_path):
    base = tmp_path / "release"
    (base / "manifests").mkdir(parents=True)
    (tmp_path / "manifests").mkdir()
    (base / "manifests/episode.json").write_text("{}", encoding="utf-8")
    (tmp_path / "manifests/episode.json").write_text("{}", encoding="utf-8")

    with pytest.raises(ValueError, match="ambiguous manifest path"):
        resolve_manifest_path("manifests/episode.json", base_dir=base)
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `python -m pytest artifact/tests/coordination/workload/test_manifest.py -q`

Expected: FAIL because gzip is decoded as plain text and `resolve_manifest_path` does not exist.

- [ ] **Step 3: Implement the minimal loader and resolver**

```python
def resolve_manifest_path(raw_path: str | Path, *, base_dir: str | Path | None = None) -> Path:
    path = Path(raw_path)
    if path.is_absolute():
        return path
    candidates = [path]
    if base_dir is not None:
        candidates.append(Path(base_dir) / path)
    existing = []
    for candidate in candidates:
        resolved = candidate.resolve()
        if resolved.exists():
            existing.append(resolved)
    if len(existing) > 1 and existing[0] != existing[1]:
        raise ValueError(f"ambiguous manifest path {raw_path!r}: {existing}")
    if existing:
        return existing[0]
    raise FileNotFoundError(f"manifest path does not exist: {raw_path}")


@classmethod
def from_path(cls, path: str | Path) -> "EpisodeManifest":
    source = Path(path)
    raw = source.read_bytes()
    if source.suffix == ".gz":
        raw = gzip.decompress(raw)
    return cls.from_json(json.loads(raw.decode("utf-8")))
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `python -m pytest artifact/tests/coordination/workload/test_manifest.py -q`

Expected: all tests in the file pass.

- [ ] **Step 5: Commit**

```bash
git add artifact/pact_artifact/coordination/workload/manifest.py artifact/tests/coordination/workload/test_manifest.py
git commit -m "fix: support compressed manifests and release-relative paths"
```

### Task 2: Add explicit pilot opt-in to both execution CLIs

**Files:**
- Modify: `artifact/scripts/run_slice.py:75-175`
- Modify: `artifact/scripts/check_setup.py:55-180`
- Test: `artifact/tests/test_run_slice_protocol.py`
- Test: `artifact/tests/test_pilot_preflight.py`

**Interfaces:**
- Both CLIs accept `--allow-pilot`.
- `run_slice.build_execution_plan()` accepts `pilot` only when that flag is true.
- `check_setup.py` reports pilot manifests while retaining their evidence class and still fails parameter mismatch.

- [ ] **Step 1: Write failing tests**

```python
def test_run_slice_rejects_pilot_without_explicit_opt_in(tmp_path):
    manifest = write_pilot_manifest(tmp_path)
    args = parse_args([
        "--protocol", PROTOCOL_PATH,
        "--manifest", str(manifest),
        "--methods", "primary",
    ])

    with pytest.raises(ValueError, match="pilot.*allow-pilot"):
        build_execution_plan(args)


def test_run_slice_accepts_pilot_with_explicit_opt_in(tmp_path):
    manifest = write_pilot_manifest(tmp_path, parameters_file_checksum=load_parameters().file_checksum)
    args = parse_args([
        "--protocol", PROTOCOL_PATH,
        "--manifest", str(manifest),
        "--methods", "primary",
        "--allow-pilot",
    ])

    planned = build_execution_plan(args)

    assert planned
    assert planned[0][0].evidence_class == "pilot"


def test_check_setup_requires_opt_in_for_pilot(tmp_path):
    manifest = write_pilot_manifest(tmp_path)
    assert check_setup.main(["--protocol", PROTOCOL_PATH, "--manifest", str(manifest)]) != 0
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `python -m pytest artifact/tests/test_run_slice_protocol.py artifact/tests/test_pilot_preflight.py artifact/tests/test_check_setup.py -q`

Expected: the new pilot opt-in tests fail because the parser has no `--allow-pilot` and production planning rejects `pilot` unconditionally.

- [ ] **Step 3: Implement the explicit policy and path resolution**

Add `parser.add_argument("--allow-pilot", action="store_true", help=...)` to both CLIs. When reading `--manifest-list`, call `resolve_manifest_path(raw, base_dir=Path(list_path).parent)` and store the resolved path. In production planning use:

```python
allowed_evidence = {"candidate", "synthetic"}
if args.allow_pilot:
    allowed_evidence.add("pilot")
if manifest.evidence_class not in allowed_evidence:
    raise ValueError(
        "production run_slice accepts candidate/synthetic manifests by default; "
        "pass --allow-pilot for non-confirmatory pilot evidence"
    )
```

Use the same flag in setup reporting; never add `confirmatory` to `allowed_evidence`.

- [ ] **Step 4: Run focused tests**

Run: `python -m pytest artifact/tests/test_run_slice_protocol.py artifact/tests/test_check_setup.py -q`

Expected: all focused tests pass, including the pre-existing parameter and solver identity tests.

- [ ] **Step 5: Commit**

```bash
git add artifact/scripts/run_slice.py artifact/scripts/check_setup.py artifact/tests/test_run_slice_protocol.py artifact/tests/test_pilot_preflight.py
git commit -m "feat: allow explicit non-confirmatory pilot runs"
```

### Task 3: Add operational version/reference validation and correct stale pointers

**Files:**
- Create: `artifact/scripts/validate_version_references.py`
- Test: `artifact/tests/test_validate_version_references.py`
- Modify: `docs/HANDOFF.md`
- Modify: `docs/PLAN.md`
- Modify: `artifact/DATA.md`

**Interfaces:**
- `validate_version_references.py` exposes `validate(root: Path) -> list[str]` and a CLI returning 0 for valid operational references and 1 with one-line findings for stale references.
- Historical audit/provenance JSON and reports are excluded from mutation and are classified as historical input, not operational references.

- [ ] **Step 1: Write failing tests**

```python
def test_validator_accepts_current_operational_release(tmp_path):
    write_operational_docs(tmp_path, "artifact/interaction_graph_v3/workload_revision_v3")
    assert validate(tmp_path) == []


def test_validator_reports_v2_operational_pointer(tmp_path):
    write_operational_docs(tmp_path, "artifact/interaction_graph_v2/workload_revision_v2")
    findings = validate(tmp_path)
    assert any("interaction_graph_v2/workload_revision_v2" in item for item in findings)
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `python -m pytest artifact/tests/test_validate_version_references.py -q`

Expected: FAIL because the validator module does not exist.

- [ ] **Step 3: Implement the narrow operational checker**

Define the current operational release constants in one module:

```python
CURRENT_GRAPH_RELEASE = "artifact/interaction_graph_v3/workload_revision_v3"
OPERATIONAL_FILES = (
    Path("docs/HANDOFF.md"),
    Path("docs/PLAN.md"),
    Path("artifact/DATA.md"),
)
```

Scan only those operational files for release pointers. Ignore fenced historical evidence blocks and files below `artifact/interaction_graph_v2`, `artifact/interaction_graph_v3`, `artifact/mergebench_v2`, and `docs/reports` because they are recorded provenance. Return deterministic `path:line` findings for any operational v2 pointer or a missing v3 release pointer.

- [ ] **Step 4: Correct only operational references and run the validator**

Run: `python artifact/scripts/validate_version_references.py`

Expected: exit 0 and no stale operational pointer. Do not edit checksums, historical report paths, or external pilot provenance.

- [ ] **Step 5: Run tests**

Run: `python -m pytest artifact/tests/test_validate_version_references.py -q`

Expected: all validator tests pass.

- [ ] **Step 6: Commit**

```bash
git add artifact/scripts/validate_version_references.py artifact/tests/test_validate_version_references.py docs/HANDOFF.md docs/PLAN.md artifact/DATA.md
git commit -m "chore: validate operational release references"
```

### Task 4: Verify local pilot/candidate readiness without running the benchmark

**Files:**
- Modify: none unless a focused test exposes a regression
- Test: existing coordination/setup tests and local release probes

- [ ] **Step 1: Run focused compatibility tests**

Run: `python -m pytest artifact/tests/coordination/workload/test_manifest.py artifact/tests/test_run_slice_protocol.py artifact/tests/test_check_setup.py artifact/tests/test_validate_version_references.py -q`

Expected: exit 0. Existing user modifications in the two test files must remain present.

- [ ] **Step 2: Run the full coordination/setup test set**

Run: `python -m pytest artifact/tests/coordination artifact/tests/test_check_setup.py artifact/tests/test_run_slice_protocol.py -q`

Expected: exit 0 with no import or protocol failures.

- [ ] **Step 3: Preflight one local candidate manifest**

Run:

```powershell
python artifact/scripts/check_setup.py --protocol artifact/configs/runtime_protocol.yaml --require-solver --manifest artifact/interaction_graph_v2/workload_revision_v2/episode_manifests_candidate_v3_20260916/primary/0018c9de589e5e5165d916894e8bebc06b3624ad9dfc4df5db88b87995b287cc__primary.json
```

Expected: JSON contains `errors: []`, `evidence_class: candidate`, all six primary methods, and a passing CBC identity.

- [ ] **Step 4: Preflight one external pilot manifest with explicit opt-in**

Run:

```powershell
$Manifest = Get-ChildItem F:\Paper\pilot_manifests_v5\manifests -Filter *.json.gz | Select-Object -First 1 -ExpandProperty FullName
python artifact/scripts/check_setup.py --protocol artifact/configs/runtime_protocol.yaml --allow-pilot --manifest $Manifest
```

Expected: gzip parsing succeeds; if the required external parameter snapshot is not supplied, the only remaining expected failure is the strict `f241db...` parameter binding mismatch. This is an input-release issue, not a bypass to implement.

- [ ] **Step 5: Record readiness honestly**

Report separately: local candidate smoke is runnable; pilot v5 is runnable only after the exact parameter snapshot is supplied; no confirmatory result has been generated.
