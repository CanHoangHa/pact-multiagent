from __future__ import annotations

import importlib.util
import json
from pathlib import Path
import sys
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

import pytest

from pact_artifact.coordination.release_contract import (
    CELL_PLAN_LOCK_V2_SCHEMA,
    validate_cell_plan_lock_v2,
)


REPO_ROOT = Path(__file__).resolve().parents[3]
SCRIPT = REPO_ROOT / "artifact" / "scripts" / "materialize_cell_plan_lock.py"
SPEC = importlib.util.spec_from_file_location("materialize_cell_plan_lock", SCRIPT)
assert SPEC is not None and SPEC.loader is not None
materializer = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(materializer)


@pytest.fixture(autouse=True)
def _stable_environment_measurements(monkeypatch: pytest.MonkeyPatch):
    """Keep contract tests independent of the host repository inventory."""

    monkeypatch.setattr(materializer, "tracked_tree_sha256", lambda _root: "1" * 64)
    monkeypatch.setattr(materializer, "execution_revision", lambda _root: "revision-1")
    monkeypatch.setattr(
        materializer,
        "installed_package_set_checksum",
        lambda: "2" * 64,
    )


def _manifest(episode_id: str) -> bytes:
    return json.dumps({"episode_id": episode_id}, sort_keys=True).encode("utf-8")


def _fixture(tmp_path: Path, *, order: tuple[str, ...] = ("m1", "m2")) -> dict:
    root = tmp_path / "bundle"
    manifests = root / "manifests"
    shard_dir = root / "shards"
    manifests.mkdir(parents=True, exist_ok=True)
    shard_dir.mkdir(parents=True, exist_ok=True)
    for episode_id in ("m1", "m2"):
        (manifests / f"{episode_id}.json").write_bytes(_manifest(episode_id))
    manifest_index = root / "manifest_index.jsonl"
    manifest_index.write_text(
        "".join(
            json.dumps(
                {
                    "manifest_id": episode_id,
                    "path": f"manifests/{episode_id}.json",
                    "sha256": materializer.sha256_bytes(_manifest(episode_id)),
                    "partition": "pilot",
                    "evidence_class": "pilot",
                },
                sort_keys=True,
            )
            + "\n"
            for episode_id in ("m1", "m2")
        ),
        encoding="utf-8",
    )
    shard = shard_dir / "shard-02.txt"
    shard.write_text(
        "".join(f"../manifests/{episode_id}.json\n" for episode_id in order),
        encoding="utf-8",
    )
    archive = tmp_path / "bundle.zip"
    with ZipFile(archive, "w", compression=ZIP_DEFLATED) as output:
        for episode_id in ("m1", "m2"):
            info = ZipInfo(f"manifests/{episode_id}.json")
            info.date_time = (2020, 1, 1, 0, 0, 0)
            info.compress_type = ZIP_DEFLATED
            output.writestr(info, _manifest(episode_id))
    run_id = "run-primary-nam-shard-02-rerun-01"
    kwargs = dict(
        shard_path=shard,
        bundle_root=root,
        archive_path=archive,
        protocol_path=REPO_ROOT / "artifact/configs/runtime_protocol_v5.yaml",
        parameters_path=REPO_ROOT / "artifact/configs/parameters.yaml",
        cell_plan_family="primary_gamma",
        cell_plan_id="primary-nam-shard-02",
        release_id="v5-test-release",
        release_namespace="pact-v5/test-release",
        manifest_index_path=manifest_index,
        manifest_index_reference="manifest_index.jsonl",
        partition="pilot",
        run_id=run_id,
        machine="nam",
        shard="shard-02",
        output_path=tmp_path / "primary" / f"{run_id}.jsonl",
        journal_path=tmp_path / "primary" / f"{run_id}.journal.jsonl",
        image_digest="",
        bundle_generation_revision="bundle-v9",
        analysis_revision="analysis-v5",
        package_lock_path=REPO_ROOT / "uv.lock",
        solver_identity=dict(materializer.approved_solver_identity("highs")),
        repo_root=REPO_ROOT,
        evidence_class="pilot",
        source_metadata={
            "schema": "pact.active-v5-source/v1",
            "manifest_index_schema": "pact.active-v5-manifest-index/v1",
            "protocol_version": "runtime-confirmatory-v5",
            "protocol_checksum": materializer.load_runtime_protocol(
                REPO_ROOT / "artifact/configs/runtime_protocol_v5.yaml"
            ).checksum,
            "partition": "pilot",
            "evidence_class": "pilot",
            "lifecycle": "development_rehearsal",
            "eligibility": "active_v5",
        },
    )
    return kwargs


