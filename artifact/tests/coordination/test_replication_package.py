from __future__ import annotations

import csv
import hashlib
import importlib.util
import json
from pathlib import Path

from pact_artifact.reproduction.comparison import compare_csv, compare_json
from pact_artifact.reproduction.package import (
    CANONICAL_FAMILIES,
    EXIT_INCOMPLETE,
    EXIT_INVALID,
    EXIT_OK,
    PackageReport,
    _scan_result_rows,
    floats_equal,
    verify_package,
)


def _load_script(name: str):
    path = Path(__file__).parents[3] / "reproduce" / name
    spec = importlib.util.spec_from_file_location(path.stem, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _write_json(path: Path, value: object) -> None:
    path.write_text(
        json.dumps(value, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
        newline="\n",
    )


def _family(family_id: str) -> dict[str, object]:
    expected = CANONICAL_FAMILIES[family_id]
    return {
        "family_id": family_id,
        **expected,
        "methods": list(expected["methods"]),
        "source_revision": "a" * 40,
        "execution_revision": "9" * 40,
        "shard_contracts": {
            f"{shard:02d}": {
                "release_id": f"{family_id}-shard-{shard:02d}",
                "release_checksum": str(shard) * 64,
                "cell_plan_checksum": format(shard + 4, "x") * 64,
                "manifest_list_checksum": format(shard + 8, "x") * 64,
                "runlist_file_sha256": format((shard + 12) % 16, "x") * 64,
            }
            for shard in range(1, 5)
        },
        "protocol_checksum": "b" * 64,
        "manifest_index_sha256": "d" * 64,
        "parameters_checksum": "e" * 64,
        "repo_tree_sha256": "6" * 64,
        "image": {
            "image_id": "sha256:" + "1" * 64,
            "image_config_digest": "sha256:" + "2" * 64,
            "image_manifest_digest": "sha256:" + "3" * 64,
            "release_execution_image": "sha256:" + "5" * 64,
            "tar_sha256": "4" * 64,
            "tar_size_bytes": 123,
        },
    } | (
        {"release_set_checksum": "7" * 64}
        if family_id in {"log-linear-r2", "established-baseline-r1"}
        else {}
    )


def _build_final_package(root: Path) -> None:
    lock = {
        "schema": "pact.replication-package-lock/v1",
        "status": "LOCKED",
        "comparison_policy_version": "pact.replication-comparison-policy/v1",
        "raw_missing_policy": {
            "analysis_reproduction_minimum": "JOURNAL_CSV_ONLY",
            "raw_replay_requires": "RAW_COMPLETE",
            "missing_raw_is_analysis_pass": True,
        },
        "submission_source": {"commit": "f" * 40, "tree_sha256": "0" * 64},
        "families": [_family(family_id) for family_id in CANONICAL_FAMILIES],
    }
    raw = {
        "schema": "pact.replication-raw-availability/v1",
        "records": [
            {
                "family_id": family_id,
                "shard": f"{shard:02d}",
                "status": "JOURNAL_CSV_ONLY",
                "verification": "verified",
            }
            for family_id in CANONICAL_FAMILIES
            for shard in range(1, 5)
        ],
    }
    _write_json(root / "PACKAGE_LOCK.json", lock)
    _write_json(root / "RAW_AVAILABILITY.json", raw)
    files = []
    for name, role in (
        ("PACKAGE_LOCK.json", "package_lock"),
        ("RAW_AVAILABILITY.json", "raw_availability"),
    ):
        path = root / name
        files.append(
            {
                "path": name,
                "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                "size_bytes": path.stat().st_size,
                "role": role,
            }
        )
    manifest = {"schema": "pact.replication-artifact-manifest/v1", "files": files}
    _write_json(root / "ARTIFACT_MANIFEST.json", manifest)
    sum_paths = [*files, {
        "path": "ARTIFACT_MANIFEST.json",
        "sha256": hashlib.sha256((root / "ARTIFACT_MANIFEST.json").read_bytes()).hexdigest(),
    }]
    (root / "SHA256SUMS.txt").write_text(
        "".join(f"{item['sha256']}  {item['path']}\n" for item in sum_paths),
        encoding="utf-8",
        newline="\n",
    )


def test_final_package_passes_exact_integrity_checks(tmp_path: Path) -> None:
    _build_final_package(tmp_path)
    report = verify_package(tmp_path, phase="final", scan_rows=False)
    assert report.exit_code == EXIT_OK, report.as_dict()
    assert report.status == "PASS"


def test_final_package_rejects_tampered_payload(tmp_path: Path) -> None:
    _build_final_package(tmp_path)
    (tmp_path / "PACKAGE_LOCK.json").write_text("{}\n", encoding="utf-8")
    report = verify_package(tmp_path, phase="final", scan_rows=False)
    assert report.exit_code == EXIT_INVALID
    assert any("SHA-256 mismatch" in error for error in report.errors)


def test_final_package_rejects_unmanifested_payload(tmp_path: Path) -> None:
    _build_final_package(tmp_path)
    (tmp_path / "surprise.bin").write_bytes(b"not allowlisted")
    report = verify_package(tmp_path, phase="final", scan_rows=False)
    assert report.exit_code == EXIT_INVALID
    assert any("unmanifested" in error for error in report.errors)


def test_result_rows_bind_cell_plan_checksum_to_their_shard(tmp_path: Path) -> None:
    family = _family("primary-r2")
    lock = {"families": [family]}
    result = tmp_path / "primary-shard-01.csv"
    fields = [
        "episode_id",
        "method",
        "gamma",
        "seed_slot",
        "repetition_index",
        "cell_plan_family",
        "cell_plan_checksum",
    ]
    with result.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        writer.writerow(
            {
                "episode_id": "ep-a",
                "method": "pact",
                "gamma": "1",
                "seed_slot": "0",
                "repetition_index": "0",
                "cell_plan_family": family["cell_plan_family"],
                # Deliberately use shard 02's otherwise-valid checksum.
                "cell_plan_checksum": family["shard_contracts"]["02"][
                    "cell_plan_checksum"
                ],
            }
        )
    manifest = {
        "files": [
            {
                "path": result.name,
                "role": "primary_episode_csv",
                "family_id": "primary-r2",
                "shard": "01",
            }
        ]
    }
    report = PackageReport(phase="final", package_root=str(tmp_path))

    _scan_result_rows(tmp_path, manifest, lock, report)

    assert any("wrong cell_plan_checksum" in error for error in report.errors)


def test_intake_reports_missing_without_calling_it_invalid(tmp_path: Path) -> None:
    _write_json(
        tmp_path / "PACKAGE_LOCK.proposed.json",
        {
            "schema": "pact.replication-package-lock/v1",
            "status": "PROPOSED",
            "comparison_policy_version": "pact.replication-comparison-policy/v1",
            "raw_missing_policy": {
                "analysis_reproduction_minimum": "JOURNAL_CSV_ONLY",
                "raw_replay_requires": "RAW_COMPLETE",
                "missing_raw_is_analysis_pass": True,
            },
            "submission_source": {},
            "families": [
                {
                    "family_id": family_id,
                    **expected,
                    "methods": list(expected["methods"]),
                    "source_revision": "TBD",
                    "execution_revision": "TBD",
                    "protocol_checksum": "TBD",
                    "manifest_index_sha256": "TBD",
                    "parameters_checksum": "TBD",
                    "repo_tree_sha256": "TBD",
                    "image": {
                        "image_id": "TBD",
                        "image_config_digest": "TBD",
                        "image_manifest_digest": "TBD",
                        "release_execution_image": "TBD",
                        "tar_sha256": "TBD",
                    },
                }
                for family_id, expected in CANONICAL_FAMILIES.items()
            ],
        },
    )
    report = verify_package(tmp_path, phase="intake")
    assert report.exit_code == EXIT_INCOMPLETE
    assert report.status == "INCOMPLETE"
    assert not report.errors


def test_released_row_rejects_cell_plan_checksum_from_another_shard(
    tmp_path: Path,
) -> None:
    family = _family("primary-r2")
    shard_contracts = family["shard_contracts"]
    assert isinstance(shard_contracts, dict)
    shard_01 = shard_contracts["01"]
    shard_02 = shard_contracts["02"]
    assert isinstance(shard_01, dict) and isinstance(shard_02, dict)

    rows = tmp_path / "primary-shard-01.csv"
    rows.write_text(
        "episode_id,method,gamma,seed_slot,repetition_index,cell_plan_family,"
        "evidence_class,inference_class,execution_revision,execution_image,"
        "protocol_checksum,cell_plan_checksum,parameters_checksum,release_id\n"
        f"ep-1,pact,1,0,0,primary_gamma,confirmatory,confirmatory,"
        f"{family['execution_revision']},{family['image']['release_execution_image']},"
        f"{family['protocol_checksum']},{shard_02['cell_plan_checksum']},"
        f"{family['parameters_checksum']},{shard_01['release_id']}\n",
        encoding="utf-8",
        newline="\n",
    )
    manifest = {
        "schema": "pact.replication-artifact-manifest/v1",
        "files": [
            {
                "path": rows.name,
                "role": "primary_episode_csv",
                "family_id": "primary-r2",
                "shard": "01",
            }
        ],
    }
    lock = {"families": [family]}
    report = PackageReport(phase="final", package_root=str(tmp_path))

    _scan_result_rows(tmp_path, manifest, lock, report)

    assert any("wrong cell_plan_checksum" in error for error in report.errors)


def test_float_policy_rejects_non_finite_and_uses_fixed_tolerance() -> None:
    assert floats_equal(1.0, 1.0 + 1e-10, rtol=1e-9, atol=1e-9)
    assert not floats_equal(float("nan"), float("nan"), rtol=1e-9, atol=1e-9)


def _policy() -> dict[str, object]:
    return {
        "exact_fields": ["status"],
        "ignored_fields": ["runtime"],
        "ignored_json_path_patterns": ["$.provenance.batches.*.root"],
        "floating_tolerances": {
            "analysis": {"rtol": 1e-10, "atol": 1e-12},
            "execution": {"rtol": 1e-9, "atol": 1e-9},
            "solver_gap_bound": {"rtol": 1e-8, "atol": 1e-9},
        },
    }


def test_json_comparison_ignores_runtime_and_applies_tolerance(tmp_path: Path) -> None:
    expected = tmp_path / "expected.json"
    actual = tmp_path / "actual.json"
    _write_json(
        expected,
        {
            "metric": 1.0,
            "runtime": 2.0,
            "status": "PASS",
            "provenance": {"batches": [{"root": "/operator/path"}]},
        },
    )
    _write_json(
        actual,
        {
            "metric": 1.0 + 1e-12,
            "runtime": 99.0,
            "status": "PASS",
            "provenance": {"batches": [{"root": "C:/reviewer/path"}]},
        },
    )
    assert compare_json(expected, actual, _policy()).equal


def test_csv_comparison_requires_canonical_order(tmp_path: Path) -> None:
    header = "episode_id,method,gamma,seed_slot,repetition_index,status,value\n"
    expected = tmp_path / "expected.csv"
    actual = tmp_path / "actual.csv"
    rows = (
        "a,pact,1.0,0,0,completed,1.0\n"
        "b,pact,1.0,0,0,completed,2.0\n"
    )
    expected.write_text(header + rows, encoding="utf-8")
    actual.write_text(header + rows, encoding="utf-8")
    assert compare_csv(
        expected, actual, _policy(), family_id="primary-r2", shard="01"
    ).equal
    actual.write_text(
        header
        + "b,pact,1.0,0,0,completed,2.0\n"
        + "a,pact,1.0,0,0,completed,1.0\n",
        encoding="utf-8",
    )
    result = compare_csv(
        expected, actual, _policy(), family_id="primary-r2", shard="01"
    )
    assert not result.equal
    assert any("canonical-sorted" in difference for difference in result.differences)


def test_standalone_reproduction_comparison_checks_expected_roles(tmp_path: Path) -> None:
    package = tmp_path / "package"
    actual = tmp_path / "actual"
    expected_dir = package / "expected"
    statistics = actual / "statistics"
    expected_dir.mkdir(parents=True)
    statistics.mkdir(parents=True)
    roles = {
        "expected_primary_summary": "summary.json",
        "expected_core_ablation_summary": "core_ablation.json",
        "expected_log_linear_summary": "log_linear.json",
        "expected_pact_reference_report": "pact_reference_consistency.json",
    }
    entries = []
    for role, name in roles.items():
        expected = expected_dir / name
        produced = statistics / name
        _write_json(expected, {"status": "PASS", "metric": 1.0})
        _write_json(produced, {"status": "PASS", "metric": 1.0 + 1e-12})
        entries.append({"path": f"expected/{name}", "role": role})
    _write_json(
        package / "ARTIFACT_MANIFEST.json",
        {"schema": "pact.replication-artifact-manifest/v1", "files": entries},
    )
    policy = tmp_path / "policy.json"
    _write_json(policy, _policy())
    module = _load_script("compare_reproduction_output.py")
    report = module.compare_reproduction_output(package, actual, policy)
    assert report["status"] == "PASS"
    _write_json(statistics / "summary.json", {"status": "FAIL", "metric": 1.0})
    report = module.compare_reproduction_output(package, actual, policy)
    assert report["status"] == "FAIL"


def test_analysis_plan_uses_frozen_archive_and_established_csvs(tmp_path: Path) -> None:
    package = tmp_path / "package"
    package.mkdir()
    entries: list[dict[str, str]] = [
        {"path": "shared/runtime_protocol_v5.yaml", "role": "runtime_protocol"},
        {"path": "shared/confirmatory_v6_frozen.zip", "role": "frozen_inputs_archive"},
        {
            "path": "families/established/release.zip",
            "role": "release_archive",
            "family_id": "established-baseline-r1",
        },
    ]
    for shard in ("04", "02", "01", "03"):
        entries.extend(
            [
                {
                    "path": f"families/primary/shard-{shard}.csv",
                    "role": "primary_episode_csv",
                    "family_id": "primary-r2",
                    "shard": shard,
                },
                {
                    "path": f"families/core/shard-{shard}.csv",
                    "role": "core_ablation_episode_csv",
                    "family_id": "ablation-core-r2",
                    "shard": shard,
                },
                {
                    "path": f"families/log/shard-{shard}.csv",
                    "role": "log_linear_episode_csv",
                    "family_id": "log-linear-r2",
                    "shard": shard,
                },
                {
                    "path": f"families/log/shard-{shard}.lock.json",
                    "role": "log_linear_cell_plan_lock",
                    "family_id": "log-linear-r2",
                    "shard": shard,
                },
                {
                    "path": f"families/established/shard-{shard}.csv",
                    "role": "established_episode_csv",
                    "family_id": "established-baseline-r1",
                    "shard": shard,
                },
            ]
        )
    _write_json(
        package / "ARTIFACT_MANIFEST.json",
        {"schema": "pact.replication-artifact-manifest/v1", "files": entries},
    )
    module = _load_script("reproduce_analysis.py")
    commands = module.build_commands(package, tmp_path / "source", tmp_path / "output")
    assert len(commands) == 2
    assert "--workload-archive" in commands[0]
    assert any("confirmatory_v6_frozen.zip" in value for value in commands[0])
    established = commands[1]
    positions = [
        established.index(str(package / f"families/established/shard-{shard}.csv"))
        for shard in ("01", "02", "03", "04")
    ]
    assert positions == sorted(positions)
