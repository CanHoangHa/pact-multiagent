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
from pact_artifact.coordination.methods.ilp import (  # noqa: E402
    measured_solver_identity,
    validate_solver_protocol,
)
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
                args.manifest.append(
                    str(resolve_manifest_path(path, base_dir=manifest_list.parent))
                )
    if not args.manifest:
        parser.error("at least one --manifest or --manifest-list is required")
    return args


def iter_execution_plan(args: argparse.Namespace):
    """Yield a validated execution plan without retaining a whole shard in RAM."""

    protocol = load_runtime_protocol(args.protocol)
    parameters = load_parameters(args.parameters, gamma=args.gamma)
    seen_episode_ids: set[str] = set()
    if args.compatibility:
        for path in args.manifest:
            manifest = EpisodeManifest.from_path(path)
            if manifest.episode_id in seen_episode_ids:
                raise ValueError(f"duplicate manifest episode id: {manifest.episode_id}")
            seen_episode_ids.add(manifest.episode_id)
            allowed = {"builder_smoke", "synthetic"}
            if args.pilot_blinded:
                allowed.add("pilot")
            if manifest.evidence_class not in allowed:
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
        runs_root = Path(args.runs_root).resolve()
        seen_episode_ids.clear()
        for path in args.manifest:
            manifest = EpisodeManifest.from_path(path)
            if manifest.episode_id in seen_episode_ids:
                raise ValueError(f"duplicate manifest episode id: {manifest.episode_id}")
            seen_episode_ids.add(manifest.episode_id)
            episode = adapt_legacy(manifest, parameters)
            for name in names:
                trace_path = trace_path_for(
                    Path(args.runs_root), args.run_id, manifest.episode_id, name
                )
                if runs_root not in trace_path.resolve().parents:
                    raise ValueError("planned trace path escapes runs_root")
                yield (
                    manifest,
                    episode,
                    name,
                    trace_path,
                    None,
                )
        return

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
    runs_root = Path(args.runs_root).resolve()
    for path in args.manifest:
        manifest = EpisodeManifest.from_path(path)
        if manifest.episode_id in seen_episode_ids:
            raise ValueError(f"duplicate manifest episode id: {manifest.episode_id}")
        seen_episode_ids.add(manifest.episode_id)
        binder = getattr(manifest, "require_parameters_binding", None)
        if binder is not None:
            binder(parameters.file_checksum)
        if manifest.evidence_class == "pilot":
            if not args.pilot_blinded:
                raise ValueError(
                    "pilot manifests require --pilot-blinded so method/outcome values "
                    "cannot be printed accidentally"
                )
        elif manifest.evidence_class not in {"candidate", "synthetic"}:
            raise ValueError(
                "production run_slice accepts candidate, pilot, or synthetic manifests only"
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
                        yield (manifest, episode, name, trace_path, runtime_spec)


def build_execution_plan(args: argparse.Namespace):
    """Materialize a small plan for unit tests and diagnostic callers only."""

    return list(iter_execution_plan(args))


def trace_path_for(runs_root: Path, run_id: str, episode_id: str, method: str) -> Path:
    """Where one (episode, method) run writes its canonical trace."""

    return runs_root / run_id / episode_id / method / "events.jsonl"


def method_for_cell(name: str, manifest, runtime_spec):
    """Instantiate a method with the frozen runtime cell context it requires."""

    method_type = RUNNABLE_METHODS[name]
    if name == "ilp" and runtime_spec is not None:
        return method_type(
            runtime_protocol=runtime_spec.loaded_protocol,
            episode_id=manifest.episode_id,
            seed_slot=runtime_spec.seed_slot,
            repetition_index=runtime_spec.repetition_index,
        )
    return method_type()


def cbc_available() -> bool:
    """Compatibility name: validate the backend configured by the frozen protocol."""

    try:
        import pulp
        protocol = load_runtime_protocol()
        backend = str(protocol.ilp["backend"])
        if backend == "cbc":
            available = bool(pulp.PULP_CBC_CMD(msg=False).available())
        elif backend == "highs":
            available = bool(pulp.HiGHS(msg=False).available())
        else:
            return False
        if not available:
            return False
        validate_solver_protocol(protocol, measured_solver_identity(backend))
    except (ImportError, OSError, RuntimeError, TypeError, ValueError):
        return False
    return True


def _validate_resumable_trace(
    trace_path: Path, manifest, episode, method: str, run_id: str, runtime_spec
):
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
    if runtime_spec is not None:
        expected.update(
            {
                "seed": runtime_spec.effective_seed,
                "gamma": runtime_spec.gamma,
                "runtime_protocol_version": runtime_spec.protocol_version,
                "protocol_checksum": runtime_spec.protocol_checksum,
                "seed_namespace": runtime_spec.seed_namespace,
                "seed_slot": runtime_spec.seed_slot,
                "activation_order_checksum": runtime_spec.order_checksum,
                "repetition_index": runtime_spec.repetition_index,
            }
        )
        actual.update(
            {
                "seed": row.seed,
                "gamma": row.gamma,
                "runtime_protocol_version": row.runtime_protocol_version,
                "protocol_checksum": row.protocol_checksum,
                "seed_namespace": row.seed_namespace,
                "seed_slot": row.seed_slot,
                "activation_order_checksum": row.activation_order_checksum,
                "repetition_index": row.repetition_index,
            }
        )
    if actual != expected:
        raise ValueError(
            f"existing trace identity mismatch at {trace_path}: "
            f"expected {expected}, got {actual}"
        )
    if row.status != "completed":
        raise ValueError(f"existing trace is not complete at {trace_path}")
    return row.as_dict()


def _scan_execution_plan(args: argparse.Namespace) -> dict[str, object]:
    """Validate every cell without retaining episodes or cell tuples."""

    total = 0
    evidence_classes: set[str] = set()
    names: set[str] = set()
    occupied_count = 0
    occupied_samples: list[Path] = []
    legacy_count = 0
    legacy_seen: set[Path] = set()
    invalid_count = 0
    invalid_samples: list[tuple[Path, Exception]] = []

    for manifest, episode, name, trace_path, runtime_spec in iter_execution_plan(args):
        total += 1
        evidence_classes.add(manifest.evidence_class)
        names.add(name)
        if trace_path.exists():
            occupied_count += 1
            if len(occupied_samples) < 5:
                occupied_samples.append(trace_path)
            if args.resume:
                try:
                    _validate_resumable_trace(
                        trace_path, manifest, episode, name, args.run_id, runtime_spec
                    )
                except (OSError, ValueError, TypeError, KeyError) as error:
                    invalid_count += 1
                    if len(invalid_samples) < 5:
                        invalid_samples.append((trace_path, error))

        legacy_path = (
            Path(args.runs_root)
            / args.run_id
            / manifest.episode_id
            / name
            / "events.jsonl"
        )
        if (
            legacy_path != trace_path
            and legacy_path.exists()
            and legacy_path not in legacy_seen
        ):
            legacy_seen.add(legacy_path)
            legacy_count += 1
            if len(occupied_samples) < 5:
                occupied_samples.append(legacy_path)

    if not total:
        raise ValueError("execution plan contains no cells")
    if args.pilot_blinded and evidence_classes != {"pilot"}:
        raise ValueError(
            "--pilot-blinded accepts only manifests with evidence_class=pilot"
        )
    if "pilot" in evidence_classes and not args.pilot_blinded:
        raise ValueError("pilot execution requires --pilot-blinded; nothing was run")

    if invalid_count:
        details = "; ".join(f"{path}: {error}" for path, error in invalid_samples)
        raise RuntimeError(
            f"resume refused: {invalid_count} existing trace(s) are partial, corrupt, "
            f"or bound to another run identity; nothing was run; {details}"
        )

    if (occupied_count and not args.resume) or legacy_count:
        samples = "\n".join(f"  {path}" for path in occupied_samples)
        existing = occupied_count + legacy_count
        raise FileExistsError(
            f"{existing} of {total} planned traces already exist under run id "
            f"{args.run_id!r}:\n{samples}\n\nNothing was run and no trace was written. "
            "Raw traces are append-only: pass a new --run-id. Derived CSV under "
            "artifact/results/ may be regenerated freely."
        )

    return {
        "total": total,
        "evidence_classes": evidence_classes,
        "names": names,
        "occupied": occupied_count,
    }


def _iter_result_rows(
    args: argparse.Namespace, *, total: int, counters: dict[str, int]
):
    """Execute or resume cells and yield rows directly to the CSV writer."""

    for completed, (manifest, episode, name, trace_path, runtime_spec) in enumerate(
        iter_execution_plan(args), 1
    ):
        row = None
        if trace_path.exists() and args.resume:
            row_dict = _validate_resumable_trace(
                trace_path, manifest, episode, name, args.run_id, runtime_spec
            )
            counters["resumed"] += 1
        else:
            runner = AllocationRunner(
                episode, run_id=args.run_id, runtime_spec=runtime_spec
            )
            outcome = runner.run(
                method_for_cell(name, manifest, runtime_spec), trace_path
            )
            row = evaluate_trace(outcome.trace_path, episode)
            row_dict = row.as_dict()
            counters["executed"] += 1
        counters["rows"] += 1

        if args.pilot_blinded:
            if completed == total or completed % 25 == 0:
                print(f"pilot progress: {completed}/{total} completed")
        elif row is None:
            print(f"{manifest.episode_id:32s} {name:20s} resumed")
        else:
            print(
                f"{manifest.episode_id:32s} {name:20s} "
                f"cost={row.modeled_social_cost:10.3f} "
                f"exposure={row.normalized_realized_exposure:5.3f} "
                f"free={row.interaction_free_co_allocation:2d} "
                f"decisions={row.decisions:3d} {row.termination}"
            )
            if row.solver_status not in ("", "optimal"):
                print(
                    f"  NOTE: solver status {row.solver_status!r}; this row's cost "
                    "is not an optimum and must not be used as the optimality reference.",
                    file=sys.stderr,
                )
            if row.cost_reference_discrepancy > 1e-9:
                print(
                    "  WARNING: recomputed cost differs from the runner reference by "
                    f"{row.cost_reference_discrepancy:g}",
                    file=sys.stderr,
                )
        yield row_dict


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    try:
        summary = _scan_execution_plan(args)
    except FileExistsError as error:
        print(str(error), file=sys.stderr)
        return 3
    except RuntimeError as error:
        print(str(error), file=sys.stderr)
        return 3
    except (OSError, TypeError, ValueError, KeyError) as error:
        print(f"preflight failed: {error}", file=sys.stderr)
        return 2

    names = summary["names"]
    if "ilp" in names and not cbc_available():
        print(
            "setup failed before execution: the selected ILP arm requires the exact "
            "approved PuLP/solver identity; install with "
            '`python -m pip install -e ".[solver]"`',
            file=sys.stderr,
        )
        return 4

    counters = {"rows": 0, "executed": 0, "resumed": 0}
    try:
        csv_path = rows_to_csv(
            _iter_result_rows(args, total=int(summary["total"]), counters=counters),
            args.output,
        )
    except TraceAlreadyExists as error:
        print(f"\n{error}", file=sys.stderr)
        return 3
    classes = sorted(summary["evidence_classes"])
    print(f"\nepisode rows : {counters['rows']} -> {csv_path}")
    print(
        f"execution    : {counters['executed']} new, {counters['resumed']} resumed"
    )
    print(f"evidence     : {classes}")
    if classes != ["confirmatory"]:
        print(
            "NOTE: these rows are not experimental results; the evidence_class column "
            "says what they are."
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
