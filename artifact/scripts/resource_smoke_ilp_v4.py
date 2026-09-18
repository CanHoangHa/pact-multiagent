"""Run one public-path compact-ILP smoke cell for each pilot N level."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import subprocess
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
PROTOCOL = ROOT / "artifact/configs/runtime_protocol_v4.yaml"
PARAMETERS = ROOT / "artifact/configs/parameters.yaml"
DEFAULT_PILOT_ROOT = ROOT / "artifact/data/pilot_manifests_v7"
PROTOCOL_CHECKSUM = (
    "ab9598b52fd2244b6f01d281170fbcb6c6fb3aa0c98872dd1c16ff8a1dcdc4a9"
)
N_LEVELS = (4, 8, 16, 32)


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def choose_cases(pilot_root: Path) -> dict[int, dict[str, object]]:
    """Choose deterministic worst-topology pilot cases without reading outcomes."""

    index = pilot_root / "manifest_index.jsonl"
    if not index.is_file():
        raise FileNotFoundError(f"pilot manifest index is unavailable: {index}")
    candidates: dict[int, list[dict[str, object]]] = {level: [] for level in N_LEVELS}
    for raw in index.read_text(encoding="utf-8").splitlines():
        if not raw.strip():
            continue
        row = json.loads(raw)
        task_count = int(row["N"])
        if task_count in candidates:
            candidates[task_count].append(row)

    selected: dict[int, dict[str, object]] = {}
    for task_count, rows in candidates.items():
        if not rows:
            raise ValueError(f"pilot index contains no N={task_count} manifest")
        # Maximise topology and interaction support. The path tie-break is outcome-blind.
        row = max(
            rows,
            key=lambda item: (
                int(item["validation_workers"]),
                int(item["workspace_replicas"]),
                int(item["interaction_edges_in_episode"]),
                str(item["manifest_path"]),
            ),
        )
        manifest = (pilot_root / str(row["manifest_path"])).resolve()
        if pilot_root.resolve() not in manifest.parents or not manifest.is_file():
            raise FileNotFoundError(f"selected pilot manifest is unavailable: {manifest}")
        selected[task_count] = {**row, "resolved_path": str(manifest)}
    return selected


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pilot-root", type=Path, default=DEFAULT_PILOT_ROOT)
    parser.add_argument(
        "--output-root",
        type=Path,
        default=ROOT / "artifact/results/resource_smoke/runtime-v4-public-path",
    )
    parser.add_argument("--run-id", default="runtime-v4-public-path-smoke")
    parser.add_argument("--resume", action="store_true")
    args = parser.parse_args(argv)

    selected = choose_cases(args.pilot_root.resolve())
    output_root = args.output_root.resolve()
    output_root.mkdir(parents=True, exist_ok=True)
    csv_path = output_root / "episode.csv"
    command = [
        sys.executable,
        str(ROOT / "artifact/scripts/run_slice.py"),
        "--protocol", str(PROTOCOL),
        "--parameters", str(PARAMETERS),
        "--methods", "ilp",
        "--pilot-blinded",
        "--run-id", args.run_id,
        "--runs-root", str(ROOT / "artifact/runs/resource-smoke-v4"),
        "--output", str(csv_path),
    ]
    for task_count in N_LEVELS:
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

    rows: list[dict[str, str]] = []
    if completed.returncode == 0 and csv_path.is_file():
        with csv_path.open(encoding="utf-8", newline="") as stream:
            rows = list(csv.DictReader(stream))
    by_n = {int(row["task_count"]): row for row in rows}
    statuses = {
        str(level): by_n.get(level, {}).get("solver_status_canonical")
        for level in N_LEVELS
    }
    all_processes_gone = len(rows) == len(N_LEVELS) and all(
        row.get("solver_process_gone", "").lower() == "true" for row in rows
    )
    identity_bound = len(rows) == len(N_LEVELS) and all(
        row.get("solver_identity_status") == "measured"
        and row.get("solver_highspy_distribution_version", "")
        and row.get("solver_highs_library_version", "")
        for row in rows
    )
    protocol_bound = len(rows) == len(N_LEVELS) and all(
        row.get("runtime_protocol_version") == "runtime-confirmatory-v4"
        and row.get("protocol_checksum") == PROTOCOL_CHECKSUM
        for row in rows
    )
    exact_small = all(statuses[str(level)] == "OPTIMAL" for level in (4, 8, 16))
    n32_budgeted = statuses["32"] in {
        "OPTIMAL", "FEASIBLE_TIMEOUT", "TIMEOUT_NO_SOLUTION"
    }
    passed = (
        completed.returncode == 0
        and len(rows) == len(N_LEVELS)
        and all_processes_gone
        and identity_bound
        and protocol_bound
        and exact_small
        and n32_budgeted
    )
    report = {
        "schema": "pact.runtime-confirmatory-v4/public-path-resource-smoke/v1",
        "status": "PASS" if passed else "BLOCKED",
        "evidence_class": "audit_only",
        "run_id": args.run_id,
        "runner_returncode": completed.returncode,
        "rows": len(rows),
        "all_processes_gone": all_processes_gone,
        "solver_identity_bound": identity_bound,
        "protocol_bound": protocol_bound,
        "status_by_n": statuses,
        "selected": {
            str(level): {
                "episode_id": selected[level]["episode_id"],
                "manifest_path": selected[level]["manifest_path"],
                "manifest_checksum": selected[level]["manifest_checksum"],
                "workspace_replicas": selected[level]["workspace_replicas"],
                "validation_workers": selected[level]["validation_workers"],
            }
            for level in N_LEVELS
        },
        "csv_sha256": _sha256(csv_path) if csv_path.is_file() else None,
    }
    (output_root / "resource_smoke_report.json").write_text(
        json.dumps(report, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
