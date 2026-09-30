from __future__ import annotations

import argparse
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from types import SimpleNamespace

import pytest


REPO_ROOT = Path(__file__).resolve().parents[3]
SCRIPT = REPO_ROOT / "artifact" / "scripts" / "materialize_confirmatory_active_v5_release.py"
SPEC = importlib.util.spec_from_file_location(
    "materialize_confirmatory_active_v5_release", SCRIPT
)
assert SPEC and SPEC.loader
module = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(module)


def test_configured_repo_root_works_from_shallow_mounted_path(tmp_path: Path) -> None:
    mounted_script = tmp_path / "tooling.py"
    shutil.copy2(SCRIPT, mounted_script)
    environment = dict(os.environ)
    environment["PACT_REPO_ROOT"] = str(REPO_ROOT)

    completed = subprocess.run(
        [sys.executable, str(mounted_script), "--help"],
        env=environment,
        capture_output=True,
        text=True,
        check=False,
    )

    assert completed.returncode == 0, completed.stderr
    assert "--release-root-reference" in completed.stdout


def _arguments(root: Path) -> argparse.Namespace:
    return argparse.Namespace(
        scope="primary",
        source_root=str(root / "source"),
        dataset_root=str(root / "dataset"),
        output_root=str(root / "runtime-r2"),
        release_root_reference="artifact/data/runtime-r2",
        runtime_output_root="/outputs",
        protocol=str(root / "artifact/configs/runtime_protocol_v5.yaml"),
        parameters=str(root / "artifact/configs/parameters.yaml"),
        image_digest=f"sha256:{'a' * 64}",
        bundle_generation_revision="b" * 40,
        analysis_revision="c" * 40,
        selection_root=None,
    )


def test_cli_requires_explicit_scope() -> None:
    with pytest.raises(SystemExit) as error:
        module._parser().parse_args(
            [
                "--source-root",
                "source",
                "--dataset-root",
                "dataset",
                "--output-root",
                "output",
                "--release-root-reference",
                "artifact/data/output",
                "--bundle-generation-revision",
                "b" * 40,
                "--analysis-revision",
                "c" * 40,
            ]
        )

    assert error.value.code == 2


def test_rejects_sensitivity_revision_for_primary_scope(tmp_path: Path) -> None:
    arguments = _arguments(tmp_path)
    arguments.sensitivity_release_revision = "r2"

    with pytest.raises(ValueError, match="only for log-linear-sensitivity"):
        module.materialize(arguments)


