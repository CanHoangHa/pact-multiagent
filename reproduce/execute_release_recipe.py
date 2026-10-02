#!/usr/bin/env python3
"""Plan or execute canonical releases, with distinct wiring-smoke evidence.

No image rebuild, budget change, lock rewrite or replacement scientific result.
Execution completion is NOT semantic comparison or final clean-room acceptance.
The default is a dry plan; --execute is required to run Docker.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path, PurePosixPath

from prepare_staging_revision import digest_file, json_bytes

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "artifact"))
PILOT_SHA256 = "837f8f23a0d7294a71733dd0a572d738a8bf7dde99eb265d01244459737f733b"
FAMILIES = {"primary-r2", "ablation-core-r2", "log-linear-r2", "established-baseline-r1"}


def safe_relative(value: str) -> PurePosixPath:
    path = PurePosixPath(value)
    if not value or path.is_absolute() or any(part in {"", ".", ".."} for part in value.split("/")) or "\\" in value or ":" in value:
        raise ValueError(f"unsafe relative path: {value}")
    return path


def verified_payload(root: Path, entry: dict) -> Path:
    path = (root / Path(safe_relative(entry["path"]))).resolve()
    if root not in path.parents or path.is_symlink():
        raise ValueError("payload escapes package or is a symlink")
    if path.stat().st_size != entry["size_bytes"] or digest_file(path) != entry["sha256"]:
        raise ValueError(f"payload SHA/size mismatch: {entry['path']}")
    return path


def unique_entry(entries: list, role: str, family: str | None = None) -> dict:
    selected = [e for e in entries if e.get("role") == role and (family is None or e.get("family_id") == family)]
    if len(selected) != 1:
        raise ValueError(f"expected exactly one {role} for {family}, found {len(selected)}")
    return selected[0]


def archive_members(bundle: zipfile.ZipFile):
    seen = set()
    for info in bundle.infolist():
        if info.is_dir():
            continue
        path = safe_relative(info.filename)
        if path.as_posix().casefold() in seen or (info.external_attr >> 16) & 0o170000 == 0o120000:
            raise ValueError("duplicate or symlink ZIP member")
        seen.add(path.as_posix().casefold())
        yield info, path


def load_member(archive: Path, suffix: str) -> tuple[dict, str]:
    with zipfile.ZipFile(archive) as bundle:
        names = [info.filename for info, _ in archive_members(bundle) if info.filename.endswith(suffix)]
        if len(names) != 1:
            raise ValueError(f"archive needs exactly one {suffix}")
        data = bundle.read(names[0])
    return json.loads(data), hashlib.sha256(data).hexdigest()


def key(value: dict) -> tuple:
    return (value["manifest_id"], value["method_id"], float(value["gamma"]), int(value["seed_slot"]), int(value["repetition_index"]))


def select_smoke(lock: dict, frozen: Path, methods: list[str], *, established: bool) -> list[list]:
    """One lexicographically first authorized N=4 instance, never look at outcomes."""
    plan = lock["cell_plan"]
    planned = {key(cell) for cell in plan["cell_keys"]}
    ids = sorted({cell[0] for cell in planned})
    checksums = lock["bundle"]["manifest_checksums"]
    chosen = None
    with zipfile.ZipFile(frozen) as bundle:
        names = {Path(info.filename).stem: info.filename for info, _ in archive_members(bundle) if "/manifests/" in info.filename and info.filename.endswith(".json")}
        for episode_id in ids:
            data = bundle.read(names[episode_id])
            manifest_path = f"artifact/data/confirmatory_v6_frozen/manifests/{episode_id}.json"
            if hashlib.sha256(data).hexdigest() != checksums[manifest_path]:
                raise ValueError("frozen smoke manifest differs from release lock")
            value = json.loads(data)
            if int(value["notes"]["overlap"]["N"]) == 4:
                chosen = episode_id
                break
    if chosen is None:
        raise ValueError("authorized shard has no N=4 smoke manifest")
    controls = sorted({cell[2:] for cell in planned if cell[0] == chosen})
    if not established:
        # Prefer the primary gamma and the smallest locked seed/repetition.
        controls = [min(controls, key=lambda c: (c[0] != 1.0, c))]
    requested = [[chosen, method, *control] for method in methods for control in controls]
    for cell in requested:
        authorization_key = (cell[0], "pact", *cell[2:]) if established else tuple(cell)
        if authorization_key not in planned:
            raise ValueError("smoke method/control absent from authorized lock")
    return sorted(requested)


def build_plan(package: Path, kind: str, *, diagnostic: bool = False, pilot_gate: Path | None = None) -> dict:
    if kind not in {"smoke", "full"}:
        raise ValueError("kind must be smoke or full")
    package = package.resolve()
    suffix = ".proposed" if diagnostic else ""
    lock_path = package / f"PACKAGE_LOCK{suffix}.json"
    lock = json.loads(lock_path.read_text(encoding="utf-8"))
    entries = json.loads((package / f"ARTIFACT_MANIFEST{suffix}.json").read_text(encoding="utf-8"))["files"]
    if diagnostic:
        if lock.get("status") != "PROPOSED":
            raise ValueError("diagnostic proposal must retain PROPOSED status")
    else:
        from pact_artifact.reproduction.package import verify_package
        verified = verify_package(package, phase="final", scan_rows=True)
        if verified.exit_code:
            raise ValueError("final package verification failed: " + json.dumps(verified.as_dict()))
        from rerun_contract import _source_commit
        if _source_commit(ROOT) != lock["submission_source"]["commit"]:
            raise ValueError("recipe source is not the clean locked submission revision")
    families = lock["families"]
    if {family["family_id"] for family in families} != FAMILIES or len(families) != 4:
        raise ValueError("expected exactly four canonical families")
    frozen = verified_payload(package, unique_entry(entries, "frozen_inputs_archive"))
    if pilot_gate is None:
        gate_entry = unique_entry(entries, "frozen_pilot_gate")
        pilot_gate = verified_payload(package, gate_entry)
    elif not diagnostic:
        raise ValueError("external pilot gate is allowed only for explicit proposal diagnostics")
    pilot_gate = pilot_gate.resolve()
    if digest_file(pilot_gate) != PILOT_SHA256:
        raise ValueError("pilot gate is not the frozen released gate")
    steps = []
    archives = {str(frozen)}
    images = []
    for family in families:
        family_id = family["family_id"]
        established = family_id == "established-baseline-r1"
        release = verified_payload(package, unique_entry(entries, "release_archive", family_id))
        tar = verified_payload(package, unique_entry(entries, "docker_image_tar", family_id))
        image = family["image"]
        if digest_file(tar) != image["tar_sha256"] or tar.stat().st_size != image["tar_size_bytes"]:
            raise ValueError("TAR identity does not match family lock")
        archives.add(str(release))
        images.append({"family_id": family_id, "tar": str(tar), "config_digest": image["image_config_digest"], "execution_identity": image["release_execution_image"]})
        shards = ["01"] if kind == "smoke" else ["01", "02", "03", "04"]
        for shard in shards:
            cell_lock, _ = load_member(release, f"locks/shard-{shard}/cell_plan_lock.json")
            descriptor, _ = load_member(release, f"releases/shard-{shard}/release.json")
            contract = family["shard_contracts"][shard]
            if cell_lock["cell_plan_checksum"] != contract["cell_plan_checksum"] or descriptor["release_checksum"] != contract["release_checksum"]:
                raise ValueError("release/shard checksum differs from package lock")
            selection = select_smoke(cell_lock, frozen, family["methods"], established=established) if kind == "smoke" else None
            prefix = f"artifact/data/{family['release_directory']}"
            args = ["--release", f"{prefix}/releases/shard-{shard}/release.json", "--manifest-list", f"{prefix}/runlists/shard-{shard}.txt", "--methods", ",".join(family["methods"]), "--parameters", "artifact/configs/parameters.yaml"]
            if established:
                args += ["--protocol", "artifact/configs/runtime_protocol_v5.yaml", "--output-root", "/outputs", "--resume"]
                if selection:
                    args += ["--readiness-manifest-list", "/replication_tools/readiness.txt"]
                script = "artifact/scripts/run_extension_baselines.py"
                output_csv = None
            else:
                args += ["--pilot-gate-report", "/inputs/pilot-v9-gate-decision.json", "--resume", "--run-id", cell_lock["run_id"], "--runs-root", "/outputs/raw", "--output", cell_lock["output"]]
                output_csv = cell_lock["output"].removeprefix("/outputs/")
                safe_relative(output_csv)
                script = "artifact/scripts/run_slice.py"
                if selection:
                    args = ["--selection", "/replication_tools/selection.json", "--report", "/outputs/smoke-report.json", "--", *args]
                    script = "/replication_tools/runtime_smoke_cells.py"
            archive_path = cell_lock["archive_path"].removeprefix("/workspace/artifact/data/")
            safe_relative(archive_path)
            steps.append({"family_id": family_id, "shard": shard, "script": script, "argv": args,
                          "expected_cells": len(selection) if selection else family["cells_per_shard"],
                          "selection": selection, "output_csv": output_csv, "archive_path": archive_path,
                          "archive_sha256": cell_lock["archive_sha256"], "identity": {
                              "execution_image": image["release_execution_image"], "cell_plan_checksum": contract["cell_plan_checksum"],
                              "manifest_list_checksum": contract["manifest_list_checksum"], "protocol_checksum": family["protocol_checksum"],
                              "parameters_checksum": family["parameters_checksum"], "release_checksum": contract["release_checksum"],
                          }})
    total = sum(step["expected_cells"] for step in steps)
    if total != (30 if kind == "smoke" else 1292760):
        raise ValueError(f"unexpected canonical {kind} count: {total}")
    return {"schema": "pact.canonical-execution-plan/v1", "kind": kind,
            "package_lock_sha256": digest_file(lock_path), "diagnostic_proposal": diagnostic,
            "expected_cells": total, "pilot_gate": str(pilot_gate), "pilot_gate_sha256": PILOT_SHA256,
            "input_archives": sorted(archives), "images": images, "steps": steps,
            "smoke_scope": "N4 wiring only, not readiness, performance or scientific evidence" if kind == "smoke" else None}


def extract_inputs(archives: list[str], destination: Path) -> None:
    """Strip only the documented artifact/data prefix; never alter input bytes."""
    for archive in archives:
        with zipfile.ZipFile(archive) as bundle:
            members = list(archive_members(bundle))
            required = sum(info.file_size for info, _ in members)
            if shutil.disk_usage(destination).free < required + 1024**3:
                raise ValueError("insufficient disk for immutable input extraction")
            for info, relative in members:
                value = relative.as_posix().removeprefix("artifact/data/")
                target = destination / Path(safe_relative(value))
                target.parent.mkdir(parents=True, exist_ok=True)
                if target.exists():
                    with bundle.open(info) as stream:
                        digest = hashlib.file_digest(stream, "sha256").hexdigest()
                    if digest_file(target) != digest:
                        raise ValueError("overlapping input archives have different content")
                else:
                    with bundle.open(info) as source, target.open("xb") as sink:
                        shutil.copyfileobj(source, sink, length=1024 * 1024)


def docker_command(image: dict, step: dict, data: Path, gate: Path, output: Path, helpers: Path) -> list[str]:
    return ["docker", "run", "--rm", "--init", "--platform", "linux/amd64", "--read-only",
            "--tmpfs", "/tmp:rw,noexec,nosuid,size=512m", "-e", f"PACT_EXECUTION_IMAGE={image['execution_identity']}",
            "--mount", f"type=bind,source={data},target=/workspace/artifact/data,readonly",
            "--mount", f"type=bind,source={gate},target=/inputs/pilot-v9-gate-decision.json,readonly",
            "--mount", f"type=bind,source={helpers},target=/replication_tools,readonly",
            "--mount", f"type=bind,source={output},target=/outputs",
            image["config_digest"], step["script"], *step["argv"]]


def verify_result(step: dict, output: Path) -> int:
    if step["family_id"] == "established-baseline-r1":
        metadata = json.loads((output / "extension-metadata.json").read_text())
        expected_status = "readiness_smoke_completed" if step["selection"] else "completed"
        if metadata["status"] != expected_status or metadata["expected_cells"] != step["expected_cells"] or metadata["completed_cells"] != step["expected_cells"]:
            raise ValueError("established completion metadata does not match recipe")
        records = [json.loads(line) for line in (output / "extension-cells.journal.jsonl").read_text().splitlines()]
        keys = [tuple(record["cell_key"]) for record in records]
        if len(keys) != step["expected_cells"] or len(set(keys)) != len(keys):
            raise ValueError("established missing/duplicate journal cells")
        if step["selection"] and set(keys) != {tuple(cell) for cell in step["selection"]}:
            raise ValueError("established smoke control set differs from locked selection")
        # Canonical runner evaluates and hashes each terminal trace before journal commit.
        for record in records:
            if record["status"] != "completed" or not math.isfinite(float(record["modeled_social_cost"])):
                raise ValueError("invalid established evaluated journal result")
        return len(keys)
    csv_path = output / step["output_csv"]
    seen = set()
    with csv_path.open(encoding="utf-8", newline="") as stream:
        for row in csv.DictReader(stream):
            cell = (row["episode_id"], row["method"], float(row["gamma"]), int(row["seed_slot"]), int(row["repetition_index"]))
            if cell in seen:
                raise ValueError("duplicate evaluated CSV cell")
            seen.add(cell)
            for name, expected in step["identity"].items():
                if row.get(name) != expected:
                    raise ValueError(f"evaluated result identity mismatch: {name}")
            if not math.isfinite(float(row["modeled_social_cost"])):
                raise ValueError("non-finite evaluated objective")
    if len(seen) != step["expected_cells"] or (step["selection"] and seen != {tuple(cell) for cell in step["selection"]}):
        raise ValueError("evaluated CSV keys/count do not match recipe")
    if step["selection"]:
        smoke = json.loads((output / "smoke-report.json").read_text())
        if smoke["status"] != "SMOKE_COMPLETED_NOT_SHARD_CLOSURE" or smoke["completed_cells"] != len(seen):
            raise ValueError("canonical smoke report is incomplete")
    else:
        with Path(str(csv_path) + ".journal.jsonl").open() as stream:
            if sum(1 for line in stream if line.strip()) != len(seen):
                raise ValueError("full CSV/journal counts differ")
    return len(seen)


def execute(plan: dict, output: Path) -> dict:
    subprocess.run(["docker", "info"], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, timeout=30)
    data = output / "workspace/artifact/data"
    data.mkdir(parents=True)
    extract_inputs(plan["input_archives"], data)
    images = {image["family_id"]: image for image in plan["images"]}
    for image in images.values():
        with (output / f"load-{image['family_id']}.log").open("wb") as log:
            subprocess.run(["docker", "load", "--input", image["tar"]], stdout=log, stderr=subprocess.STDOUT, check=True, timeout=600)
        actual = subprocess.run(["docker", "image", "inspect", image["config_digest"], "--format", "{{.Id}}"], check=True, capture_output=True, text=True).stdout.strip()
        if actual != image["config_digest"]:
            raise ValueError("loaded Docker config identity differs")
    completed = 0
    reports = []
    for number, step in enumerate(plan["steps"], 1):
        print(f"{plan['kind']} canonical execution {number}/{len(plan['steps'])}: {step['family_id']} shard {step['shard']}", flush=True)
        archive = data / step["archive_path"]
        if not archive.exists():
            # Historical Primary r2 binds the preceding runtime directory name.
            sources = [path for path in data.rglob(archive.name) if digest_file(path) == step["archive_sha256"]]
            if not sources:
                raise ValueError("locked manifest archive unavailable")
            archive.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(sources[0], archive)
        if digest_file(archive) != step["archive_sha256"]:
            raise ValueError("locked manifest archive SHA differs")
        step_output = output / "runs" / step["family_id"] / f"shard-{step['shard']}"
        step_output.mkdir(parents=True)
        helpers = output / "helpers" / step["family_id"] / f"shard-{step['shard']}"
        helpers.mkdir(parents=True)
        shutil.copyfile(ROOT / "reproduce/runtime_smoke_cells.py", helpers / "runtime_smoke_cells.py")
        if step["selection"]:
            (helpers / "selection.json").write_bytes(json_bytes({"cell_keys": step["selection"]}))
            (helpers / "readiness.txt").write_text(f"artifact/data/confirmatory_v6_frozen/manifests/{step['selection'][0][0]}.json\n", encoding="utf-8")
        command = docker_command(images[step["family_id"]], step, data, Path(plan["pilot_gate"]), step_output, helpers)
        with (step_output / "container.log").open("wb") as log:
            subprocess.run(command, stdout=log, stderr=subprocess.STDOUT, check=True, timeout=3600 if plan["kind"] == "smoke" else 31 * 86400)
        count = verify_result(step, step_output)
        completed += count
        reports.append({"family_id": step["family_id"], "shard": step["shard"], "completed_cells": count, "argv": command})
    return {"schema": "pact.canonical-execution-report/v1", "status": "EXECUTION_COMPLETED",
            "kind": plan["kind"], "verification_scope": "canonical execution identity/counts and finite evaluated objectives only",
            "semantic_comparison_performed": False, "clean_room_acceptance": False,
            "diagnostic_proposal": plan["diagnostic_proposal"], "expected_cells": plan["expected_cells"],
            "completed_cells": completed, "completed_families": len({step["family_id"] for step in reports}), "steps": reports}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--package-root", type=Path, required=True)
    parser.add_argument("--output-root", type=Path, required=True)
    parser.add_argument("--kind", choices=("smoke", "full"), required=True)
    parser.add_argument("--diagnostic-proposal", action="store_true")
    parser.add_argument("--pilot-gate-file", type=Path)
    parser.add_argument("--execute", action="store_true")
    args = parser.parse_args()
    output, package = args.output_root.resolve(), args.package_root.resolve()
    if output.exists() or output == package or package in output.parents:
        raise ValueError("recipe output must be new and outside immutable package")
    plan = build_plan(package, args.kind, diagnostic=args.diagnostic_proposal, pilot_gate=args.pilot_gate_file)
    output.mkdir(parents=True)
    (output / "plan.json").write_bytes(json_bytes(plan))
    report = {"status": "DRY_RUN_PLAN_VERIFIED", "kind": args.kind, "expected_cells": plan["expected_cells"], "execution_performed": False}
    if args.execute:
        try:
            report = execute(plan, output)
        except Exception as error:
            report = {"status": "EXECUTION_FAILED", "kind": args.kind, "error": f"{type(error).__name__}: {error}", "clean_room_acceptance": False}
            (output / "report.json").write_bytes(json_bytes(report))
            raise
    (output / "report.json").write_bytes(json_bytes(report))
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
