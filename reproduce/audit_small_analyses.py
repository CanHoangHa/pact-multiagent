#!/usr/bin/env python3
"""PRE-RC analysis comparison for the two small exploratory families only.

This is not final package verification, execution reproduction, or a
clean-room test. Outputs and logs are new, outside the immutable proposal.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "artifact"))
from pact_artifact.reproduction.comparison import compare_json
from pact_artifact.reproduction.reporting import normalize_summary
from prepare_staging_revision import digest_file, json_bytes


def audit(package: Path, source: Path, output: Path) -> dict:
    package, source, output = [p.resolve() for p in (package, source, output)]
    if output == package or package in output.parents or output.exists():
        raise ValueError("output must be a new directory outside the immutable proposal")
    manifest = json.loads((package / "ARTIFACT_MANIFEST.proposed.json").read_text(encoding="utf-8"))
    lock = json.loads((package / "PACKAGE_LOCK.proposed.json").read_text(encoding="utf-8"))
    if lock.get("status") != "PROPOSED":
        raise ValueError("this diagnostic accepts PROPOSED packages only; use final tooling for RC")
    entries = manifest["files"]
    families = {item["family_id"]: item for item in lock["families"]}
    def paths(role, family=None):
        selected = [item for item in entries if item["role"] == role and (family is None or item.get("family_id") == family)]
        selected.sort(key=lambda item: (item.get("shard", ""), item["path"]))
        result = []
        for item in selected:
            relative = Path(item["path"])
            if relative.is_absolute() or ".." in relative.parts:
                raise ValueError("unsafe manifest path")
            path = package / relative
            if path.stat().st_size != item["size_bytes"] or digest_file(path) != item["sha256"]:
                raise ValueError(f"input hash/size mismatch: {relative}")
            result.append(path)
        return result
    def one(role, family=None):
        values = paths(role, family)
        if len(values) != 1:
            raise ValueError(f"expected one {role}, got {len(values)}")
        return values[0]
    def repeat(flag, values):
        return [value for path in values for value in (flag, str(path))]
    protocol = one("runtime_protocol")
    policy_path = source / "reproduce/comparison-policy-v1.json"
    policy = json.loads(policy_path.read_text())
    log_csvs, log_locks = paths("log_linear_episode_csv"), paths("log_linear_cell_plan_lock")
    established_csvs = paths("established_episode_csv", "established-baseline-r1")
    if tuple(map(len, (log_csvs, log_locks, established_csvs))) != (4, 4, 4):
        raise ValueError("expected four CSVs/locks per exploratory family")
    expected = {"log-linear-r2": one("expected_log_linear_summary"),
                "established-baseline-r1": one("expected_established_summary")}
    release = one("release_archive", "established-baseline-r1")
    output.mkdir(parents=True)
    commands = {
        "log-linear-r2": [sys.executable, str(source / "artifact/scripts/analyze.py"),
                          *repeat("--input", log_csvs), *repeat("--cell-plan-lock", log_locks),
                          "--protocol", str(protocol), "--cell-plan-family", "log_linear_exploratory",
                          "--analysis-scope", "LOG_LINEAR", "--output", str(output / "log-linear-r2.json")],
        "established-baseline-r1": [sys.executable, str(source / "artifact/scripts/analyze_established_baseline_extension.py"),
                                    *repeat("--episode-csv", established_csvs), "--release-package", str(release),
                                    "--protocol", str(protocol), "--output", str(output / "established-baseline-r1.json")],
    }
    report = {"schema": "pact.pre-rc-small-analysis-audit/v1", "status": "PASS", "package_status": "PROPOSED_NOT_RC1",
              "manifest_sha256": digest_file(package / "ARTIFACT_MANIFEST.proposed.json"),
              "comparison_policy_sha256": digest_file(policy_path), "comparisons": [],
              "not_performed": ["Primary/Core full analysis", "execution smoke/full", "paper build", "clean-room", "source freeze"]}
    for family_id, command in commands.items():
        print(f"Comparing complete small-family analysis: {family_id}", flush=True)
        actual = output / (family_id + ".json")
        with (output / (family_id + ".log")).open("wb") as log:
            completed = subprocess.run(command, cwd=source, stdout=log, stderr=subprocess.STDOUT, timeout=900, check=False)
        item = {"family_id": family_id, "argv": command, "exit_code": completed.returncode,
                "expected_sha256": digest_file(expected[family_id])}
        if completed.returncode:
            item["differences"] = ["analyzer failed; see family log"]
            report["status"] = "FAIL"
        else:
            if family_id == "log-linear-r2":
                legacy = actual.with_suffix(".legacy.json")
                with legacy.open("xb") as sink:
                    sink.write(actual.read_bytes())
                normalized = normalize_summary(json.loads(actual.read_text(encoding="utf-8")), families[family_id])
                actual.write_bytes(json_bytes(normalized))
            compared = compare_json(expected[family_id], actual, policy)
            item["actual_sha256"] = digest_file(actual)
            item["differences"] = compared.differences
            if not compared.equal:
                report["status"] = "FAIL"
        report["comparisons"].append(item)
    (output / "report.json").write_bytes(json_bytes(report))
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--package-root", required=True, type=Path)
    parser.add_argument("--source-root", type=Path, default=REPO_ROOT)
    parser.add_argument("--output-root", required=True, type=Path)
    args = parser.parse_args()
    report = audit(args.package_root, args.source_root, args.output_root)
    print(json.dumps(report, indent=2))
    return 0 if report["status"] == "PASS" else 2


if __name__ == "__main__":
    raise SystemExit(main())