def test_materializes_disjoint_portable_release_without_overwrite(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(module, "REPO_ROOT", tmp_path)
    source = tmp_path / "source"
    for directory in (source / "archives", source / "runlists"):
        directory.mkdir(parents=True)
    (tmp_path / "dataset").mkdir()
    (tmp_path / "artifact/configs").mkdir(parents=True)
    (tmp_path / "artifact/configs/runtime_protocol_v5.yaml").write_text("protocol")
    (tmp_path / "artifact/configs/parameters.yaml").write_text("parameters")
    (tmp_path / "uv.lock").write_text("lock")
    (source / "manifest_index.jsonl").write_text("index\n")
    (source / "source_metadata.json").write_text(json.dumps({"schema": "source"}))
    for shard in module.SHARDS:
        (source / "archives" / f"manifests-shard-{shard}.zip").write_bytes(b"zip")
        (source / "runlists" / f"shard-{shard}.txt").write_text("rows\n")

    def records(*, shard_path: Path, **_: object) -> list[dict[str, str]]:
        shard = shard_path.stem.removeprefix("shard-")
        return [
            {"manifest_id": f"ep-{shard}-{index}", "path": f"m/{shard}-{index}.json", "sha256": "d" * 64}
            for index in range(972)
        ]

    lock_calls: list[dict[str, object]] = []

    def build_lock(**kwargs: object) -> dict[str, object]:
        lock_calls.append(kwargs)
        return {
            "schema": "pact.cell-plan-lock/v2",
            "lock_checksum": "e" * 64,
            "manifest_index_sha256": "f" * 64,
            "cell_plan_checksum": "1" * 64,
            "cell_count": 362,
            "cell_plan": {
                "provenance": {
                    "method_implementation_inventory_checksum": "4" * 64,
                }
            },
        }

    monkeypatch.setattr(module, "collect_manifest_records", records)
    monkeypatch.setattr(module, "build_lock", build_lock)
    monkeypatch.setattr(
        module,
        "write_lock",
        lambda path, payload: Path(path).write_text(json.dumps(payload)),
    )
    monkeypatch.setattr(
        module,
        "load_runtime_protocol",
        lambda _: SimpleNamespace(protocol_version="runtime-confirmatory-v5", checksum="2" * 64),
    )
    monkeypatch.setattr(
        module,
        "build_release_descriptor",
        lambda **_: {"release_checksum": "3" * 64},
    )
    monkeypatch.setattr(module, "validate_release_lock_pair", lambda *_, **__: None)
    monkeypatch.setattr(
        module,
        "contract_json_bytes",
        lambda payload: json.dumps(payload, sort_keys=True).encode(),
    )

    arguments = _arguments(tmp_path)
    summary = module.materialize(arguments)

    output = Path(arguments.output_root)
    assert summary["manifest_count"] == 3_888
    assert summary["release_count"] == 4
    assert len(lock_calls) == 4
    assert all(
        Path(call["output_path"]).as_posix().startswith("/outputs/results/")
        for call in lock_calls
    )
    assert all(call["machine"] == "runtime-r2" for call in lock_calls)
    assert all("runtime-r2" in str(call["run_id"]) for call in lock_calls)
    assert all(call["bundle_root"] == tmp_path for call in lock_calls)
    assert all(call["image_digest"] == arguments.image_digest for call in lock_calls)
    assert (output / "archives/manifests-shard-01.zip").read_bytes() == b"zip"
    assert (output / "runlists/shard-04.txt").read_text() == "rows\n"
    assert (output / "locks/shard-01/cell_plan_lock.json").is_file()
    assert (output / "releases/shard-04/release.json").is_file()
    assert json.loads((output / "release_set.json").read_text()) == summary

    with pytest.raises(FileExistsError, match="already exists"):
        module.materialize(arguments)


def test_materializes_ablation_core_scope_with_matching_run_machine_binding(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(module, "REPO_ROOT", tmp_path)
    source = tmp_path / "source"
    for directory in (source / "archives", source / "runlists"):
        directory.mkdir(parents=True)
    (tmp_path / "dataset").mkdir()
    (tmp_path / "artifact/configs").mkdir(parents=True)
    (tmp_path / "artifact/configs/runtime_protocol_v5.yaml").write_text("protocol")
    (tmp_path / "artifact/configs/parameters.yaml").write_text("parameters")
    (tmp_path / "uv.lock").write_text("lock")
    (source / "manifest_index.jsonl").write_text("index\n")
    (source / "source_metadata.json").write_text(json.dumps({"schema": "source"}))
    for shard in module.SHARDS:
        (source / "archives" / f"manifests-shard-{shard}.zip").write_bytes(b"zip")
        (source / "runlists" / f"shard-{shard}.txt").write_text("rows\n")

    manifests_by_shard: dict[str, set[str]] = {}

    def records(*, shard_path: Path, **_: object) -> list[dict[str, str]]:
        shard = Path(shard_path).stem
        manifest_ids = {f"ep-{shard}-{index:04d}" for index in range(972)}
        manifests_by_shard[shard] = manifest_ids
        return [
            {
                "manifest_id": manifest_id,
                "path": f"m/{manifest_id}.json",
                "sha256": "d" * 64,
            }
            for manifest_id in sorted(manifest_ids)
        ]

    monkeypatch.setattr(
        module,
        "collect_manifest_records",
        records,
    )
    lock_calls: list[dict[str, object]] = []
    monkeypatch.setattr(
        module,
        "build_lock",
        lambda **kwargs: lock_calls.append(kwargs)
        or {
            "schema": "pact.cell-plan-lock/v2",
            "lock_checksum": "e" * 64,
            "manifest_index_sha256": "f" * 64,
            "cell_plan_checksum": "1" * 64,
            "cell_count": 139_968,
                "cell_plan": {
                    "provenance": {
                        "method_implementation_inventory_checksum": "4" * 64,
                    }
                },
        },
    )
    monkeypatch.setattr(
        module,
        "write_lock",
        lambda path, payload: Path(path).write_text(json.dumps(payload)),
    )
    monkeypatch.setattr(
        module,
        "load_runtime_protocol",
        lambda _: SimpleNamespace(
            protocol_version="runtime-confirmatory-v5", checksum="2" * 64
        ),
    )
    monkeypatch.setattr(
        module, "build_release_descriptor", lambda **_: {"release_checksum": "3" * 64}
    )
    monkeypatch.setattr(module, "validate_release_lock_pair", lambda *_, **__: None)
    monkeypatch.setattr(
        module,
        "contract_json_bytes",
        lambda payload: json.dumps(payload).encode(),
    )

    arguments = _arguments(tmp_path)
    arguments.scope = "ablation-core"
    arguments.output_root = str(tmp_path / "runtime-ablation-core")
    arguments.release_root_reference = "artifact/data/runtime-ablation-core"
    summary = module.materialize(arguments)

    assert len(lock_calls) == 4
    assert {call["cell_plan_family"] for call in lock_calls} == {
        "primary_ablation_core"
    }
    assert {call["machine"] for call in lock_calls} == {"ablation-core-r2"}
    assert all("runtime-r2" not in str(call["run_id"]) for call in lock_calls)
    assert all("ablation-core-r2" in str(call["run_id"]) for call in lock_calls)
    assert summary["manifest_count"] == 3_888
    assert sum(release["cell_count"] for release in summary["releases"]) == 559_872
    assert {release["manifest_count"] for release in summary["releases"]} == {972}
    assert {release["cell_count"] for release in summary["releases"]} == {139_968}
    shard_sets = list(manifests_by_shard.values())
    assert len(set().union(*shard_sets)) == 3_888
    assert all(
        left.isdisjoint(right)
        for index, left in enumerate(shard_sets)
        for right in shard_sets[index + 1 :]
    )


@pytest.mark.parametrize("release_revision", ["r1", "r2"])
def test_materializes_locked_log_linear_sensitivity_scope(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    release_revision: str,
) -> None:
    monkeypatch.setattr(module, "REPO_ROOT", tmp_path)
    source = tmp_path / "source"
    selection = tmp_path / "release-r1" / "selection"
    for directory in (
        source / "archives",
        source / "runlists",
        selection / "runlists",
    ):
        directory.mkdir(parents=True)
    (tmp_path / "dataset").mkdir()
    selected_manifest = tmp_path / "dataset" / "selected.json"
    selected_manifest.write_text("{}\n")
    (tmp_path / "artifact/configs").mkdir(parents=True)
    (tmp_path / "artifact/configs/runtime_protocol_v5.yaml").write_text("protocol")
    (tmp_path / "artifact/configs/parameters.yaml").write_text("parameters")
    (tmp_path / "uv.lock").write_text("lock")
    (source / "manifest_index.jsonl").write_text("index\n")
    (source / "source_metadata.json").write_text(json.dumps({"schema": "source"}))
    (selection / "selection_lock.json").write_text("locked-selection\n")
    (selection / "selection_report.json").write_text("report\n")
    for shard in module.SHARDS:
        (source / "archives" / f"manifests-shard-{shard}.zip").write_bytes(b"zip")
        (source / "runlists" / f"shard-{shard}.txt").write_text("full\n")
        (selection / "runlists" / f"shard-{shard}.txt").write_text(
            "../../dataset/selected.json\n"
        )

    resolved_runlist_paths: list[Path] = []

    def records(*, shard_path: Path, **_: object) -> list[dict[str, str]]:
        entry = Path(shard_path).read_text().strip()
        resolved_runlist_paths.append((Path(shard_path).parent / entry).resolve())
        shard = Path(shard_path).stem
        return [
            {
                "manifest_id": f"ep-{shard}-{index:04d}",
                "path": f"m/{shard}-{index:04d}.json",
                "sha256": "d" * 64,
            }
            for index in range(243)
        ]

    lock_calls: list[dict[str, object]] = []
    monkeypatch.setattr(module, "collect_manifest_records", records)
    monkeypatch.setattr(
        module,
        "verify_selection_package",
        lambda _: {
            "selection_namespace": module.SELECTION_NAMESPACE,
            "selection_identity_sha256": "9" * 64,
        },
    )
    monkeypatch.setattr(
        module,
        "build_lock",
        lambda **kwargs: lock_calls.append(kwargs)
        or {
            "schema": "pact.cell-plan-lock/v2",
            "lock_checksum": "e" * 64,
            "manifest_index_sha256": "f" * 64,
            "cell_plan_checksum": "1" * 64,
            "cell_count": 2_916,
                "cell_plan": {
                    "provenance": {
                        "method_implementation_inventory_checksum": "4" * 64,
                    }
                },
        },
    )
    monkeypatch.setattr(
        module,
        "write_lock",
        lambda path, payload: Path(path).write_text(json.dumps(payload)),
    )
    monkeypatch.setattr(
        module,
        "load_runtime_protocol",
        lambda _: SimpleNamespace(
            protocol_version="runtime-confirmatory-v5", checksum="2" * 64
        ),
    )
    monkeypatch.setattr(
        module, "build_release_descriptor", lambda **_: {"release_checksum": "3" * 64}
    )
    monkeypatch.setattr(module, "validate_release_lock_pair", lambda *_, **__: None)
    monkeypatch.setattr(
        module,
        "contract_json_bytes",
        lambda payload: json.dumps(payload).encode(),
    )

    arguments = _arguments(tmp_path)
    arguments.scope = "log-linear-sensitivity"
    arguments.sensitivity_release_revision = release_revision
    arguments.selection_root = str(selection)
    arguments.output_root = str(tmp_path / "runtime-log-linear")
    arguments.release_root_reference = "artifact/data/runtime-log-linear"
    summary = module.materialize(arguments)

    assert summary["manifest_count"] == 972
    assert {release["manifest_count"] for release in summary["releases"]} == {243}
    assert {release["cell_count"] for release in summary["releases"]} == {2_916}
    assert {call["cell_plan_family"] for call in lock_calls} == {
        "log_linear_exploratory"
    }
    assert {call["machine"] for call in lock_calls} == {
        f"log-linear-sensitivity-{release_revision}"
    }
    assert all(
        release_revision in str(call["run_id"]) for call in lock_calls
    )
    assert all(
        release_revision in release["run_id"] for release in summary["releases"]
    )
    assert all(call["selection_identity"] for call in lock_calls)
    assert set(resolved_runlist_paths) == {selected_manifest.resolve()}
    assert summary["selection"]["selection_identity_sha256"] == "9" * 64
    assert (
        Path(arguments.output_root) / "selection" / "selection_lock.json"
    ).is_file()


def test_materializes_locked_established_baseline_exploratory_scope(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(module, "REPO_ROOT", tmp_path)
    source = tmp_path / "source"
    selection = tmp_path / "selection"
    for directory in (
        source / "archives",
        source / "runlists",
        selection / "runlists",
    ):
        directory.mkdir(parents=True)
    (tmp_path / "dataset").mkdir()
    (tmp_path / "artifact/configs").mkdir(parents=True)
    (tmp_path / "artifact/configs/runtime_protocol_v5.yaml").write_text("protocol")
    (tmp_path / "artifact/configs/parameters.yaml").write_text("parameters")
    (tmp_path / "uv.lock").write_text("lock")
    (source / "manifest_index.jsonl").write_text("index\n")
    (source / "source_metadata.json").write_text(json.dumps({"schema": "source"}))
    (selection / "selection_lock.json").write_text("locked-selection\n")
    (selection / "selection_report.json").write_text(
        json.dumps(
            {
                "status": "SELECTED_PRE_OUTCOME",
                "policy": {
                    "algorithm": "stratified_minimum_one_largest_remainder_sha256_v1",
                    "outcome_fields_forbidden": True,
                    "strata": [
                        "source_shard",
                        "repository_id",
                        "N",
                        "interaction_control_class",
                    ],
                    "seed_slots": [0, 2, 4],
                    "repetitions": [0, 1],
                },
                "counts": {
                    "selected_manifests": 972,
                    "selected_by_shard": {
                        f"shard-{shard}": 243 for shard in module.SHARDS
                    },
                },
                "source": {
                    "manifest_index_sha256": module.sha256_file(
                        source / "manifest_index.jsonl"
                    )
                },
            }
        )
    )
    for shard in module.SHARDS:
        (source / "archives" / f"manifests-shard-{shard}.zip").write_bytes(b"zip")
        (source / "runlists" / f"shard-{shard}.txt").write_text("full\n")
        (selection / "runlists" / f"shard-{shard}.txt").write_text("selected\n")

    monkeypatch.setattr(
        module,
        "collect_manifest_records",
        lambda *, shard_path, **_: [
            {
                "manifest_id": f"ep-{Path(shard_path).stem}-{index:04d}",
                "path": f"m/{Path(shard_path).stem}-{index:04d}.json",
                "sha256": "d" * 64,
            }
            for index in range(243)
        ],
    )
    monkeypatch.setattr(
        module,
        "verify_selection_package",
        lambda _: {
            "selection_namespace": module.SELECTION_NAMESPACE,
            "selection_identity_sha256": "9" * 64,
        },
    )
    monkeypatch.setattr(
        module, "ESTABLISHED_BASELINE_SELECTION_IDENTITY_SHA256", "9" * 64
    )
    monkeypatch.setattr(
        module,
        "ESTABLISHED_BASELINE_SELECTION_LOCK_SHA256",
        module.sha256_file(selection / "selection_lock.json"),
    )
    lock_calls: list[dict[str, object]] = []
    monkeypatch.setattr(
        module,
        "build_lock",
        lambda **kwargs: lock_calls.append(kwargs)
        or {
            "schema": "pact.cell-plan-lock/v2",
            "lock_checksum": "e" * 64,
            "manifest_index_sha256": "f" * 64,
            "cell_plan_checksum": "1" * 64,
            "cell_count": 1_458,
            "cell_plan": {
                "provenance": {
                    "method_implementation_inventory_checksum": "4" * 64,
                }
            },
        },
    )
    monkeypatch.setattr(
        module, "write_lock", lambda path, payload: Path(path).write_text("{}")
    )
    monkeypatch.setattr(
        module,
        "load_runtime_protocol",
        lambda _: SimpleNamespace(
            protocol_version="runtime-confirmatory-v5",
            checksum="2" * 64,
            primary_gamma=1.0,
        ),
    )
    monkeypatch.setattr(
        module, "extension_method_registry_checksum", lambda *_, **__: "8" * 64
    )
    monkeypatch.setattr(
        module, "build_release_descriptor", lambda **_: {"release_checksum": "3" * 64}
    )
    monkeypatch.setattr(module, "validate_release_lock_pair", lambda *_, **__: None)
    monkeypatch.setattr(
        module, "contract_json_bytes", lambda payload: json.dumps(payload).encode()
    )

    arguments = _arguments(tmp_path)
    arguments.scope = "established-baseline-exploratory"
    arguments.selection_root = str(selection)
    arguments.output_root = str(tmp_path / "runtime-established-baselines")
    arguments.release_root_reference = "artifact/data/runtime-established-baselines"
    summary = module.materialize(arguments)

    assert summary["manifest_count"] == 972
    assert summary["extension_cell_count"] == 17_496
    assert {release["manifest_count"] for release in summary["releases"]} == {243}
    assert {release["extension_cell_count"] for release in summary["releases"]} == {
        4_374
    }
    assert {call["cell_plan_family"] for call in lock_calls} == {
        "established_baseline_exploratory"
    }
    assert {call["machine"] for call in lock_calls} == {
        "established-baseline-exploratory-r1"
    }
    for call in lock_calls:
        for field in ("release_id", "release_namespace", "cell_plan_id", "run_id"):
            assert "established-baseline-exploratory-r1" in call[field]
    assert all(call["selection_identity"] for call in lock_calls)
    contracts = [
        call["additional_provenance"]["extension_contract"] for call in lock_calls
    ]
    assert {tuple(contract["methods"]) for contract in contracts} == {
        ("pact", "alns", "dgls")
    }
    assert {contract["expected_cell_count"] for contract in contracts} == {4_374}


def test_established_baseline_selector_rejects_noncanonical_binding(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    selection = tmp_path / "selection"
    source = tmp_path / "source"
    selection.mkdir()
    source.mkdir()
    (selection / "selection_lock.json").write_text("{}\n", encoding="utf-8")

    monkeypatch.setattr(
        module, "ESTABLISHED_BASELINE_SELECTION_IDENTITY_SHA256", "a" * 64
    )
    monkeypatch.setattr(
        module,
        "ESTABLISHED_BASELINE_SELECTION_LOCK_SHA256",
        module.sha256_file(selection / "selection_lock.json"),
    )
    with pytest.raises(ValueError, match="selector identity is not canonical"):
        module._verify_established_baseline_selector(
            selection,
            source,
            {"selection_identity_sha256": "b" * 64},
        )

    monkeypatch.setattr(
        module, "ESTABLISHED_BASELINE_SELECTION_IDENTITY_SHA256", "b" * 64
    )
    monkeypatch.setattr(
        module, "ESTABLISHED_BASELINE_SELECTION_LOCK_SHA256", "c" * 64
    )
    with pytest.raises(ValueError, match="selector lock is not canonical"):
        module._verify_established_baseline_selector(
            selection,
            source,
            {"selection_identity_sha256": "b" * 64},
        )
