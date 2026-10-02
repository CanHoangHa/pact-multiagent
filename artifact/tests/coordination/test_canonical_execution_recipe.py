from __future__ import annotations

import hashlib
import importlib.util
import json
import sys
from types import SimpleNamespace, ModuleType
import zipfile
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO / "reproduce"))
from build_rerun_contracts import build, write_contracts
from execute_release_recipe import archive_members, docker_command, extract_inputs, safe_relative, select_smoke, verify_result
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


def test_incomplete_established_output_is_not_completion(tmp_path):
    (tmp_path / "extension-metadata.json").write_text(json.dumps(dict(status="completed", expected_cells=18, completed_cells=17)))
    step = dict(family_id="established-baseline-r1", expected_cells=18, selection=[["ep", "pact", 1, 0, 0]])
    with pytest.raises(ValueError, match="completion metadata"):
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
