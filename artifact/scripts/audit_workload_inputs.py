"""Run read-only closure audits for the frozen workload inputs."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Sequence

from pact_artifact.data.benchmark.concurrent_swe.audit_workload_inputs import audit_inputs
from pact_artifact.data.benchmark.concurrent_swe.workload_revision.core import read_rows, sha256, write_json


def run(*, episodes: Path, h_nodes: Path, h_edges: Path, demands: Path,
        candidates: Path, parameters: Path, output_root: Path, root: Path | None = None) -> dict:
    root = (root or Path.cwd()).resolve()
    inputs = {"episodes": episodes, "h_nodes": h_nodes, "h_edges": h_edges,
              "demands": demands, "candidates": candidates, "parameters": parameters}
    for path in inputs.values():
        if not path.is_file():
            raise FileNotFoundError(path)
    if output_root.exists() and any(output_root.iterdir()):
        raise FileExistsError(f"refusing to overwrite non-empty output: {output_root}")
    result = audit_inputs(
        read_rows(h_nodes), read_rows(h_edges), read_rows(episodes),
        read_rows(demands), read_rows(candidates),
    )
    result["inputs"] = {
        name: {"path": path.resolve().relative_to(root).as_posix(), "sha256": sha256(path)}
        for name, path in inputs.items()
    }
    result["source_artifacts_modified"] = False
    result["execution_status"] = "NOT_RUN"
    output_root.mkdir(parents=True, exist_ok=True)
    report_path = output_root / "workload_input_closure_audit.json"
    write_json(report_path, result)
    result["report"] = {"path": report_path.resolve().relative_to(root).as_posix(), "sha256": sha256(report_path)}
    return result


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("episodes", "h-nodes", "h-edges", "demands", "candidates", "parameters", "output-root"):
        parser.add_argument(f"--{name}", dest=name.replace("-", "_"), type=Path, required=True)
    result = run(**vars(parser.parse_args(argv)))
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0 if result["status"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
