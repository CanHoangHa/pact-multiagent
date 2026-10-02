#!/usr/bin/env python3
"""Execute a bounded authorized sample using the canonical image's own runner.

Full release authorization is validated first. The sample is never labelled
complete-shard evidence and must not enter scientific analysis inputs.
"""
from __future__ import annotations

import argparse
import inspect
import json
import sys
from pathlib import Path

sys.path.insert(0, "/workspace/artifact")


def run(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--selection", required=True)
    parser.add_argument("--report", required=True)
    parser.add_argument("runner_args", nargs=argparse.REMAINDER)
    options = parser.parse_args(argv)
    from scripts import run_slice as canonical
    selected = json.loads(Path(options.selection).read_text())
    requested = {tuple(key) for key in selected["cell_keys"]}
    if not requested or len(requested) != len(selected["cell_keys"]):
        raise ValueError("smoke selection must be nonempty and unique")
    arguments = options.runner_args[1:] if options.runner_args[:1] == ["--"] else options.runner_args
    args = canonical.parse_args(arguments)
    resource_contract = canonical._resource_contract(args) if hasattr(canonical, "_resource_contract") else None
    planned, occupied, _ = canonical._preflight_streaming_plan(args)
    if occupied:
        raise ValueError("smoke output is not empty")
    binding = canonical._active_release_binding(args)
    if binding is None:
        raise ValueError("canonical smoke requires an active release")
    lock = canonical._active_lock_projection(binding)
    snapshot = getattr(args, "_verified_execution_snapshot", None)
    if snapshot is not None and hasattr(canonical, "_snapshot_lock_projection"):
        lock = canonical._snapshot_lock_projection(snapshot)
    allowed = {
        (key["manifest_id"], key["method_id"], float(key["gamma"]), int(key["seed_slot"]), int(key["repetition_index"]))
        for key in lock["cell_keys"]
    }
    if not requested <= allowed:
        raise ValueError("smoke sample contains unauthorized cells")
    completed = set()
    identities = []
    for manifest, episode, name, trace_path, spec in canonical.iter_execution_plan(args):
        key = canonical._cell_key(manifest, name, spec)
        if key not in requested:
            continue
        available = {
            "run_id": args.run_id, "cell_plan_lock": lock,
            "execution_context": getattr(args, "_verified_execution_context", None),
            "execution_snapshot": getattr(args, "_verified_execution_snapshot", None),
            "resource_contract": resource_contract,
        }
        parameters = inspect.signature(canonical._run_missing_cell).parameters
        kwargs = {key: value for key, value in available.items() if key in parameters}
        row = canonical._run_missing_cell(episode, name, trace_path, spec, **kwargs)
        values = row.as_dict()
        canonical.append_episode_row(values, Path(args.output))
        completed.add(key)
        identities.append({key: values.get(key) for key in ("execution_image", "protocol_checksum", "cell_plan_checksum", "manifest_checksum", "method")})
        if completed == requested:
            break
    if completed != requested:
        raise ValueError("canonical plan did not execute every selected smoke cell")
    report = {"schema": "pact.canonical-runtime-smoke/v1", "status": "SMOKE_COMPLETED_NOT_SHARD_CLOSURE",
              "reportable_as_confirmatory": False, "full_authorized_cells": planned,
              "expected_cells": len(requested), "completed_cells": len(completed),
              "cell_keys": [list(key) for key in sorted(completed)], "identities": identities}
    destination = Path(options.report)
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
    return report


if __name__ == "__main__":
    print(json.dumps(run(), sort_keys=True))