def test_materializer_is_byte_deterministic_and_sorts_manifest_input(tmp_path: Path):
    first = materializer.build_lock(**_fixture(tmp_path))
    second = materializer.build_lock(
        **_fixture(tmp_path, order=("m2", "m1")),
    )
    assert first["schema"] == CELL_PLAN_LOCK_V2_SCHEMA
    assert validate_cell_plan_lock_v2(first) == first
    assert first["release"]["namespace"] == "pact-v5/test-release"
    assert first["release"]["manifest_index_path"] == "manifest_index.jsonl"
    assert materializer.lock_json_bytes(first) == materializer.lock_json_bytes(second)
    assert first["bundle"]["manifest_paths"] == [
        "manifests/m1.json",
        "manifests/m2.json",
    ]
    assert first["cell_plan"]["cell_count"] == len(first["cell_plan"]["cell_keys"])
    assert first["cell_plan"]["gamma_values"] == [1.0]
    environment_fields = (
        "package_lock_checksum",
        "package_set_checksum",
        "python_implementation",
        "python_version",
        "solver_identity_checksum",
    )
    for field in environment_fields:
        assert first["cell_plan"]["provenance"][field] == first["environment"][field]
    assert first["environment"]["python_implementation"] == sys.implementation.name


def test_manifest_content_changes_bundle_and_cell_plan_inputs(tmp_path: Path):
    kwargs = _fixture(tmp_path)
    original = materializer.build_lock(**kwargs)
    manifest = Path(kwargs["bundle_root"]) / "manifests/m1.json"
    manifest.write_bytes(_manifest("m1-edited"))
    # The archive is an independent source of truth, so update it with the
    # edited bytes as a release builder would.
    with ZipFile(kwargs["archive_path"], "w", compression=ZIP_DEFLATED) as output:
        for episode_id in ("m1", "m2"):
            info = ZipInfo(f"manifests/{episode_id}.json")
            info.date_time = (2020, 1, 1, 0, 0, 0)
            info.compress_type = ZIP_DEFLATED
            output.writestr(info, _manifest("m1-edited") if episode_id == "m1" else _manifest("m2"))
    manifest_index = Path(kwargs["manifest_index_path"])
    manifest_index.write_text(
        "".join(
            json.dumps(
                {
                    "manifest_id": "m1-edited" if episode_id == "m1" else episode_id,
                    "path": f"manifests/{episode_id}.json",
                    "sha256": materializer.sha256_bytes(
                        _manifest("m1-edited") if episode_id == "m1" else _manifest(episode_id)
                    ),
                    "partition": "pilot",
                    "evidence_class": "pilot",
                },
                sort_keys=True,
            )
            + "\n"
            for episode_id in ("m1", "m2")
        ),
        encoding="utf-8",
    )
    # The shard still names m1, so the new episode identity is intentional and
    # the canonical bundle/cell checksums must change.
    changed = materializer.build_lock(**kwargs)
    assert changed["bundle"]["archive_sha256"] != original["bundle"]["archive_sha256"]
    assert changed["bundle"]["bundle_checksum"] != original["bundle"]["bundle_checksum"]
    assert changed["cell_plan"]["cell_plan_checksum"] != original["cell_plan"]["cell_plan_checksum"]


