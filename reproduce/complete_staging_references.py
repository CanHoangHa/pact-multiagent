#!/usr/bin/env python3
"""Intake committed references into a new PROPOSED staging revision.

Historical references are preserved byte-for-byte. Metadata amendments are
separate, audited copies; this never freezes source or publishes an RC.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
import zipfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "artifact"))
from pact_artifact.reproduction.reporting import normalize_summary
from prepare_staging_revision import extract_verified, digest_file, json_bytes, _git
from review_staging_archive import _relative

REFERENCES = {
    "primary": ("primary-r2", "expected_primary_summary", "primary_episode_csv"),
    "core-ablation": ("ablation-core-r2", "expected_core_ablation_summary", "core_ablation_episode_csv"),
    "log-linear": ("log-linear-r2", "expected_log_linear_summary", "log_linear_episode_csv"),
    "pact-reference": (None, "expected_pact_reference_report", None),
}
SOURCE_FILES = (
    "artifact/pact_artifact/reproduction/reporting.py",
    "artifact/pact_artifact/reproduction/comparison.py",
    "artifact/scripts/analyze.py", "artifact/scripts/render_manuscript.py",
    "artifact/scripts/render_results.py", "artifact/scripts/reproduce_results.py",
    "reproduce/reproduce_analysis.py", "reproduce/comparison-policy-v1.json",
)
CORE_REFERENCE = "artifact/results/statistics/confirmatory-v6-active-v5-r2-core-ablation.json"
CORE_AMENDMENT = "artifact/results/statistics/amendments/2026-10-03-core-ablation-holm.json"


def refresh_tooling(output: Path, source: Path, report_path: Path) -> dict:
    """Update only a locally assembled proposal with the final tested patches."""
    output, source, report_path = [p.resolve() for p in (output, source, report_path)]
    if report_path.exists() or report_path == output or output in report_path.parents:
        raise ValueError("refresh report must be new and outside the proposal")
    manifest = json.loads((output / "ARTIFACT_MANIFEST.proposed.json").read_text(encoding="utf-8"))
    lock = json.loads((output / "PACKAGE_LOCK.proposed.json").read_text(encoding="utf-8"))
    if lock.get("status") != "PROPOSED":
        raise ValueError("cannot refresh immutable RC tooling")
    entries = {entry["path"]: entry for entry in manifest["files"]}
    receipt_path = "reports/REFERENCE_INTAKE.json"
    receipt = json.loads((output / receipt_path).read_text(encoding="utf-8"))
    extra_files = [
        "reproduce/complete_staging_references.py", "reproduce/audit_small_analyses.py",
        "reproduce/audit_proposed_readiness.py", "reproduce/export_proposed_archive.py",
        "reproduce/prepare_staging_revision.py", "reproduce/review_staging_archive.py",
        "artifact/tests/test_replication_analysis_entrypoints.py",
        *[f"artifact/tests/coordination/{name}.py" for name in (
            "test_replication_reporting", "test_export_proposed_archive", "test_prepare_staging_revision",
            "test_proposed_readiness_audit", "test_staging_archive_review")],
    ]
    def put(relative, data, role):
        path = output / _relative(relative)
        if output not in path.resolve().parents:
            raise ValueError("refresh path escapes output")
        if relative in entries:
            if digest_file(path) != entries[relative]["sha256"]:
                raise ValueError(f"proposal payload changed before refresh: {relative}")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        entries[relative] = {"path": relative, "role": role, "sha256": hashlib.sha256(data).hexdigest(), "size_bytes": len(data)}
    tools = []
    for relative in (*SOURCE_FILES, *extra_files):
        data = (source / relative).read_bytes()
        path = output / relative
        if relative in entries and path.read_bytes() != data:
            put("reports/pre-refresh-tooling/" + relative, path.read_bytes(), "historical_tooling")
        put(relative, data, "reproduction_tooling")
        tools.append({"path": relative, "sha256": entries[relative]["sha256"]})
    put("reports/pre-refresh-tooling/REFERENCE_INTAKE.json", (output / receipt_path).read_bytes(), "historical_intake_metadata")
    receipt["tooling_files"] = tools
    put(receipt_path, json_bytes(receipt), "intake_report")
    patch = subprocess.run(["git", "diff", "--binary", "HEAD"], cwd=source, check=True, capture_output=True).stdout
    put("reports/UNCOMMITTED_TOOLING.patch", patch, "source_patch")
    manifest["files"] = sorted(entries.values(), key=lambda entry: entry["path"].encode())
    raw = json_bytes(manifest)
    (output / "ARTIFACT_MANIFEST.proposed.json").write_bytes(raw)
    sums = {entry["path"]: entry["sha256"] for entry in manifest["files"]}
    sums["ARTIFACT_MANIFEST.proposed.json"] = hashlib.sha256(raw).hexdigest()
    data = "".join(f"{sums[path]}  {path}\n" for path in sorted(sums, key=str.encode)).encode()
    (output / "SHA256SUMS.proposed.txt").write_bytes(data)
    result = {"status": "PROPOSED_NOT_RC1", "tooling_files": tools,
              "manifest_sha256": hashlib.sha256(raw).hexdigest(), "sums_sha256": hashlib.sha256(data).hexdigest(),
              "runtime_and_reference_files_unchanged": True}
    with report_path.open("xb") as sink:
        sink.write(json_bytes(result))
    return result


def complete(archive: Path, output: Path, source: Path, report_path: Path, *, resume_verified_copy: bool = False) -> dict:
    archive, output, source, report_path = [p.resolve() for p in (archive, output, source, report_path)]
    if report_path.exists() or report_path == archive or report_path == output or output in report_path.parents:
        raise ValueError("report must be a new file outside input and output")
    revision = _git(source, "rev-parse", "HEAD").decode().strip()
    # Verify input bytes during extraction; no file in the input ZIP is changed.
    if resume_verified_copy:
        # Recover only our interrupted pre-assembly copy. Require the exact
        # original manifest and rehash every base payload before assembly.
        raw = (output / "ARTIFACT_MANIFEST.proposed.json").read_bytes()
        with zipfile.ZipFile(archive) as bundle:
            names = [n for n in bundle.namelist() if n.endswith("ARTIFACT_MANIFEST.proposed.json")]
            roots = [n for n in names if all(other.startswith(n.removesuffix("ARTIFACT_MANIFEST.proposed.json")) for other in names)]
            if len(roots) != 1 or raw != bundle.read(roots[0]):
                raise ValueError("interrupted copy no longer has the exact input manifest")
        manifest = json.loads(raw)
        for index, entry in enumerate(manifest["files"]):
            path = output / _relative(entry["path"])
            if output not in path.resolve().parents:
                raise ValueError("interrupted-copy payload escapes output root")
            if path.is_symlink() or path.stat().st_size != entry["size_bytes"] or digest_file(path) != entry["sha256"]:
                raise ValueError(f"interrupted-copy payload mismatch: {entry['path']}")
            if index % 25 == 0:
                print(f"reverified-base {index + 1}/{len(manifest['files'])}", flush=True)
        omitted = []
    else:
        manifest, _, omitted = extract_verified(archive, output)
    if omitted:
        raise ValueError("unexpected caches in verified v9 input")
    entries = {item["path"]: item for item in manifest["files"]}
    lock = json.loads((output / "PACKAGE_LOCK.proposed.json").read_text(encoding="utf-8"))
    families = {family["family_id"]: family for family in lock["families"]}

    def put(relative: str, data: bytes, role: str, **identity):
        relative = _relative(relative)
        path = output / relative
        if output not in path.resolve().parents:
            raise ValueError("derived output path escapes package")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        entries[relative] = {"path": relative, "role": role, "sha256": hashlib.sha256(data).hexdigest(),
                             "size_bytes": len(data), **identity}

    for relative in ("ARTIFACT_MANIFEST.proposed.json", "SHA256SUMS.proposed.txt",
                     "PACKAGE_LOCK.proposed.json", "README-HANDOFF.txt",
                     "reports/MISSING_INPUTS.json", "reports/STAGING_REVISION.json"):
        put("reports/historical-v9/" + relative, (output / relative).read_bytes(), "historical_intake_metadata")
    receipts = []
    staged_references = {}
    for name in REFERENCES:
        path = output / f"expected/statistics/{name}.json"
        if path.is_file():
            staged_references[name] = path.read_bytes()

    for name, (family_id, role, csv_role) in REFERENCES.items():
        original_path = f"artifact/results/statistics/confirmatory-v6-active-v5-r2-{name}.json"
        data = _git(source, "show", f"{revision}:{original_path}")
        original = json.loads(data)
        # A filename/commit alone is insufficient: bind all summary inputs to
        # the verified CSV inventory before accepting it as a reference.
        if csv_role:
            expected_inputs = sorted(item["sha256"] for item in entries.values() if item["role"] == csv_role)
            actual_inputs = sorted(item["sha256"] for item in original.get("input_files", []))
            if len(expected_inputs) != 4 or actual_inputs != expected_inputs:
                raise ValueError(f"committed reference does not match staged CSVs: {name}")
            normalized = normalize_summary(original, families[family_id])
        else:
            if original.get("status") != "PASS":
                raise ValueError("historical PACT reference report did not pass")
            normalized = original
        if name in staged_references:
            put(f"expected/historical-input/{name}.json", staged_references[name],
                "historical_analysis_reference", **({"family_id": family_id} if family_id else {}))
        historical = f"expected/source-{revision[:12]}/{name}.json"
        derived = f"expected/statistics/{name}.json"
        put(historical, data, "source_analysis_reference")
        put(derived, json_bytes(normalized) if csv_role else data, role,
            **({"family_id": family_id} if family_id else {}))
        changed = [key for key in sorted(set(original) | set(normalized)) if original.get(key) != normalized.get(key) or (key in original) != (key in normalized)]
        receipts.append({"source_revision": revision, "source_path": original_path,
                         "historical_path": historical, "historical_sha256": entries[historical]["sha256"],
                         "derived_path": derived, "derived_sha256": entries[derived]["sha256"],
                         "changed_top_level_metadata": changed,
                         "statistics_recomputed": False,
                         "input_csv_sha256_verified": bool(csv_role),
                         "requires_fresh_overlap_check": name == "pact-reference"})

    amendment_data = _git(source, "show", f"{revision}:{CORE_AMENDMENT}")
    amendment = json.loads(amendment_data)
    canonical_core = _git(source, "show", f"{revision}:{CORE_REFERENCE}")
    canonical_sha = hashlib.sha256(canonical_core).hexdigest()
    if amendment.get("status") != "APPROVED" or amendment.get("decision") != "USE_CURRENT_COMMITTED_ANALYZER_OUTPUT":
        raise ValueError("Core analysis-reference amendment is not approved")
    if amendment.get("canonical_reference_sha256") != canonical_sha:
        raise ValueError("Core amendment does not bind the canonical source reference")
    if "core-ablation" not in staged_references:
        raise ValueError("Core historical reference is missing from input staging")
    historical_sha = hashlib.sha256(staged_references["core-ablation"]).hexdigest()
    if amendment.get("historical_v10_reference_sha256") != historical_sha:
        raise ValueError("Core amendment does not bind the historical staging reference")
    canonical_values = {
        item["method"]: {
            "bootstrap_p_two_sided": item["bootstrap_p_two_sided"],
            "holm_adjusted_p": item["holm_adjusted_p"],
        }
        for item in json.loads(canonical_core)["ablations"]
    }
    if amendment.get("canonical_values") != canonical_values:
        raise ValueError("Core amendment values differ from the canonical source reference")
    put("expected/amendments/core-ablation-holm.json", amendment_data,
        "analysis_reference_amendment", family_id="ablation-core-r2")

    tools = []
    for relative in SOURCE_FILES:
        data = (source / relative).read_bytes()
        if relative in entries:
            put("reports/historical-v9/tooling/" + relative, (output / relative).read_bytes(), "historical_tooling")
        put(relative, data, "reproduction_tooling")
        tools.append({"path": relative, "sha256": entries[relative]["sha256"]})
    patch = subprocess.run(["git", "diff", "--binary", "HEAD"], cwd=source, capture_output=True, check=True).stdout
    put("reports/UNCOMMITTED_TOOLING.patch", patch, "source_patch")
    # The new module is untracked: its exact bytes are separately inventoried
    # above. Never describe this mixed checkout as a committed source release.
    blockers = ["Team-approved final source commit/tree/archive including paper and tooling",
                "Final-source-bound smoke_contract and full_rerun_contract",
                "Analysis comparison, smoke execution, paper build and clean-room acceptance"]
    original_families = json.loads((output / "PACKAGE_LOCK.proposed.json").read_text())["families"]
    lock["unresolved_blockers"] = blockers
    if lock["families"] != original_families:
        raise ValueError("runtime identities unexpectedly changed")
    put("PACKAGE_LOCK.proposed.json", json_bytes(lock), "package_lock_proposal")
    provenance = {"schema": "pact.staging-reference-intake/v1", "status": "PROPOSED_NOT_RC1",
                  "input_archive_sha256": digest_file(archive), "reference_source_revision": revision,
                  "references": receipts, "tooling_files": tools,
                  "tooling_status": "LOCAL_UNCOMMITTED_PATCH_NOT_FINAL_SOURCE",
                  "runtime_families_unchanged": True, "submission_source_unchanged": True,
                  "operator_closures_unchanged": True,
                  "not_performed": ["final source freeze", "analysis comparison", "smoke/full execution", "paper build", "clean-room"]}
    put("reports/REFERENCE_INTAKE.json", json_bytes(provenance), "intake_report")
    put("reports/MISSING_INPUTS.json", json_bytes({"status": "PROPOSED_NOT_RC1", "missing_roles": ["smoke_contract", "full_rerun_contract"], "blockers": blockers}), "intake_report")
    put("README-HANDOFF.txt", (
        "Derived staging v10: PROPOSED_NOT_RC1. Original v8/v9 and operator archives are unchanged.\n"
        f"Historical reference JSONs were read from Git commit {revision}.\n"
        "Reporting-only reference copies retain statistics and classify Log-linear as exploratory, per family lock.\n"
        "Tooling includes uncommitted patches: commit/review them before freezing final source.\n"
        "No final source identity, smoke/full contract, execution PASS or clean-room PASS is invented.\n"
        "Read reports/REFERENCE_INTAKE.json and reports/MISSING_INPUTS.json.\n"
    ).encode(), "package_metadata")
    manifest["files"] = sorted(entries.values(), key=lambda item: item["path"].encode())
    raw_manifest = json_bytes(manifest)
    (output / "ARTIFACT_MANIFEST.proposed.json").write_bytes(raw_manifest)
    sums = {entry["path"]: entry["sha256"] for entry in manifest["files"]}
    sums["ARTIFACT_MANIFEST.proposed.json"] = hashlib.sha256(raw_manifest).hexdigest()
    raw_sums = "".join(f"{sums[path]}  {path}\n" for path in sorted(sums, key=str.encode)).encode()
    (output / "SHA256SUMS.proposed.txt").write_bytes(raw_sums)
    result = {"status": "PROPOSED_NOT_RC1", "output_root": str(output),
              "manifest_sha256": hashlib.sha256(raw_manifest).hexdigest(),
              "sums_sha256": hashlib.sha256(raw_sums).hexdigest(), "provenance": provenance}
    report_path.parent.mkdir(parents=True, exist_ok=True)
    with report_path.open("xb") as sink:
        sink.write(json_bytes(result))
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path)
    parser.add_argument("--output-root", type=Path, required=True)
    parser.add_argument("--source-root", type=Path, default=REPO_ROOT)
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--resume-verified-copy", action="store_true", help="rehash an interrupted pre-assembly copy")
    parser.add_argument("--refresh-tooling", action="store_true", help="refresh only this local PROPOSED assembly before export")
    args = parser.parse_args()
    if args.refresh_tooling:
        result = refresh_tooling(args.output_root, args.source_root, args.report)
    else:
        if not args.archive:
            parser.error("--archive is required for initial assembly")
        result = complete(args.archive, args.output_root, args.source_root, args.report, resume_verified_copy=args.resume_verified_copy)
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
