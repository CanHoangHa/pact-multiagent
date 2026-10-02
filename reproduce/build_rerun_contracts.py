#!/usr/bin/env python3
"""Prepare portable execution contracts; bind them only to an approved clean source.

Unbound templates are explicit, non-executable proposals. They never satisfy
the final package's smoke_contract/full_rerun_contract gates.
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
from pathlib import Path

from prepare_staging_revision import json_bytes, digest_file


def build(kind: str, submission_commit: str | None) -> dict:
    if kind not in {"smoke", "full"}:
        raise ValueError("unknown rerun kind")
    if submission_commit is not None and not re.fullmatch(r"[0-9a-f]{40}", submission_commit):
        raise ValueError("submission commit must be an exact Git revision")
    return {
        "schema": "pact.replication-rerun-contract/v1" if submission_commit else "pact.replication-rerun-contract-template/v1",
        "kind": kind, "submission_commit": submission_commit,
        "steps": [{"id": f"canonical-{kind}-execution", "cwd": "source",
                   "argv": ["python", "${SOURCE_ROOT}/reproduce/execute_release_recipe.py",
                            "--package-root", "${PACKAGE_ROOT}", "--kind", kind,
                            "--output-root", "${OUTPUT_ROOT}/execution", "--execute"],
                   "timeout_seconds": 3600 if kind == "smoke" else 31 * 86400}],
        "postconditions": {
            "required_files": ["${OUTPUT_ROOT}/execution/report.json"],
            "json_equals": [{"path": "${OUTPUT_ROOT}/execution/report.json", "values": {
                "status": "EXECUTION_COMPLETED", "kind": kind, "completed_families": 4,
                "expected_cells": 30 if kind == "smoke" else 1292760,
                "completed_cells": 30 if kind == "smoke" else 1292760,
            }}],
        },
    }


def write_contracts(output: Path, *, source: Path, submission_commit: str | None = None) -> dict:
    if output.exists():
        raise FileExistsError("contract output directory must be new")
    if submission_commit:
        actual = subprocess.run(["git", "rev-parse", "HEAD"], cwd=source, check=True, capture_output=True, text=True).stdout.strip()
        dirty = subprocess.run(["git", "status", "--porcelain"], cwd=source, check=True, capture_output=True, text=True).stdout
        if actual != submission_commit or dirty.strip():
            raise ValueError("final contracts require the exact clean approved source checkout")
        if not (source / "reproduce/execute_release_recipe.py").is_file():
            raise ValueError("approved source lacks the execution recipe")
    output.mkdir(parents=True)
    receipts = []
    for kind in ("smoke", "full"):
        suffix = ".json" if submission_commit else ".template.json"
        path = output / (kind + "_rerun_contract" + suffix)
        path.write_bytes(json_bytes(build(kind, submission_commit)))
        receipts.append({"path": path.name, "sha256": digest_file(path),
                         "role": ("smoke_contract" if kind == "smoke" else "full_rerun_contract") if submission_commit else "rerun_contract_template"})
    report = {"status": "SOURCE_BOUND_CONTRACTS_CREATED" if submission_commit else "TEMPLATES_READY_FINAL_SOURCE_REQUIRED",
              "submission_commit": submission_commit, "files": receipts,
              "execution_performed": False, "requires_frozen_pilot_gate": True}
    (output / "report.json").write_bytes(json_bytes(report))
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-root", type=Path, required=True)
    parser.add_argument("--source-root", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--submission-commit")
    args = parser.parse_args()
    print(json.dumps(write_contracts(args.output_root, source=args.source_root, submission_commit=args.submission_commit), indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