def test_family_gamma_separation_and_effective_parameter_checksums(tmp_path: Path):
    primary = materializer.build_lock(**_fixture(tmp_path))
    implementation_inventory = primary["cell_plan"]["provenance"][
        "method_implementation_inventory"
    ]
    assert [item["method_id"] for item in implementation_inventory] == list(
        materializer.PACT_IMPLEMENTATION_METHODS
    )
    assert len(
        {item["implementation_sha256"] for item in implementation_inventory}
    ) == 5
    assert len(
        primary["cell_plan"]["provenance"]
        ["method_implementation_inventory_checksum"]
    ) == 64
    tampered_inventory = json.loads(json.dumps(primary))
    tampered_inventory["cell_plan"]["provenance"][
        "method_implementation_inventory"
    ][0]["sources"][0]["sha256"] = "0" * 64
    with pytest.raises(ValueError, match="implementation inventory identity"):
        validate_cell_plan_lock_v2(tampered_inventory)
    ablation_kwargs = _fixture(tmp_path)
    ablation_kwargs.update(
        {
            "cell_plan_family": "primary_ablation",
            "cell_plan_id": "ablation-nam-shard-02",
            "run_id": "run-ablation-nam-shard-02-rerun-01",
            "output_path": tmp_path / "ablation" / "run-ablation-nam-shard-02-rerun-01.jsonl",
            "journal_path": tmp_path / "ablation" / "run-ablation-nam-shard-02-rerun-01.journal.jsonl",
        }
    )
    ablation = materializer.build_lock(**ablation_kwargs)
    core_kwargs = _fixture(tmp_path)
    core_kwargs.update(
        {
            "cell_plan_family": "primary_ablation_core",
            "cell_plan_id": "ablation-core-nam-shard-02",
            "run_id": "run-ablation-core-nam-shard-02-rerun-01",
            "output_path": tmp_path
            / "ablation-core"
            / "run-ablation-core-nam-shard-02-rerun-01.jsonl",
            "journal_path": tmp_path
            / "ablation-core"
            / "run-ablation-core-nam-shard-02-rerun-01.journal.jsonl",
        }
    )
    core = materializer.build_lock(**core_kwargs)
    log_linear_kwargs = _fixture(tmp_path)
    log_linear_kwargs.update(
        {
            "cell_plan_family": "log_linear_exploratory",
            "cell_plan_id": "log-linear-sensitivity-nam-shard-02",
            "run_id": "run-log-linear-sensitivity-nam-shard-02-rerun-01",
            "output_path": tmp_path
            / "log-linear-sensitivity"
            / "run-log-linear-sensitivity-nam-shard-02-rerun-01.jsonl",
            "journal_path": tmp_path
            / "log-linear-sensitivity"
            / "run-log-linear-sensitivity-nam-shard-02-rerun-01.journal.jsonl",
            "selection_identity": {
                "path": "selection/selection_lock.json",
                "sha256": "8" * 64,
                "selection_identity_sha256": "9" * 64,
            },
        }
    )
    log_linear = materializer.build_lock(**log_linear_kwargs)
    sensitivity_kwargs = _fixture(tmp_path)
    sensitivity_kwargs.update(
        {
            "cell_plan_family": "preregistered_sensitivity",
            "cell_plan_id": "sensitivity-nam-shard-02",
            "run_id": "run-sensitivity-nam-shard-02-rerun-01",
            "output_path": tmp_path / "sensitivity" / "run-sensitivity-nam-shard-02-rerun-01.jsonl",
            "journal_path": tmp_path / "sensitivity" / "run-sensitivity-nam-shard-02-rerun-01.journal.jsonl",
        }
    )
    sensitivity = materializer.build_lock(**sensitivity_kwargs)
    protocol = materializer.load_runtime_protocol(
        REPO_ROOT / "artifact/configs/runtime_protocol_v5.yaml"
    )
    assert primary["cell_plan"]["gamma_values"] == [1.0]
    assert primary["cell_plan"]["method_ids"] == sorted(protocol.primary_methods)
    assert primary["cell_plan"]["cell_count"] == 2 * 181
    assert ablation["cell_plan"]["gamma_values"] == [1.0]
    assert ablation["cell_plan"]["method_ids"] == sorted(
        {"pact", *protocol.ablation_methods}
    )
    assert ablation["cell_plan"]["cell_count"] == 2 * 180
    assert "parameters_checksums" not in ablation["cell_plan"]
    assert core["cell_plan"]["method_ids"] == sorted(
        {
            "pact",
            "pact_no_prices",
            "pact_congestion_only",
            "pact_conflict_only",
        }
    )
    assert core["cell_plan"]["seed_slots"] == [0, 1, 2, 3, 4, 5]
    assert core["cell_plan"]["repetitions"] == [0, 1, 2, 3, 4, 5]
    assert core["cell_plan"]["cell_count"] == 2 * 4 * 6 * 6
    assert log_linear["cell_plan"]["method_ids"] == ["pact", "pact_log_linear"]
    assert log_linear["cell_plan"]["seed_slots"] == [0, 2, 4]
    assert log_linear["cell_plan"]["repetitions"] == [0, 1]
    assert log_linear["cell_plan"]["cell_count"] == 2 * 2 * 3 * 2
    assert sensitivity["cell_plan"]["gamma_values"] == [0.25, 4.0]
    assert sensitivity["cell_plan"]["method_ids"] == sorted(
        set((*protocol.primary_methods, *protocol.ablation_methods)) - {"ilp"}
    )
    assert 1.0 not in sensitivity["cell_plan"]["gamma_values"]
    assert set(sensitivity["cell_plan"]["parameters_checksums"]) == {"0.25", "4"}
    assert primary["run_id"] != sensitivity["run_id"]
    assert primary["output"] != sensitivity["output"]
    assert primary["journal"] != sensitivity["journal"]


