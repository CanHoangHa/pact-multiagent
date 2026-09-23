"""Canonical Batch-B operator entry point: preflight, run, and calibrate."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

from .coordination.calibration import (
    build_calibration_plan,
    run_calibration_command,
    run_calibration_fixtures,
)
from .coordination.resource_contract import (
    ResourceContract,
    resource_contract_from_payload,
)
from .runtime_environment import assert_image_dependency_boundary, runtime_report


def _load_contract(path: str | None) -> ResourceContract:
    if path is None:
        return ResourceContract.portable()
    return resource_contract_from_payload(
        json.loads(Path(path).read_text(encoding="utf-8"))
    )


def _release_binding(release: str):
    from .coordination.execution_context import load_active_release

    # Active release references are repository-relative by contract.  The CLI is
    # intentionally anchored at the checkout containing this installed package.
    repo_root = Path(__file__).resolve().parents[2]
    return load_active_release(release, repo_root=repo_root)


def _preflight(args: argparse.Namespace) -> int:
    assert_image_dependency_boundary()
    contract = _load_contract(args.resource_contract)
    contract.validate_for_execution(official=args.official)
    binding = _release_binding(args.release)
    print(
        json.dumps(
            {
                "status": "PASS",
                "release_id": binding.release.payload["release_id"],
                "release_checksum": binding.release.checksum,
                "protocol": binding.protocol.protocol_version,
                "resource_profile": contract.profile.value,
                "resource_contract_identity": contract.identity,
                "calibration_state": contract.calibration_state.value,
                "outer_workers": contract.outer_workers,
                "runtime_environment": runtime_report(),
            },
            sort_keys=True,
        )
    )
    return 0


def _run(args: argparse.Namespace) -> int:
    repo_root = Path(__file__).resolve().parents[2]
    contract_path = args.resource_contract or str(
        repo_root / "artifact" / "configs" / "resource_contract_portable.json"
    )
    contract = _load_contract(contract_path)
    contract.validate_for_execution(official=args.official)
    binding = _release_binding(args.release)
    records = binding.index.records
    selected = tuple(args.manifest or (record.path for record in records))
    if not selected:
        raise ValueError("active release contains no manifests")
    from .coordination.workload import resolve_manifest_path
    script_path = Path(__file__).resolve().parents[1] / "scripts" / "run_slice.py"
    # The existing runner remains the single scientific path.  This wrapper only
    # resolves release membership and supplies the resource identity.
    import importlib.util

    spec = importlib.util.spec_from_file_location("pact_batch_b_run_slice", script_path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load canonical runner at {script_path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    release_root = Path(args.release).resolve().parent
    manifests = [str(resolve_manifest_path(path, base_dir=release_root)) for path in selected]
    forwarded = ["--release", args.release, "--run-id", args.run_id]
    for manifest in manifests:
        forwarded.extend(("--manifest", manifest))
    forwarded.extend(("--methods", args.methods, "--runs-root", args.runs_root, "--output", args.output))
    forwarded.extend(("--resource-contract", contract_path))
    if binding.release.payload["evidence_class"] == "pilot":
        forwarded.append("--pilot-blinded")
    if args.resume:
        forwarded.append("--resume")
    return int(module.main(forwarded))


def _calibrate(args: argparse.Namespace) -> int:
    workers = tuple(int(value) for value in args.workers.split(",") if value.strip())
    plan = build_calibration_plan(
        outer_workers=workers,
        mode=args.mode,
        profile=args.profile,
    )
    if args.execute_fixtures:
        payload = {
            "status": "EXECUTED_FIXTURE_SCREEN",
            **run_calibration_fixtures(
                plan,
                output_root=args.fixture_root,
                resource_contract=_load_contract(args.resource_contract),
                timeout_seconds=args.timeout_seconds,
            ),
        }
    elif args.execute:
        if not args.command:
            raise ValueError("--execute requires --command followed by an argv")
        payload = {
            "status": "EXECUTED_DIAGNOSTIC",
            **run_calibration_command(
                plan,
                args.command,
                resource_contract=_load_contract(args.resource_contract),
            ),
        }
    else:
        payload = {"status": "DRY_RUN", **plan.to_payload()}
    if args.output:
        destination = Path(args.output)
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(payload, sort_keys=True))
    return 0


def _golden(args: argparse.Namespace) -> int:
    from .golden import create_golden_release

    print(json.dumps(create_golden_release(args.output_root), sort_keys=True))
    return 0


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="pact")
    sub = parser.add_subparsers(dest="command", required=True)
    for name, function in (("preflight", _preflight), ("run", _run)):
        command = sub.add_parser(name)
        command.add_argument("--release", required=True)
        command.add_argument("--resource-contract")
        command.add_argument("--official", action="store_true")
        if name == "run":
            command.add_argument("--manifest", action="append")
            command.add_argument("--methods", default="independent_choice")
            command.add_argument("--run-id", default="golden-001")
            command.add_argument("--runs-root", default="artifact/runs/batch-b")
            command.add_argument("--output", default="artifact/results/batch-b/episode.csv")
            command.add_argument("--resume", action="store_true")
        command.set_defaults(function=function)
    command = sub.add_parser("calibrate")
    command.add_argument("--workers", default="1,2,4")
    command.add_argument("--profile", choices=("PORTABLE", "REFERENCE"), default="PORTABLE")
    command.add_argument("--mode", choices=("screen", "bounded"), default="screen")
    command.add_argument("--output")
    command.add_argument("--resource-contract")
    execution = command.add_mutually_exclusive_group()
    execution.add_argument("--execute", action="store_true")
    execution.add_argument("--execute-fixtures", action="store_true")
    command.add_argument(
        "--fixture-root", default="artifact/results/resource_calibration"
    )
    command.add_argument("--timeout-seconds", type=float, default=120.0)
    command.add_argument("--command", nargs=argparse.REMAINDER)
    command.set_defaults(function=_calibrate)
    command = sub.add_parser("golden")
    command.add_argument(
        "--output-root",
        default="artifact/configs/golden_active_v5",
    )
    command.set_defaults(function=_golden)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        return args.function(args)
    except (OSError, TypeError, ValueError, KeyError) as error:
        print(f"pact: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
