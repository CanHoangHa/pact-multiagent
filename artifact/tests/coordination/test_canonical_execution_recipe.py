from __future__ import annotations

import hashlib
import csv
import importlib.util
import json
import posixpath
import subprocess
import sys
from types import SimpleNamespace, ModuleType
import zipfile
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO / "reproduce"))
from build_rerun_contracts import build, write_contracts
from execute_release_recipe import LEGACY_RELEASE_TRACE_PROFILES, archive_members, docker_command, established_readiness_path, extract_inputs, load_text_member, persisted_plan, redacted_error, report_command, safe_relative, select_smoke, verify_result
from rerun_contract import _validate_contract


def test_unbound_templates_cannot_satisfy_final_contract(tmp_path):
    result = write_contracts(tmp_path / "contracts", source=REPO)
    assert result["status"] == "TEMPLATES_READY_FINAL_SOURCE_REQUIRED"
    assert all(file["role"] == "rerun_contract_template" for file in result["files"])
    with pytest.raises(ValueError, match="schema"):
        _validate_contract(build("smoke", None), kind="smoke", expected_commit="a" * 40)


@pytest.mark.parametrize("kind,total", [("smoke", 30), ("full", 1292760)])
def test_bound_contract_requires_execution_and_expected_counts(kind, total):
    contract = build(kind, "a" * 40)
    _validate_contract(contract, kind=kind, expected_commit="a" * 40)
    assert "--execute" in contract["steps"][0]["argv"]
    values = contract["postconditions"]["json_equals"][0]["values"]
    assert values["status"] == "EXECUTION_COMPLETED"
    assert values["expected_cells"] == total


@pytest.mark.parametrize("value", ["../x", "/x", "D:/x", "x\\y", "x/../y", "x//y"])
def test_unsafe_paths_rejected(value):
    with pytest.raises(ValueError):
        safe_relative(value)


def test_archive_case_collision_and_symlink_rejected(tmp_path):
    path = tmp_path / "bad.zip"
    with zipfile.ZipFile(path, "w") as bundle:
        bundle.writestr("a/A.json", "{}"); bundle.writestr("a/a.json", "{}")
    with zipfile.ZipFile(path) as bundle, pytest.raises(ValueError, match="duplicate"):
        list(archive_members(bundle))
    with zipfile.ZipFile(path, "w") as bundle:
        item = zipfile.ZipInfo("link"); item.external_attr = 0o120777 << 16
        bundle.writestr(item, "target")
    with zipfile.ZipFile(path) as bundle, pytest.raises(ValueError, match="symlink"):
        list(archive_members(bundle))


def test_immutable_archive_overlap_must_match(tmp_path):
    archives = []
    for number, content in enumerate((b"same", b"same", b"changed")):
        path = tmp_path / f"{number}.zip"
        with zipfile.ZipFile(path, "w") as bundle:
            bundle.writestr("artifact/data/frozen/lock.json", content)
        archives.append(str(path))
    target = tmp_path / "data"; target.mkdir()
    extract_inputs(archives[:2], target)
    assert (target / "frozen/lock.json").read_bytes() == b"same"
    with pytest.raises(ValueError, match="different content"):
        extract_inputs(archives[2:], target)


def test_smoke_is_outcome_independent_and_uses_actual_locked_controls(tmp_path):
    frozen = tmp_path / "frozen.zip"
    checksums = {}
    cells = []
    with zipfile.ZipFile(frozen, "w") as bundle:
        for episode, n in (("ep-a", 32), ("ep-b", 4), ("ep-c", 4)):
            data = json.dumps({"notes": {"overlap": {"N": n}}}).encode()
            name = f"artifact/data/confirmatory_v6_frozen/manifests/{episode}.json"
            checksums[name] = hashlib.sha256(data).hexdigest()
            bundle.writestr(name.removeprefix("artifact/data/"), data)
            for seed in (0, 2, 4):
                for rep in (0, 1):
                    cells.append(dict(manifest_id=episode, method_id="pact", gamma=1.0, seed_slot=seed, repetition_index=rep))
    lock = {"bundle": {"manifest_checksums": checksums}, "cell_plan": {"cell_keys": cells}}
    sample = select_smoke(lock, frozen, ["pact", "alns", "dgls"], established=True)
    assert len(sample) == 18
    assert {cell[0] for cell in sample} == {"ep-b"}
    assert {cell[3] for cell in sample} == {0, 2, 4}
    checksums["artifact/data/confirmatory_v6_frozen/manifests/ep-a.json"] = "a" * 64
    with pytest.raises(ValueError, match="differs"):
        select_smoke(lock, frozen, ["pact"], established=False)


