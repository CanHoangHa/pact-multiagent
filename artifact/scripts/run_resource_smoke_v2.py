"""Run the frozen N=4/N=32, validation-worker-2x HiGHS resource smoke."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import subprocess
import sys
from collections import Counter
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
PACKAGE = ROOT / (
    "artifact/interaction_graph_v3/workload_revision_v3/"
    "benchmark_package_highs_v1_20260917"
)
PROTOCOL = ROOT / "artifact/configs/runtime_protocol.yaml"
PARAMETERS = ROOT / "artifact/configs/parameters.yaml"
CANDIDATE_RELATIVE_ROOT = Path(
    "artifact/interaction_graph_v3/workload_revision_v3/"
    "episode_manifests_candidate_v3_20260916"
)


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _canonical_lf_sha256(path: Path) -> str:
    """Hash a manifest using the release index's canonical-LF contract."""

    return hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def choose_cases(candidate_root: Path | None = None) -> dict[int, dict[str, object]]:
    """Choose cases from metadata only; never inspect a method outcome."""

    candidate_root = (
        ROOT / CANDIDATE_RELATIVE_ROOT
        if candidate_root is None
        else candidate_root.resolve()
    )
    candidates: dict[int, list[dict[str, object]]] = {4: [], 32: []}
    for shard in sorted((PACKAGE / "physical_shards").glob("shard-*.jsonl")):
        for line in shard.read_text(encoding="utf-8").splitlines():
            row = json.loads(line)
            task_count = int(row["task_count"])
            if task_count in candidates and "/sensitivity_w2_v2x/" in row["path"]:
                candidates[task_count].append(row)
    selected: dict[int, dict[str, object]] = {}
    for task_count, rows in candidates.items():
        if not rows:
            raise RuntimeError(f"no N={task_count}, validation-worker-2x case in package")
        row = min(rows, key=lambda item: str(item["manifest_id"]))
        relative = Path(str(row["path"])).relative_to(CANDIDATE_RELATIVE_ROOT)
        manifest = candidate_root / relative
        if not manifest.is_file():
            raise FileNotFoundError(
                f"external candidate payload is not mounted: {manifest}"
            )
        if _canonical_lf_sha256(manifest) != row["sha256"]:
            raise ValueError(f"candidate manifest checksum mismatch: {manifest}")
        selected[task_count] = {**row, "resolved_path": str(manifest)}
    return selected


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output-root",
        type=Path,
        default=ROOT / "artifact/results/resource_smoke/runtime-v2",
    )
    parser.add_argument("--run-id", default="runtime-v2-highs-n4-n32-v2x")
    parser.add_argument("--resume", action="store_true")
    parser.add_argument(
        "--candidate-root",
        type=Path,
        help=(
            "external episode_manifests_candidate_v3_20260916 root; defaults to "
            "the canonical path inside this checkout"
        ),
    )
    args = parser.parse_args(argv)

    selected = choose_cases(args.candidate_root)
    output_root = args.output_root.resolve()
    output_root.mkdir(parents=True, exist_ok=True)
    csv_path = output_root / "episode.csv"
    command = [
        sys.executable,
        str(ROOT / "artifact/scripts/run_slice.py"),
        "--protocol", str(PROTOCOL),
        "--parameters", str(PARAMETERS),
        "--methods", "ilp",
        "--run-id", args.run_id,
        "--runs-root", str(ROOT / "artifact/runs/resource-smoke"),
        "--output", str(csv_path),
    ]
    for task_count in (4, 32):
        command.extend(["--manifest", str(selected[task_count]["resolved_path"])])
    if args.resume:
        command.append("--resume")

    completed = subprocess.run(
        command,
        cwd=ROOT,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=False,
    )
    (output_root / "runner.stdout.log").write_text(
        completed.stdout, encoding="utf-8", newline="\n"
    )
    (output_root / "runner.stderr.log").write_text(
        completed.stderr, encoding="utf-8", newline="\n"
    )

    rows = []
    if completed.returncode == 0 and csv_path.is_file():
        with csv_path.open(encoding="utf-8", newline="") as stream:
            rows = list(csv.DictReader(stream))
    status_by_n = {
        str(task_count): dict(
            Counter(
                row["solver_status_canonical"]
                for row in rows
                if int(row["task_count"]) == task_count
            )
        )
        for task_count in (4, 32)
    }
    all_processes_gone = bool(rows) and all(
        row["solver_process_gone"].lower() == "true" for row in rows
    )
    n4_exact = status_by_n["4"] == {"OPTIMAL": 36}
    safe_statuses = {"OPTIMAL", "FEASIBLE_TIMEOUT", "TIMEOUT_NO_SOLUTION"}
    n32_safe = sum(status_by_n["32"].values()) == 36 and set(
        status_by_n["32"]
    ) <= safe_statuses
    passed = (
        completed.returncode == 0
        and len(rows) == 72
        and all_processes_gone
        and n4_exact
        and n32_safe
    )
    report = {
        "schema": "pact.runtime-v2-resource-smoke/v1",
        "status": "PASS" if passed else "BLOCKED",
        "evidence_class": "audit_only",
        "run_id": args.run_id,
        "runner_returncode": completed.returncode,
        "rows": len(rows),
        "all_processes_gone": all_processes_gone,
        "n4_exact": n4_exact,
        "n32_process_safe": n32_safe,
        "status_by_n": status_by_n,
        "selected": {
            str(task_count): {
                "manifest_id": selected[task_count]["manifest_id"],
                "path": selected[task_count]["path"],
                "sha256": selected[task_count]["sha256"],
            }
            for task_count in (4, 32)
        },
        "csv_sha256": _sha256(csv_path) if csv_path.is_file() else None,
    }
    report_path = output_root / "resource_smoke_report.json"
    report_path.write_text(
        json.dumps(report, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
