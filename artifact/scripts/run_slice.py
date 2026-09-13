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
    METHODS,
    AllocationRunner,
    TraceAlreadyExists,
    adapt,
    evaluate_trace,
    load_parameters,
    rows_to_csv,
)
from pact_artifact.coordination.workload import EpisodeManifest  # noqa: E402


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--manifest",
        action="append",
        required=True,
        help="episode manifest path; repeat for several episodes",
    )
    parser.add_argument(
        "--methods",
        default="independent_choice",
        help=f"comma-separated method names from {sorted(METHODS)}",
    )
    parser.add_argument(
        "--parameters",
        default="artifact/configs/parameters.yaml",
        help="frozen parameter set",
    )
    parser.add_argument("--gamma", type=float, default=None, help="sweep point override")
    parser.add_argument("--run-id", default="slice-001")
    parser.add_argument("--runs-root", default="artifact/runs/raw")
    parser.add_argument("--output", default="artifact/results/episode_level/episode.csv")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    names = [name.strip() for name in args.methods.split(",") if name.strip()]
    unknown = [name for name in names if name not in METHODS]
    if unknown:
        print(f"unknown methods {unknown}; available: {sorted(METHODS)}", file=sys.stderr)
        return 2

    parameters = load_parameters(args.parameters, gamma=args.gamma)
    try:
        return _run(args, names, parameters, runs_root=Path(args.runs_root))
    except TraceAlreadyExists as error:
        print(f"\n{error}", file=sys.stderr)
        print(
            "pass a different --run-id (derived CSV may be regenerated freely; raw "
            "JSONL may not be replaced).",
            file=sys.stderr,
        )
        return 3


def _run(args, names, parameters, *, runs_root: Path) -> int:
    rows = []
    for manifest_path in args.manifest:
        manifest = EpisodeManifest.from_path(manifest_path)
        manifest.require_parameters_binding(parameters.checksum)
        episode = adapt(manifest, parameters)
        runner = AllocationRunner(episode, run_id=args.run_id)

        for name in names:
            method = METHODS[name]()
            trace_path = (
                runs_root
                / args.run_id
                / manifest.episode_id
                / name
                / "events.jsonl"
            )
            # Raw traces are append-only evidence.  The runner refuses to overwrite
            # one, and this script must not work around that by deleting it first: a
            # repeated run gets a new --run-id, which is also what makes two runs
            # comparable rather than one silently replacing the other.
            outcome = runner.run(method, trace_path)
            row = evaluate_trace(outcome.trace_path, episode)
            rows.append(row.as_dict())
            print(
                f"{manifest.episode_id:32s} {name:20s} "
                f"cost={row.modeled_social_cost:10.3f} "
                f"exposure={row.normalized_realized_exposure:5.3f} "
                f"free={row.interaction_free_co_allocation:2d} "
                f"decisions={row.decisions:3d} {row.termination}"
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
            "says what they are.",
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
