"""Versioned audit/search/optimization CLI. No source-writing command exists."""
from __future__ import annotations
import argparse
import datetime
import importlib.metadata
import json
import platform
import subprocess
import sys
import time
from pathlib import Path
from . import SCHEMA
from .audit import Context, run_audit
from .core import digest, read_json, sha256, write_json


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", default="config/workload_revision/v1.json")
    parser.add_argument("--stage", choices=["audit", "dry-run", "search", "optimize", "report", "verify", "all"], default="audit")
    args = parser.parse_args(argv)
    started = time.perf_counter()
    ctx = Context(args.config)
    command = f"python -m pact_artifact.data.benchmark.concurrent_swe.workload_revision --config {args.config} --stage {args.stage}"
    record = {"schema": SCHEMA, "design_id": ctx.design_id, "stage": args.stage,
              "started_at_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(),
              "command": command, "cwd": str(Path.cwd()), "seed": ctx.config["seed"],
              "seed_namespace": ctx.config["seed_namespace"], "workers": ctx.config["workers"],
              "config": ctx.config, "python": sys.version, "platform": platform.platform(),
              "pyarrow": importlib.metadata.version("pyarrow"),
              "code_hashes": {p.name: sha256(p) for p in sorted(Path(__file__).parent.glob("*.py"))},
              "git_revision": subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip(),
              "git_status_before": subprocess.check_output(["git", "status", "--short"], text=True)}
    result = None
    try:
        if args.stage in {"audit", "all"}:
            result = run_audit(ctx)
            if result["status"] != "PASS":
                raise ValueError("BLOCKED: mismatch_report.json must be resolved before optimization")
        else:
            ctx.hydrate()
        if args.stage in {"audit", "all"}:
            from .analysis import run_analysis
            run_analysis(ctx)
        if args.stage in {"dry-run", "search", "all"}:
            from .search import dry_run, run_search
            estimate = dry_run(ctx)
            result = estimate
            if args.stage != "dry-run":
                result = run_search(ctx)
        if args.stage in {"optimize", "all"}:
            from .optimizer import run_optimization
            result = run_optimization(ctx)
        if args.stage in {"report", "all"}:
            from .report import run_report
            result = run_report(ctx)
        if args.stage in {"verify", "all"}:
            from .report import verify
            result = verify(ctx)
        record["termination_reason"] = "STAGE_FINISHED"
        print(json.dumps({"output": str(ctx.out), "result": result}, ensure_ascii=True, indent=2))
        return 0
    except Exception as exc:
        record["termination_reason"] = "BLOCKED"
        record["error"] = repr(exc)
        raise
    finally:
        record["runtime_seconds"] = time.perf_counter() - started
        inventory = ctx.out / "inputs/input_inventory.json"
        record["input_inventory_path"] = str(inventory)
        if inventory.exists():
            record["input_inventory_sha256"] = sha256(inventory)
        record["population_hash"] = ctx.resolved["frozen_population_identity"]
        record["base_commits_full"] = ctx.bases
        write_json(ctx.out / "runtime" / f"{args.stage}-{time.time_ns()}.json", record)


if __name__ == "__main__":
    raise SystemExit(main())
