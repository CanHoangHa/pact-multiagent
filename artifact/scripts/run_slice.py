"""Gate 0 vertical slice: frozen manifest -> canonical traces -> episode CSV.

One command exercises the whole confirmatory path:

```text
EpisodeManifest + parameters.yaml
    -> adapt()            (the shared CoordinationInstance)
    -> AllocationRunner   (one method, canonical events.jsonl)
    -> evaluate_trace()   (recomputed episode row)
    -> episode.csv
```

Usage from the repository root:

    python artifact/scripts/run_slice.py --manifest <path> --methods independent_choice

Outputs are labelled with the manifest's own ``evidence_class``.  A manifest built by
``build_d1_report.py`` carries ``builder_smoke``, so the CSV it produces is smoke output
and not an experimental result; the column travels with the row so a downstream table
cannot lose the distinction.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT / "artifact") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "artifact"))

from pact_artifact.coordination import (  # noqa: E402
    ABLATION_METHODS,
    PRIMARY_METHODS,
    RUNNABLE_METHODS,
    AllocationRunner,
    TraceAlreadyExists,
    adapt,
    adapt_legacy,
    evaluate_trace,
    load_parameters,
    rows_to_csv,
)
from pact_artifact.coordination.protocol import load_runtime_protocol  # noqa: E402
from pact_artifact.coordination.runtime import RuntimeRunSpec  # noqa: E402
from pact_artifact.coordination.workload import (  # noqa: E402
    EpisodeManifest,
    resolve_manifest_path,
)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--manifest",
        action="append",
        default=[],
        help="episode manifest path; repeat for several episodes",
    )
    parser.add_argument(
        "--manifest-list",
        action="append",
        default=[],
        help="UTF-8 file containing one manifest path per line; blank/# lines ignored",
    )
    parser.add_argument(
        "--methods",
        default="independent_choice",
        help=(
            "comma-separated method names, or the alias 'primary'/'ablations'; "
            f"available names: {sorted(RUNNABLE_METHODS)}"
        ),
    )
    parser.add_argument(
        "--parameters",
        default="artifact/configs/parameters.yaml",
        help="frozen parameter set",
    )
    parser.add_argument(
        "--protocol",
        required=True,
        help="explicit RuntimeProtocol YAML for production execution",
    )
    parser.add_argument(
        "--compatibility",
        choices=("legacy-manifest",),
        help="explicit historical smoke-only compatibility mode",
    )
    parser.add_argument(
        "--allow-pilot",
        action="store_true",
        help="allow non-confirmatory manifests labelled evidence_class=pilot",
    )
    parser.add_argument("--gamma", type=float, default=None, help="sweep point override")
    parser.add_argument("--run-id", default="slice-001")
    parser.add_argument("--runs-root", default="artifact/runs/raw")
    parser.add_argument("--output", default="artifact/results/episode_level/episode.csv")
    args = parser.parse_args(argv)
    for list_path in args.manifest_list:
        source = Path(list_path).resolve()
        for raw in source.read_text(encoding="utf-8").splitlines():
            path = raw.strip()
            if path and not path.startswith("#"):
                args.manifest.append(
                    str(resolve_manifest_path(path, base_dir=source.parent))
                )
    if not args.manifest:
        parser.error("at least one --manifest or --manifest-list is required")
    return args


def build_execution_plan(args: argparse.Namespace):
    """Load and bind a complete execution plan before any runner is invoked."""

    protocol = load_runtime_protocol(args.protocol)
    parameters = load_parameters(args.parameters, gamma=args.gamma)
    manifests = [EpisodeManifest.from_path(path) for path in args.manifest]
    if args.compatibility:
        for manifest in manifests:
            if manifest.evidence_class not in {"builder_smoke", "synthetic"}:
                raise ValueError(
                    "legacy-manifest compatibility is historical smoke only"
                )
        names = (
            list(PRIMARY_METHODS)
            if args.methods == "primary"
            else list(ABLATION_METHODS)
            if args.methods == "ablations"
            else [name.strip() for name in args.methods.split(",") if name.strip()]
        )
        unknown = [name for name in names if name not in RUNNABLE_METHODS]
        if unknown:
            raise ValueError(f"unknown methods {unknown}")
        planned = []
        planned_keys = set()
        runs_root = Path(args.runs_root).resolve()
        for manifest in manifests:
            episode = adapt_legacy(manifest, parameters)
            for name in names:
                trace_path = trace_path_for(
                    Path(args.runs_root), args.run_id, manifest.episode_id, name
                )
                if runs_root not in trace_path.resolve().parents:
                    raise ValueError("planned trace path escapes runs_root")
                key = (manifest.episode_id, name)
                if key in planned_keys:
                    raise ValueError(f"duplicate planned compatibility cell: {key}")
                planned_keys.add(key)
                planned.append(
                    (
                        manifest,
                        episode,
                        name,
                        trace_path,
                        None,
                    )
                )
        return planned

    if args.gamma is None:
        gamma_values = (protocol.primary_gamma,)
    else:
        protocol.validate_gamma(args.gamma)
        gamma_values = (args.gamma,)
    names = (
        list(PRIMARY_METHODS)
        if args.methods == "primary"
        else list(ABLATION_METHODS)
        if args.methods == "ablations"
        else [name.strip() for name in args.methods.split(",") if name.strip()]
    )
    unknown = [name for name in names if name not in RUNNABLE_METHODS]
    if unknown:
        raise ValueError(f"unknown methods {unknown}")
    planned = []
    planned_keys = set()
    runs_root = Path(args.runs_root).resolve()
    for manifest in manifests:
        binder = getattr(manifest, "require_parameters_binding", None)
        if binder is not None:
            binder(parameters.file_checksum)
        allowed_evidence = {"candidate", "synthetic"}
        if args.allow_pilot:
            allowed_evidence.add("pilot")
        if manifest.evidence_class not in allowed_evidence:
            raise ValueError(
                f"manifest evidence_class={manifest.evidence_class!r} is not allowed; "
                "pass --allow-pilot for non-confirmatory pilot evidence"
            )
        task_ids = tuple(sorted(manifest.demands()))
        for name in names:
            validator = getattr(protocol, "validate_method", None)
            if validator is not None:
                validator(name)
            for gamma in gamma_values:
                for seed_slot in protocol.seed_slots:
                    for repetition_index in range(protocol.repetitions):
                        runtime_spec = RuntimeRunSpec.from_protocol(
                            protocol,
                            episode_id=manifest.episode_id,
                            task_ids=task_ids,
                            method_id=name,
                            gamma=gamma,
                            seed_slot=seed_slot,
                            repetition_index=repetition_index,
                        )
                        episode = adapt(manifest, parameters, runtime_spec=runtime_spec)
                        trace_path = trace_path_for(
                            Path(args.runs_root),
                            args.run_id,
                            manifest.episode_id,
                            f"{name}/gamma-{gamma:g}/slot-{seed_slot}/rep-{repetition_index}",
                        )
                        resolved_trace = trace_path.resolve()
                        if runs_root not in resolved_trace.parents:
                            raise ValueError("planned trace path escapes runs_root")
                        key = (manifest.episode_id, name, gamma, seed_slot, repetition_index)
                        if key in planned_keys:
                            raise ValueError(f"duplicate planned protocol cell: {key}")
                        planned_keys.add(key)
                        planned.append((manifest, episode, name, trace_path, runtime_spec))
    return planned


def trace_path_for(runs_root: Path, run_id: str, episode_id: str, method: str) -> Path:
    """Where one (episode, method) run writes its canonical trace."""

    return runs_root / run_id / episode_id / method / "events.jsonl"


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    try:
        planned = build_execution_plan(args)
    except (OSError, TypeError, ValueError, KeyError) as error:
        print(f"preflight failed: {error}", file=sys.stderr)
        return 2
    occupied = [item[3] for item in planned if item[3].exists()]
    # Also reject traces written by the pre-protocol vertical slice at the same
    # run/method location; otherwise a new protocol run could silently coexist with
    # an old trace that downstream tooling treats as the same cell.
    for manifest, _episode, method, _trace, _spec in planned:
        legacy_path = Path(args.runs_root) / args.run_id / manifest.episode_id / method / "events.jsonl"
        if legacy_path.exists() and legacy_path not in occupied:
            occupied.append(legacy_path)
    if occupied:
        print(
            f"{len(occupied)} of {len(planned)} planned traces already exist under "
            f"run id {args.run_id!r}:",
            file=sys.stderr,
        )
        for path in occupied[:5]:
            print(f"  {path}", file=sys.stderr)
        if len(occupied) > 5:
            print(f"  ... and {len(occupied) - 5} more", file=sys.stderr)
        print(
            "\nNothing was run and no trace was written. Raw traces are append-only: "
            "pass a new --run-id. Derived CSV under artifact/results/ may be "
            "regenerated freely.",
            file=sys.stderr,
        )
        return 3

    rows = []
    for manifest, episode, name, trace_path, runtime_spec in planned:
        runner = AllocationRunner(episode, run_id=args.run_id, runtime_spec=runtime_spec)
        try:
            outcome = runner.run(RUNNABLE_METHODS[name](), trace_path)
        except TraceAlreadyExists as error:  # a concurrent writer beat us to it
            print(f"\n{error}", file=sys.stderr)
            return 3
        row = evaluate_trace(outcome.trace_path, episode)
        rows.append(row.as_dict())
        print(
            f"{manifest.episode_id:32s} {name:20s} "
            f"cost={row.modeled_social_cost:10.3f} "
            f"exposure={row.normalized_realized_exposure:5.3f} "
            f"free={row.interaction_free_co_allocation:2d} "
            f"decisions={row.decisions:3d} {row.termination}"
        )
        if row.solver_status not in ("", "optimal"):
            print(
                f"  NOTE: solver status {row.solver_status!r}; this row's cost is not "
                "an optimum and must not be used as the optimality reference.",
                file=sys.stderr,
            )
        if row.cost_reference_discrepancy > 1e-9:
            print(
                f"  WARNING: recomputed cost differs from the runner reference by "
                f"{row.cost_reference_discrepancy:g}",
                file=sys.stderr,
            )

    csv_path = rows_to_csv(rows, args.output)
    classes = sorted({row["evidence_class"] for row in rows})
    print(f"\nepisode rows : {len(rows)} -> {csv_path}")
    print(f"evidence     : {classes}")
    if classes != ["confirmatory"]:
        print(
            "NOTE: these rows are not experimental results; the evidence_class column "
            "says what they are."
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