def test_docker_dispatch_separates_config_digest_and_released_identity(tmp_path):
    image = dict(config_digest="sha256:config", execution_identity="sha256:manifest")
    step = dict(script="artifact/scripts/run_slice.py", argv=["--release", "unchanged.json"])
    command = docker_command(image, step, tmp_path, tmp_path / "gate", tmp_path / "outputs", tmp_path / "helpers")
    assert "PACT_EXECUTION_IMAGE=sha256:manifest" in command
    assert command[-4:] == ["sha256:config", step["script"], "--release", "unchanged.json"]
    assert "--read-only" in command and "--platform" in command


def test_established_dispatch_resolves_canonical_relative_runlist_from_its_directory(tmp_path):
    image = dict(config_digest="sha256:config", execution_identity="sha256:manifest")
    runlist_dir = "/workspace/artifact/data/confirmatory_v6_established_baseline_exploratory_r1/runlists"
    step = dict(
        script="../../../scripts/run_extension_baselines.py",
        argv=["--manifest-list", "shard-01.txt",
              "--parameters", "../../../configs/parameters.yaml"],
        container_workdir=runlist_dir,
    )
    command = docker_command(image, step, tmp_path, tmp_path / "gate", tmp_path / "outputs", tmp_path / "helpers")
    assert command[command.index("--workdir") + 1] == runlist_dir
    assert command[-len(step["argv"]) - 1:] == [step["script"], *step["argv"]]
    assert posixpath.normpath(posixpath.join(runlist_dir, "../../confirmatory_v6_frozen/manifests/ep-a.json")) == \
        "/workspace/artifact/data/confirmatory_v6_frozen/manifests/ep-a.json"


def test_persisted_execution_evidence_redacts_host_paths(tmp_path):
    command = ["docker", "run", "--mount",
               f"type=bind,source={tmp_path / 'private-user'},target=/outputs", "image"]
    persisted = report_command(command)
    assert str(tmp_path) not in " ".join(persisted)
    assert persisted[-2] == "type=bind,source=<HOST_PATH>,target=/outputs"
    error = subprocess.CalledProcessError(9, command)
    assert str(tmp_path) not in redacted_error(error, {tmp_path: "<OUTPUT_ROOT>"})
    assert redacted_error(error, {tmp_path: "<OUTPUT_ROOT>"}) == \
        "CalledProcessError: command exited with status 9"
    package = tmp_path / "private-user/package"
    plan = {"pilot_gate": str(package / "shared/gate.json"),
            "input_archives": [str(package / "shared/input.zip")],
            "images": [{"tar": str(package / "families/image.tar")}],
            "steps": []}
    serialized = json.dumps(persisted_plan(plan, package))
    assert str(tmp_path) not in serialized
    assert "<PACKAGE_ROOT>/shared/input.zip" in serialized


def test_established_readiness_requires_exact_authorized_runlist_path():
    manifest_id = "ep-00a71df3644e8718dd93a1ee"
    canonical = f"../../confirmatory_v6_frozen/manifests/{manifest_id}.json\n"
    assert established_readiness_path(canonical, manifest_id) == canonical.strip()
    with pytest.raises(ValueError, match="release-authorized"):
        established_readiness_path("", manifest_id)
    with pytest.raises(ValueError, match="release-authorized"):
        established_readiness_path(f"../../other/manifests/{manifest_id}.json\n", manifest_id)


def test_established_runlist_loader_uses_exact_canonical_member(tmp_path):
    archive = tmp_path / "release.zip"
    canonical = "artifact/data/release/runlists/shard-01.txt"
    with zipfile.ZipFile(archive, "w") as bundle:
        bundle.writestr(canonical, "../../confirmatory_v6_frozen/manifests/ep-a.json\n")
        bundle.writestr("artifact/data/release/selection/runlists/shard-01.txt", "decoy\n")
        bundle.writestr("artifact/data/readiness/runlists/shard-01.txt", "decoy\n")
    assert load_text_member(archive, canonical).startswith("../../confirmatory_v6_frozen")
    with pytest.raises(ValueError, match="canonical member"):
        load_text_member(archive, "artifact/data/release/runlists/shard-02.txt")


def test_incomplete_established_output_is_not_completion(tmp_path):
    (tmp_path / "extension-metadata.json").write_text(json.dumps(dict(status="completed", expected_cells=18, completed_cells=17)))
    step = dict(family_id="established-baseline-r1", expected_cells=18, selection=[["ep", "pact", 1, 0, 0]])
    with pytest.raises(ValueError, match="completion metadata"):
        verify_result(step, tmp_path)


