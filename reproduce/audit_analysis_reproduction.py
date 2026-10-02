#!/usr/bin/env python3
"""Run full analysis/rendering diagnostics on PROPOSED inputs, never claim RC acceptance."""
from __future__ import annotations

import argparse
import json
import subprocess
from pathlib import Path

from prepare_staging_revision import digest_file, json_bytes
from reproduce_analysis import build_commands, _comparison_plan, compare_json, REPO_ROOT


def audit(package: Path, source: Path, output: Path) -> dict:
    package, source, output = [path.resolve() for path in (package, source, output)]
    if output.exists() or output == package or package in output.parents:
        raise ValueError("output must be new and outside proposal")
    lock_path = package / "PACKAGE_LOCK.proposed.json"
    lock = json.loads(lock_path.read_text(encoding="utf-8"))
    if lock.get("status") != "PROPOSED":
        raise ValueError("use final reproduction entry point for RC packages")
    manifest_path = package / "ARTIFACT_MANIFEST.proposed.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    entries = manifest["files"]
    # Validate every analysis input/reference before any results are generated.
    for entry in entries:
        role = entry["role"]
        if role.endswith("episode_csv") or role.startswith("expected_") or role in {
            "runtime_protocol", "log_linear_cell_plan_lock", "frozen_inputs_archive", "release_archive"
        }:
            relative = Path(entry["path"])
            if relative.is_absolute() or ".." in relative.parts:
                raise ValueError("unsafe manifest path")
            path = package / relative
            if path.stat().st_size != entry["size_bytes"] or digest_file(path) != entry["sha256"]:
                raise ValueError(f"analysis input SHA/size mismatch: {relative}")
    commands = build_commands(package, source, output, entries=entries, reporting_lock=lock_path)
    policy_path = source / "reproduce/comparison-policy-v1.json"
    policy = json.loads(policy_path.read_text())
    output.mkdir(parents=True)
    report = {"schema": "pact.pre-rc-analysis-reproduction/v1", "status": "PASS",
              "package_status": "PROPOSED_NOT_RC1", "manifest_sha256": digest_file(manifest_path),
              "comparison_policy_sha256": digest_file(policy_path), "commands": [], "comparisons": [],
              "not_performed": ["source freeze", "execution smoke/full", "paper build", "clean-room"]}
    for index, argv in enumerate(commands):
        print(f"PRE-RC analysis/rendering step {index + 1}/{len(commands)}", flush=True)
        with (output / f"step-{index + 1}.log").open("wb") as log:
            completed = subprocess.run(argv, cwd=source, stdout=log, stderr=subprocess.STDOUT, timeout=3600, check=False)
        report["commands"].append({"argv": argv, "exit_code": completed.returncode})
        if completed.returncode:
            report["status"] = "FAIL"
            break
    for expected, actual in _comparison_plan(package, output, entries):
        result = compare_json(expected, actual, policy) if actual.is_file() else None
        item = {"expected": str(expected.relative_to(package)), "actual": str(actual.relative_to(output)),
                "expected_sha256": digest_file(expected),
                "differences": result.differences if result else ["missing reproduced output"]}
        if actual.is_file():
            item["actual_sha256"] = digest_file(actual)
        if result is None or not result.equal:
            report["status"] = "FAIL"
        report["comparisons"].append(item)
    (output / "report.json").write_bytes(json_bytes(report))
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--package-root", type=Path, required=True)
    parser.add_argument("--source-root", type=Path, default=REPO_ROOT)
    parser.add_argument("--output-root", type=Path, required=True)
    args = parser.parse_args()
    result = audit(args.package_root, args.source_root, args.output_root)
    print(json.dumps(result, indent=2))
    return 0 if result["status"] == "PASS" else 2


if __name__ == "__main__":
    raise SystemExit(main())
