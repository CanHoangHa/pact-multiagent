#!/usr/bin/env python3
"""Reproduce released analyses from a verified PACT replication package.

The package manifest assigns semantic roles to files.  This script resolves
only those allowlisted roles, invokes repository-owned analysis entry points,
and writes exclusively to a caller-provided output directory.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from collections.abc import Mapping
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT / "artifact") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "artifact"))

from pact_artifact.reproduction.comparison import compare_json  # noqa: E402
from pact_artifact.reproduction.package import verify_package  # noqa: E402


def _entries(package_root: Path) -> list[Mapping[str, Any]]:
    payload = json.loads(
        (package_root / "ARTIFACT_MANIFEST.json").read_text(encoding="utf-8")
    )
    entries = payload.get("files")
    if not isinstance(entries, list):
        raise ValueError("ARTIFACT_MANIFEST.files must be a list")
    return [entry for entry in entries if isinstance(entry, Mapping)]


def _role_paths(
    package_root: Path, entries: list[Mapping[str, Any]], role: str
) -> list[Path]:
    return [package_root / str(entry["path"]) for entry in entries if entry.get("role") == role]


def _family_role_paths(
    package_root: Path,
    entries: list[Mapping[str, Any]],
    role: str,
    family_id: str,
) -> list[Path]:
    selected = [
        entry
        for entry in entries
        if entry.get("role") == role and entry.get("family_id") == family_id
    ]
    selected.sort(key=lambda entry: (str(entry.get("shard", "")), str(entry["path"])))
    return [package_root / str(entry["path"]) for entry in selected]


def _one(package_root: Path, entries: list[Mapping[str, Any]], role: str) -> Path:
    paths = _role_paths(package_root, entries, role)
    if len(paths) != 1:
        raise ValueError(f"package must contain exactly one {role}, found {len(paths)}")
    return paths[0]


def _repeat(option: str, paths: list[Path]) -> list[str]:
    return [item for path in paths for item in (option, str(path))]


def build_commands(
    package_root: Path, source_root: Path, output_root: Path,
    *, entries: list[Mapping[str, Any]] | None = None,
    reporting_lock: Path | None = None,
) -> list[list[str]]:
    entries = _entries(package_root) if entries is None else entries
    primary = _role_paths(package_root, entries, "primary_episode_csv")
    core = _role_paths(package_root, entries, "core_ablation_episode_csv")
    log_linear = _role_paths(package_root, entries, "log_linear_episode_csv")
    log_locks = _role_paths(package_root, entries, "log_linear_cell_plan_lock")
    workload = _role_paths(package_root, entries, "frozen_inputs_archive")
    protocol = _one(package_root, entries, "runtime_protocol")
    if tuple(map(len, (primary, core, log_linear, log_locks))) != (4, 4, 4, 4):
        raise ValueError("analysis requires four primary/core/log-linear CSVs and four log-linear locks")
    if len(workload) != 1:
        raise ValueError("analysis requires exactly one frozen_inputs_archive")

    generated = output_root / "manuscript" / "generated"
    figures = output_root / "manuscript" / "figures" / "generated"
    statistics = output_root / "statistics"
    main_command = [
        sys.executable,
        str(source_root / "artifact" / "scripts" / "reproduce_results.py"),
        *_repeat("--input", primary),
        *_repeat("--core-ablation-input", core),
        *_repeat("--log-linear-input", log_linear),
        *_repeat("--log-linear-lock", log_locks),
        *_repeat("--workload-archive", workload),
        "--protocol",
        str(protocol),
        "--analysis-scope",
        "PRIMARY",
        "--compact-rows",
        "--reporting-lock",
        str(reporting_lock or package_root / "PACKAGE_LOCK.json"),
        "--summary",
        str(statistics / "summary.json"),
        "--core-ablation-summary",
        str(statistics / "core_ablation.json"),
        "--log-linear-summary",
        str(statistics / "log_linear.json"),
        "--pact-reference-report",
        str(statistics / "pact_reference_consistency.json"),
        "--generated-dir",
        str(generated),
        "--figures",
        str(figures),
    ]

    established_csvs = _family_role_paths(
        package_root, entries, "established_episode_csv", "established-baseline-r1"
    )
    established_release = _family_role_paths(
        package_root, entries, "release_archive", "established-baseline-r1"
    )
    commands = [main_command]
    if established_csvs or established_release:
        if len(established_csvs) != 4 or len(established_release) != 1:
            raise ValueError(
                "established analysis requires four evaluated CSVs and one release archive"
            )
        commands.append(
            [
                sys.executable,
                str(source_root / "artifact" / "scripts" / "analyze_established_baseline_extension.py"),
                *_repeat("--episode-csv", established_csvs),
                "--release-package",
                str(established_release[0]),
                "--protocol",
                str(protocol),
                "--output",
                str(statistics / "established_baselines.json"),
            ]
        )
    return commands


def _verify_source_identity(package_root: Path, source_root: Path) -> None:
    lock = json.loads((package_root / "PACKAGE_LOCK.json").read_text(encoding="utf-8"))
    expected = str(lock["submission_source"]["commit"])
    completed = subprocess.run(
        ["git", "rev-parse", "HEAD"],
        cwd=source_root,
        check=False,
        capture_output=True,
        text=True,
    )
    if completed.returncode or completed.stdout.strip() != expected:
        raise ValueError(
            f"source checkout HEAD is not package submission commit {expected}"
        )
    dirty = subprocess.run(
        ["git", "status", "--porcelain"],
        cwd=source_root,
        check=False,
        capture_output=True,
        text=True,
    )
    if dirty.returncode or dirty.stdout.strip():
        raise ValueError("source checkout must be clean before reproduction")


def _comparison_plan(
    package_root: Path, output_root: Path, entries: list[Mapping[str, Any]]
) -> list[tuple[Path, Path]]:
    roles = {
        "expected_primary_summary": output_root / "statistics" / "summary.json",
        "expected_core_ablation_summary": output_root / "statistics" / "core_ablation.json",
        "expected_log_linear_summary": output_root / "statistics" / "log_linear.json",
        "expected_pact_reference_report": output_root
        / "statistics"
        / "pact_reference_consistency.json",
        "expected_established_summary": output_root
        / "statistics"
        / "established_baselines.json",
    }
    comparisons: list[tuple[Path, Path]] = []
    for role, actual in roles.items():
        expected = _role_paths(package_root, entries, role)
        if expected:
            if len(expected) != 1:
                raise ValueError(f"package contains multiple {role} files")
            comparisons.append((expected[0], actual))
    required = {
        "expected_primary_summary",
        "expected_core_ablation_summary",
        "expected_log_linear_summary",
        "expected_pact_reference_report",
    }
    present = {str(entry.get("role")) for entry in entries}
    missing = sorted(required - present)
    if missing:
        raise ValueError(f"package lacks expected analysis outputs: {missing}")
    return comparisons


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--package-root", required=True, type=Path)
    parser.add_argument("--source-root", type=Path, default=REPO_ROOT)
    parser.add_argument("--output-root", required=True, type=Path)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    package_root = args.package_root.resolve()
    source_root = args.source_root.resolve()
    output_root = args.output_root.resolve()
    if output_root == package_root or package_root in output_root.parents:
        parser.error("--output-root must be outside the immutable package")
    report = verify_package(package_root, phase="final", scan_rows=True)
    if report.exit_code:
        print(json.dumps(report.as_dict(), indent=2, sort_keys=True), file=sys.stderr)
        return report.exit_code
    try:
        _verify_source_identity(package_root, source_root)
        entries = _entries(package_root)
        commands = build_commands(package_root, source_root, output_root)
        comparisons = _comparison_plan(package_root, output_root, entries)
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(f"FAIL: {exc}", file=sys.stderr)
        return 2
    print(
        json.dumps(
            {
                "commands": commands,
                "comparisons": [
                    {"expected": str(expected), "actual": str(actual)}
                    for expected, actual in comparisons
                ],
            },
            indent=2,
        )
    )
    if args.dry_run:
        return 0
    output_root.mkdir(parents=True, exist_ok=False)
    for command in commands:
        completed = subprocess.run(command, cwd=source_root, check=False)
        if completed.returncode:
            return completed.returncode
    policy = json.loads(
        (Path(__file__).with_name("comparison-policy-v1.json")).read_text(
            encoding="utf-8"
        )
    )
    reproduction_report: dict[str, Any] = {
        "schema": "pact.analysis-reproduction-report/v1",
        "status": "PASS",
        "comparisons": [],
    }
    for expected, actual in comparisons:
        if not actual.is_file():
            reproduction_report["status"] = "FAIL"
            reproduction_report["comparisons"].append(
                {"expected": str(expected), "actual": str(actual), "differences": ["missing actual output"]}
            )
            continue
        result = compare_json(expected, actual, policy)
        if not result.equal:
            reproduction_report["status"] = "FAIL"
        reproduction_report["comparisons"].append(
            {
                "expected": str(expected),
                "actual": str(actual),
                "differences": result.differences,
            }
        )
    (output_root / "reproduction-report.json").write_text(
        json.dumps(reproduction_report, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    return 0 if reproduction_report["status"] == "PASS" else 2


if __name__ == "__main__":
    raise SystemExit(main())