def _legacy_smoke_output(root, family="primary-r2", *, release_column=False):
    profile = next(item for item in LEGACY_RELEASE_TRACE_PROFILES if item[0] == family)
    cell_family = {"primary-r2": "primary_gamma", "ablation-core-r2": "primary_ablation_core",
                   "log-linear-r2": "log_linear_exploratory"}[family]
    identity = dict(run_id="locked-run", execution_revision=profile[1], execution_image=profile[3],
                    cell_plan_family=cell_family, repo_tree_checksum="a" * 64,
                    cell_plan_checksum="b" * 64, manifest_list_checksum="c" * 64,
                    parameters_checksum="d" * 64, protocol_checksum="e" * 64,
                    release_checksum="f" * 64)
    step = dict(family_id=family, image_config_digest=profile[2], identity=identity,
                release_binding=dict(release_id="release-1", lock_checksum="1" * 64,
                                     result_schema_version="pact.result/v5"),
                selection=[["ep-1", "pact", 1.0, 0, 0]], expected_cells=1, output_csv="rows.csv")
    row = dict(identity, episode_id="ep-1", method="pact", seed="11", seed_slot="0", repetition_index="0",
               gamma="1.0", manifest_checksum="2" * 64, method_registry_checksum="3" * 64,
               activation_order_checksum="4" * 64, status="completed", modeled_social_cost="24.0")
    if not release_column:
        row.pop("release_checksum")
    with (root / "rows.csv").open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(row))
        writer.writeheader(); writer.writerow(row)
    (root / "smoke-report.json").write_text(json.dumps(dict(status="SMOKE_COMPLETED_NOT_SHARD_CLOSURE", completed_cells=1)))
    event = dict(identity, schema_version="2.0.0", runtime_protocol_version="runtime-confirmatory-v5",
                 episode_id="ep-1", method="pact", seed=11, seed_slot=0, repetition_index=0,
                 manifest_checksum="2" * 64, method_registry_checksum="3" * 64,
                 activation_order_checksum="4" * 64, seed_namespace="runtime-confirmatory-v5",
                 construction_seed=11, construction_activation_order_checksum="5" * 64,
                 cell_plan_id="plan-1", bundle_checksum="6" * 64, bundle_generation_revision="bundle-revision",
                 analysis_revision="analysis-revision", package_lock_checksum="7" * 64,
                 package_set_checksum="8" * 64, python_implementation="cpython", python_version="3.11",
                 solver_identity_checksum="9" * 64, release_id="release-1", lock_checksum="1" * 64,
                 lock_version=2, outcome="ok", failure_code=None, resources=[], task_id=None, action_id=None)
    if family != "primary-r2":
        event.update(inference_class="confirmatory" if family == "ablation-core-r2" else "exploratory_sensitivity")
    if family == "log-linear-r2":
        event.update(selection_identity_sha256="a" * 64, selection_lock_checksum="b" * 64)
    events = [dict(event, sequence=0, timestamp=0.0, event_type="episode_started",
                   metadata=dict(task_count=4, gamma=1.0, manifest_checksum="2" * 64, parameters_checksum="d" * 64)),
              dict(event, sequence=1, timestamp=1.0, event_type="episode_finished",
                   metadata=dict(status="completed", committed_tasks=4, system_cost_reference=24.0))]
    trace = root / "raw/locked-run/ep-1/pact/gamma-1/slot-0/rep-0/events.jsonl"
    trace.parent.mkdir(parents=True)
    trace.write_text("".join(json.dumps(item) + "\n" for item in events))
    return step, row, trace, events


@pytest.mark.parametrize("family", ["primary-r2", "ablation-core-r2", "log-linear-r2"])
def test_frozen_legacy_csv_release_is_proven_from_original_trace(tmp_path, family):
    step, _, trace, _ = _legacy_smoke_output(tmp_path, family)
    before = ((tmp_path / "rows.csv").read_bytes(), trace.read_bytes())
    assert verify_result(step, tmp_path) == 1
    assert before == ((tmp_path / "rows.csv").read_bytes(), trace.read_bytes())


@pytest.mark.parametrize("problem", ["release", "lock", "control", "cost", "status", "sequence",
                                     "identity_drift", "truncated", "after_finish", "missing_identity",
                                     "nan", "duplicate_field", "unknown_event", "new_inference"])