@pytest.mark.parametrize(
    "field,value,match",
    [
        ("run_id", "run-primary-ha-shard-03-rerun-01", "run_id.*nam"),
        ("run_id", "run-primary-nam-shard-03-rerun-01", "run_id.*shard-02"),
    ],
)
def test_machine_and_shard_bindings_cannot_be_mismatched(
    tmp_path: Path, field: str, value: str, match: str
):
    kwargs = _fixture(tmp_path)
    kwargs[field] = value
    with pytest.raises(ValueError, match=match):
        materializer.build_lock(**kwargs)


def test_duplicate_manifest_or_cell_inputs_are_rejected(tmp_path: Path):
    kwargs = _fixture(tmp_path, order=("m1", "m1"))
    with pytest.raises(ValueError, match="duplicate manifest"):
        materializer.build_lock(**kwargs)


@pytest.mark.parametrize(
    "edit,match",
    [
        (lambda rows: rows.pop(0), "not found"),
        (lambda rows: rows[0].update({"sha256": "0" * 64}), "checksum"),
    ],
)
def test_materializer_uses_index_membership_and_checksums(tmp_path: Path, edit, match):
    kwargs = _fixture(tmp_path)
    index_path = Path(kwargs["manifest_index_path"])
    rows = [json.loads(line) for line in index_path.read_text(encoding="utf-8").splitlines()]
    edit(rows)
    index_path.write_text(
        "".join(json.dumps(row, sort_keys=True) + "\n" for row in rows),
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match=match):
        materializer.build_lock(**kwargs)


def test_materializer_rejects_caller_partition_or_evidence_conflict(tmp_path: Path):
    kwargs = _fixture(tmp_path)
    kwargs["partition"] = "confirmatory"
    kwargs["evidence_class"] = "confirmatory"
    with pytest.raises(ValueError, match="caller"):
        materializer.build_lock(**kwargs)


def test_cli_has_no_expected_count_or_checksum_override():
    parser = materializer._parser()
    with pytest.raises(SystemExit):
        parser.parse_args(["--expected-count", "2"])


def test_baked_image_source_identity_avoids_git_dependency(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.undo()
    revision = "a" * 40
    tree = "b" * 64
    monkeypatch.setenv("PACT_BUILD_REVISION", revision)
    monkeypatch.setenv("PACT_BUILD_TREE_SHA256", tree)
    assert materializer.execution_revision(REPO_ROOT) == revision
    assert materializer.tracked_tree_sha256(REPO_ROOT) == tree


def test_zip_member_resolution_accepts_a_canonical_mount_prefix():
    names = (
        "pilot_manifests_v9/manifests/episode-a.json.gz",
        "pilot_manifests_v9/manifests/episode-b.json.gz",
    )
    assert materializer._zip_member_for(
        "artifact/data/runtime-inputs/pilot_manifests_v9/manifests/episode-a.json.gz",
        names,
    ) == names[0]
