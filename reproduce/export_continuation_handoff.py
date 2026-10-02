#!/usr/bin/env python3
"""Export a small checksum-bound source/evidence handoff, never publish an RC."""
from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import zipfile
from pathlib import Path

from prepare_staging_revision import digest_file, json_bytes
from execute_release_recipe import PILOT_SHA256


def export(source: Path, reports: Path, output: Path, gate: Path) -> dict:
    source, reports, output, gate = [path.resolve() for path in (source, reports, output, gate)]
    if output.exists() or output.with_suffix(output.suffix + ".sha256").exists():
        raise FileExistsError("handoff export never overwrites a previous bundle")
    if digest_file(gate) != PILOT_SHA256:
        raise ValueError("pilot gate does not match original frozen bytes")
    def git(*args):
        return subprocess.run(["git", *args], cwd=source, capture_output=True, check=True).stdout
    if git("diff", "--check"):
        raise ValueError("unexpected whitespace diagnostics")
    base = git("rev-parse", "HEAD").decode().strip()
    modified = git("diff", "--name-only", "-z").decode().split("\0")
    untracked = git("ls-files", "--others", "--exclude-standard", "-z").decode().split("\0")
    files = sorted({name for name in modified + untracked if name})
    payloads = {}
    for name in files:
        path = source / name
        if not path.is_file() or path.is_symlink() or Path(name).is_absolute() or ".." in Path(name).parts:
            raise ValueError(f"unexpected source change: {name}")
        payloads[f"source/{name}"] = path.read_bytes()
    payloads["tracked-changes.patch"] = git("diff", "--binary")
    payloads["SOURCE_STATE.json"] = json_bytes({
        "branch": git("branch", "--show-current").decode().strip(), "base_commit": base,
        "changes_committed": False, "changes_pushed": False, "package_status": "PROPOSED_NOT_RC1",
        "tracked_modified": [name for name in modified if name], "untracked": [name for name in untracked if name],
        "source_overlay_sha256": {name: hashlib.sha256(data).hexdigest() for name, data in payloads.items() if name.startswith("source/")},
    })
    payloads["README-HANDOFF.md"] = (source / "reproduce/CONTINUATION_HANDOFF.md").read_bytes()
    payloads["supplement/shared/pilot-v9-gate-decision.json"] = gate.read_bytes()
    include = [
        ("continuation-full-analysis", "reports/full-analysis"),
        ("continuation-smoke-plan", "reports/smoke-plan"),
        ("continuation-full-plan", "reports/full-plan"),
        ("continuation-contract-templates", "contracts"),
        ("continuation-paper-check-7", "reports/last-paper-check"),
    ]
    for directory, prefix in include:
        root = reports / directory
        if not root.is_dir():
            raise ValueError(f"required handoff evidence missing: {directory}")
        for path in root.rglob("*"):
            if path.is_file() and path.suffix in {".json", ".log", ".tex", ".pdf", ".png"} and "source" not in path.relative_to(root).parts and "build" not in path.relative_to(root).parts:
                payloads[f"{prefix}/{path.relative_to(root).as_posix()}"] = path.read_bytes()
    for name in ("continuation-make-tests.xml", "v10-readiness-checked.json", "v10-archive-verification.json"):
        payloads[f"reports/{name}"] = (reports / name).read_bytes()
    payloads["references/core-ablation.original-v10.json"] = (reports / "package-staging-v10/expected/statistics/core-ablation.json").read_bytes()
    payloads["NEXT_OWNER_CHECKLIST.json"] = json_bytes({
        "status": "PROPOSED_NOT_RC1", "analysis_commands_completed": True,
        "analysis_reference_passes": 4, "analysis_reference_failures": 1,
        "focused_test_passes": 51, "full_suite_run": False,
        "paper_build_pass": False, "live_smoke_performed": False, "full_benchmark_run": False,
        "pilot_gate_supplied_not_intaked_into_v10": True,
        "remaining": ["approve Core statistical reference/revision", "paper compile and visual QA", "review/live-test candidate execution adapters", "intake pilot gate into next proposal", "review/commit/merge tooling and approved paper", "freeze final source and bind real contracts", "immutable RC1 clean-room verification"],
    })
    checksums = "".join(f"{hashlib.sha256(data).hexdigest()}  {name}\n" for name, data in sorted(payloads.items())).encode()
    payloads["SHA256SUMS.txt"] = checksums
    output.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(output, "x", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as bundle:
        for name, data in sorted(payloads.items()):
            info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o100644 << 16
            bundle.writestr(info, data)
    with zipfile.ZipFile(output) as bundle:
        if bundle.testzip() is not None or len(bundle.infolist()) != len(payloads):
            raise ValueError("handoff ZIP CRC/inventory mismatch")
        for name, data in payloads.items():
            if hashlib.sha256(bundle.read(name)).digest() != hashlib.sha256(data).digest():
                raise ValueError(f"handoff ZIP readback mismatch: {name}")
    sha = digest_file(output)
    output.with_suffix(output.suffix + ".sha256").write_text(f"{sha}  {output.name}\n", encoding="utf-8")
    return {"status": "HANDOFF_READY_NOT_RC1", "archive": str(output), "sha256": sha,
            "size_bytes": output.stat().st_size, "verified_members": len(payloads), "base_commit": base,
            "committed": False, "pushed": False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-root", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--reports-root", type=Path, required=True)
    parser.add_argument("--pilot-gate-file", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(export(args.source_root, args.reports_root, args.output, args.pilot_gate_file), indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