def test_legacy_release_trace_is_fail_closed(tmp_path, problem):
    step, _, trace, events = _legacy_smoke_output(tmp_path)
    if problem in {"release", "lock", "control", "missing_identity", "new_inference"}:
        for event in events:
            if problem == "release": event["release_checksum"] = "0" * 64
            elif problem == "lock": event["lock_checksum"] = "0" * 64
            elif problem == "control": event["seed_slot"] = 1
            elif problem == "missing_identity": event.pop("package_lock_checksum")
            else: event["inference_class"] = "exploratory_sensitivity"
    elif problem == "cost": events[-1]["metadata"]["system_cost_reference"] = 25.0
    elif problem == "status": events[-1]["metadata"]["status"] = "failed"
    elif problem == "sequence": events[-1]["sequence"] = 2
    elif problem == "identity_drift": events[-1]["release_checksum"] = "0" * 64
    elif problem == "truncated": events.pop()
    elif problem == "after_finish": events.append(dict(events[-1], sequence=2))
    elif problem == "nan": events[-1]["metadata"]["system_cost_reference"] = float("nan")
    elif problem == "unknown_event": events[-1]["event_type"] = "invented_event"
    text = "".join(json.dumps(item) + "\n" for item in events)
    if problem == "duplicate_field": text = text.replace('"sequence": 0', '"sequence": 0, "sequence": 0')
    trace.write_text(text)
    with pytest.raises(ValueError):
        verify_result(step, tmp_path)


@pytest.mark.parametrize("problem", ["unknown_producer", "missing_trace", "blank_column", "wrong_column", "unsafe_cell_path"])
def test_legacy_csv_cannot_bypass_release_identity_gate(tmp_path, problem):
    step, row, trace, _ = _legacy_smoke_output(tmp_path, release_column=problem.endswith("column"))
    if problem == "unknown_producer": step["image_config_digest"] = "sha256:" + "0" * 64
    elif problem == "missing_trace": trace.unlink()
    elif problem == "unsafe_cell_path": row["episode_id"] = "../ep-1"
    else: row["release_checksum"] = "" if problem == "blank_column" else "0" * 64
    with (tmp_path / "rows.csv").open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(row)); writer.writeheader(); writer.writerow(row)
    with pytest.raises((ValueError, FileNotFoundError)):
        verify_result(step, tmp_path)


def test_runtime_smoke_validates_full_authorization_before_executing_subset(tmp_path, monkeypatch):
    import runtime_smoke_cells
    requested = ["ep-b", "pact", 1.0, 0, 0]
    selection = tmp_path / "selection.json"
    selection.write_text(json.dumps({"cell_keys": [requested]}))
    calls = []
    args = SimpleNamespace(run_id="locked-run", output=str(tmp_path / "rows.csv"))
    cells = [dict(manifest_id=f"ep-{letter}", method_id="pact", gamma=1.0, seed_slot=0, repetition_index=0) for letter in "abc"]
    canonical = SimpleNamespace(
        parse_args=lambda _: args,
        _preflight_streaming_plan=lambda _: (calls.append("full_preflight") or (3, 0, [])),
        _active_release_binding=lambda _: SimpleNamespace(lock=SimpleNamespace(payload={})),
        _active_lock_projection=lambda _: {"cell_keys": cells},
        iter_execution_plan=lambda _: [(SimpleNamespace(episode_id=f"ep-{letter}"), None, "pact", tmp_path / letter, None) for letter in "abc"],
        _cell_key=lambda manifest, name, spec: (manifest.episode_id, name, 1.0, 0, 0),
        append_episode_row=lambda values, path: calls.append("append_evaluated_row"),
    )
    def run_cell(episode, name, trace_path, spec, *, run_id, cell_plan_lock):
        calls.append(trace_path.name)
        return SimpleNamespace(as_dict=lambda: {"method": name})
    canonical._run_missing_cell = run_cell
    module = ModuleType("scripts"); module.run_slice = canonical
    monkeypatch.setitem(sys.modules, "scripts", module)
    result = runtime_smoke_cells.run(["--selection", str(selection), "--report", str(tmp_path / "report.json"), "--", "ignored"])
    assert calls == ["full_preflight", "b", "append_evaluated_row"]
    assert result["full_authorized_cells"] == 3
    assert result["completed_cells"] == 1
    assert result["status"] == "SMOKE_COMPLETED_NOT_SHARD_CLOSURE"
    assert result["reportable_as_confirmatory"] is False
    selection.write_text(json.dumps({"cell_keys": [["unauthorized", "pact", 1.0, 0, 0]]}))
    with pytest.raises(ValueError, match="unauthorized"):
        runtime_smoke_cells.run(["--selection", str(selection), "--report", str(tmp_path / "other.json")])
    assert calls[-1] == "full_preflight"
