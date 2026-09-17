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
    parser.add_argument("--gamma", type=float, default=None, help="sweep point override")
    parser.add_argument("--run-id", default="slice-001")
    parser.add_argument("--runs-root", default="artifact/runs/raw")
    parser.add_argument("--output", default="artifact/results/episode_level/episode.csv")
    parser.add_argument(
        "--resume",
        action="store_true",
        help=(
            "validate and reuse complete append-only traces for this run id, then "
            "execute only missing manifest/method pairs"
        ),
    )
    parser.add_argument(
        "--pilot-blinded",
        action="store_true",
        help=(
            "require pilot evidence and suppress method names and outcome values from "
            "terminal progress"
        ),
    )
    args = parser.parse_args(argv)
    for list_path in args.manifest_list:
        manifest_list = Path(list_path).resolve()
        for raw in manifest_list.read_text(encoding="utf-8").splitlines():
            path = raw.strip()
            if path and not path.startswith("#"):
                manifest_path = Path(path)
                if not manifest_path.is_absolute():
                    manifest_path = manifest_list.parent / manifest_path
                args.manifest.append(str(manifest_path))
    if not args.manifest:
        parser.error("at least one --manifest or --manifest-list is required")
    return args


def trace_path_for(runs_root: Path, run_id: str, episode_id: str, method: str) -> Path:
    """Where one (episode, method) run writes its canonical trace."""

    return runs_root / run_id / episode_id / method / "events.jsonl"


def cbc_available() -> bool:
    """Return whether the exact MILP backend required by the ILP arm is runnable."""

    try:
        import pulp
    except ImportError:
        return False
    return bool(pulp.PULP_CBC_CMD(msg=False).available())


def _validate_resumable_trace(trace_path: Path, manifest, episode, method: str, run_id: str):
    """Re-evaluate an existing trace before treating it as completed evidence."""

    row = evaluate_trace(trace_path, episode)
    expected = {
        "run_id": run_id,
        "episode_id": manifest.episode_id,
        "method": method,
        "manifest_checksum": manifest.checksum(),
    }
    actual = {
        "run_id": row.run_id,
        "episode_id": row.episode_id,
        "method": row.method,
        "manifest_checksum": row.manifest_checksum,
    }
    if actual != expected:
        raise ValueError(
            f"existing trace identity mismatch at {trace_path}: "
            f"expected {expected}, got {actual}"
        )
    if row.status != "completed":
        raise ValueError(f"existing trace is not complete at {trace_path}")
    return row.as_dict()


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    if args.methods == "primary":
        names = list(PRIMARY_METHODS)
    elif args.methods == "ablations":
        names = list(ABLATION_METHODS)
    else:
        names = [name.strip() for name in args.methods.split(",") if name.strip()]
    unknown = [name for name in names if name not in RUNNABLE_METHODS]
    if unknown:
        print(
            f"unknown methods {unknown}; available: {sorted(RUNNABLE_METHODS)}",
            file=sys.stderr,
        )
        return 2

    if "ilp" in names and not cbc_available():
        print(
            "setup failed before execution: the selected ILP arm requires PuLP and "
            "a runnable CBC backend; install with "
            '`python -m pip install -e ".[solver]"`',
            file=sys.stderr,
        )
        return 4

    parameters = load_parameters(args.parameters, gamma=args.gamma)
    runs_root = Path(args.runs_root)

    # Load and bind every manifest, then check every output path, before running
    # anything.  A batch that would collide halfway through must not leave the first
    # few methods' traces on disk: a partial batch is the one state where "re-run with
    # a new run id" stops being a clean instruction.
    episodes = []
    for manifest_path in args.manifest:
        manifest = EpisodeManifest.from_path(manifest_path)
        episodes.append((manifest, adapt(manifest, parameters)))
    if args.pilot_blinded and any(
        manifest.evidence_class != "pilot" for manifest, _ in episodes
    ):
        print(
            "--pilot-blinded accepts only manifests with evidence_class=pilot",
            file=sys.stderr,
        )
        return 2

    planned = [
        (manifest, episode, name, trace_path_for(runs_root, args.run_id, manifest.episode_id, name))
        for manifest, episode in episodes
        for name in names
    ]
    occupied = [path for _, _, _, path in planned if path.exists()]
    if occupied and not args.resume:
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


    resumed: dict[Path, dict] = {}
    invalid_existing: list[tuple[Path, Exception]] = []
    if args.resume:
        for manifest, episode, name, trace_path in planned:
            if not trace_path.exists():
                continue
            try:
                resumed[trace_path] = _validate_resumable_trace(
                    trace_path, manifest, episode, name, args.run_id
                )
            except (OSError, ValueError, TypeError, KeyError) as error:
                # Fail closed before any new method executes.
                invalid_existing.append((trace_path, error))
        if invalid_existing:
            print(
                f"resume refused: {len(invalid_existing)} existing trace(s) are "
                "partial, corrupt, or bound to another run identity; nothing was run",
                file=sys.stderr,
            )
            for path, error in invalid_existing[:5]:
                print(f"  {path}: {error}", file=sys.stderr)
            return 3

    rows = []
    for completed, (manifest, episode, name, trace_path) in enumerate(planned, 1):
        if trace_path in resumed:
            rows.append(resumed[trace_path])
            row = None
        else:
            runner = AllocationRunner(episode, run_id=args.run_id)
            try:
                outcome = runner.run(RUNNABLE_METHODS[name](), trace_path)
            except TraceAlreadyExists as error:  # a concurrent writer beat us to it
                print(f"\n{error}", file=sys.stderr)
                return 3
            row = evaluate_trace(outcome.trace_path, episode)
            rows.append(row.as_dict())
        if args.pilot_blinded:
            if completed == len(planned) or completed % 25 == 0:
                print(f"pilot progress: {completed}/{len(planned)} completed")
            continue
        if row is None:
            print(f"{manifest.episode_id:32s} {name:20s} resumed")
            continue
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
