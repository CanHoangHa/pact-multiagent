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
import json
import os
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
    append_episode_row,
    evaluate_trace,
    load_parameters,
    rows_to_csv,
)
from pact_artifact.coordination.protocol import load_runtime_protocol  # noqa: E402
from pact_artifact.coordination.runtime import RuntimeRunSpec  # noqa: E402
from pact_artifact.coordination.trace import read_trace  # noqa: E402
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
    parser.add_argument(
        "--resume",
        action="store_true",
        help=(
            "stream cells and reuse only complete traces with matching runtime "
            "identity; incomplete or mismatched traces fail closed"
        ),
    )
    parser.add_argument(
        "--journal",
        default=None,
        help="durable JSONL checkpoint; defaults to <output>.journal.jsonl",
    )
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


def iter_execution_plan(args: argparse.Namespace):
    """Yield one bound runtime cell at a time without retaining the shard plan."""

    protocol = load_runtime_protocol(args.protocol)
    parameters = load_parameters(args.parameters, gamma=args.gamma)
    if args.compatibility:
        for path in args.manifest:
            manifest = EpisodeManifest.from_path(path)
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
        seen_manifest_ids = set()
        runs_root = Path(args.runs_root).resolve()
        for path in args.manifest:
            manifest = EpisodeManifest.from_path(path)
            if manifest.episode_id in seen_manifest_ids:
                raise ValueError(
                    f"duplicate planned compatibility episode: {manifest.episode_id}"
                )
            seen_manifest_ids.add(manifest.episode_id)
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
    seen_manifest_ids = set()
    runs_root = Path(args.runs_root).resolve()
    for path in args.manifest:
        manifest = EpisodeManifest.from_path(path)
        if manifest.episode_id in seen_manifest_ids:
            raise ValueError(f"duplicate planned episode: {manifest.episode_id}")
        seen_manifest_ids.add(manifest.episode_id)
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
                        yield (manifest, episode, name, trace_path, runtime_spec)


def build_execution_plan(args: argparse.Namespace):
    """Compatibility wrapper for small tests and diagnostic callers.

    Production shard execution must use :func:`iter_execution_plan` so the complete
    shard is not retained in memory.
    """

    return list(iter_execution_plan(args))


def validate_existing_trace(
    trace_path: str | Path,
    episode,
    method: str,
    runtime_spec,
    *,
    run_id: str,
):
    """Validate a resumable trace's identity and terminal structure."""

    events = list(read_trace(trace_path))
    if not events:
        raise ValueError(f"cannot resume empty trace: {trace_path}")
    first, last = events[0], events[-1]
    selected_spec = runtime_spec or getattr(episode, "runtime_spec", None)
    expected = {
        "run_id": run_id,
        "episode_id": episode.manifest.episode_id,
        "method": method,
        "manifest_checksum": episode.manifest.checksum(),
        "parameters_checksum": episode.parameters.checksum,
    }
    if selected_spec is not None:
        expected.update(
            {
                "seed": selected_spec.effective_seed,
                "seed_namespace": selected_spec.seed_namespace,
                "seed_slot": selected_spec.seed_slot,
                "activation_order_checksum": selected_spec.order_checksum,
                "runtime_protocol_version": selected_spec.protocol_version,
                "protocol_checksum": selected_spec.protocol_checksum,
                "repetition_index": selected_spec.repetition_index,
            }
        )
    for field, value in expected.items():
        if getattr(first, field, None) != value:
            raise ValueError(
                f"resume identity mismatch for {field}: "
                f"{getattr(first, field, None)!r} != {value!r}"
            )
    if first.event_type != "episode_started" or last.event_type != "episode_finished":
        raise ValueError(
            f"cannot resume incomplete trace: {trace_path} "
            "must start with episode_started and end with episode_finished"
        )
    return evaluate_trace(trace_path, episode)


def _cell_key(manifest, method: str, runtime_spec) -> tuple:
    if runtime_spec is None:
        return (manifest.episode_id, method)
    return (
        manifest.episode_id,
        method,
        float(runtime_spec.gamma),
        int(runtime_spec.seed_slot),
        int(runtime_spec.repetition_index),
    )


def _journal_path(args: argparse.Namespace) -> Path:
    return Path(args.journal) if args.journal else Path(f"{args.output}.journal.jsonl")


def _append_journal_record(path: Path, key: tuple, row: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {"cell_key": list(key), "row": row}
    with path.open("a", encoding="utf-8") as stream:
        stream.write(json.dumps(payload, ensure_ascii=True, sort_keys=True) + "\n")
        stream.flush()
        os.fsync(stream.fileno())


def _journal_records(path: Path):
    if not path.exists():
        return
    with path.open("r", encoding="utf-8") as stream:
        for line_number, line in enumerate(stream, start=1):
            if not line.strip():
                raise ValueError(f"journal line {line_number} is blank")
            try:
                record = json.loads(line)
                key = tuple(record["cell_key"])
                row = record["row"]
            except (TypeError, ValueError, KeyError, json.JSONDecodeError) as error:
                raise ValueError(f"invalid journal record at line {line_number}") from error
            if not isinstance(row, dict):
                raise ValueError(f"journal row at line {line_number} is not an object")
            yield key, row


def _rebuild_csv_from_journal(journal: Path, output: Path) -> None:
    if not journal.exists():
        return
    temporary = output.with_name(output.name + ".rebuild.tmp")
    rows_to_csv((row for _key, row in _journal_records(journal)), temporary)
    os.replace(temporary, output)


def _run_resumable(args: argparse.Namespace) -> int:
    journal = _journal_path(args)
    output = Path(args.output)
    if not journal.exists() and output.exists() and output.stat().st_size:
        print(
            "resume failed: output exists without its journal; choose a new output "
            "path or restore the matching journal",
            file=sys.stderr,
        )
        return 2
    _rebuild_csv_from_journal(journal, output)
    records = iter(_journal_records(journal) or ())
    expected_record = next(records, None)
    cells = 0
    evidence_classes = set()
    try:
        for manifest, episode, name, trace_path, runtime_spec in iter_execution_plan(args):
            key = _cell_key(manifest, name, runtime_spec)
            if expected_record is not None:
                recorded_key, recorded_row = expected_record
                if recorded_key != key:
                    raise ValueError(
                        "resume journal order/key mismatch: "
                        f"{recorded_key!r} != {key!r}"
                    )
                row = validate_existing_trace(
                    trace_path,
                    episode,
                    name,
                    runtime_spec,
                    run_id=args.run_id,
                )
                if row.as_dict() != recorded_row:
                    raise ValueError(
                        f"resume journal row does not match trace: {trace_path}"
                    )
                expected_record = next(records, None)
            else:
                legacy_path = (
                    Path(args.runs_root) / args.run_id / manifest.episode_id / name / "events.jsonl"
                )
                if legacy_path.exists() and legacy_path != trace_path:
                    raise ValueError(
                        f"legacy trace collides with resumable cell: {legacy_path}"
                    )
                if trace_path.exists():
                    row = validate_existing_trace(
                        trace_path,
                        episode,
                        name,
                        runtime_spec,
                        run_id=args.run_id,
                    )
                else:
                    runner = AllocationRunner(
                        episode, run_id=args.run_id, runtime_spec=runtime_spec
                    )
                    outcome = runner.run(RUNNABLE_METHODS[name](), trace_path)
                    row = evaluate_trace(outcome.trace_path, episode)
                row_dict = row.as_dict()
                _append_journal_record(journal, key, row_dict)
                append_episode_row(row_dict, output)
            evidence_classes.add(manifest.evidence_class)
            cells += 1
    except TraceAlreadyExists as error:
        print(f"resume failed: {error}", file=sys.stderr)
        return 3
    except (OSError, TypeError, ValueError, KeyError) as error:
        print(f"resume failed: {error}", file=sys.stderr)
        return 2
    if expected_record is not None:
        print(
            "resume failed: journal contains records outside the requested plan",
            file=sys.stderr,
        )
        return 2
    print(f"completed cells : {cells}")
    print(f"checkpoint      : {journal}")
    print(f"episode rows    : {output}")
    print(f"evidence        : {sorted(evidence_classes)}")
    return 0


def trace_path_for(runs_root: Path, run_id: str, episode_id: str, method: str) -> Path:
    """Where one (episode, method) run writes its canonical trace."""

    return runs_root / run_id / episode_id / method / "events.jsonl"


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    if args.resume:
        return _run_resumable(args)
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

    csv_path = rows_to_csv(rows, args.output)
    classes = sorted({row["evidence_class"] for row in rows})
    print(f"\ncompleted cells : {len(rows)}")
    print(f"episode rows    : {csv_path}")
    print(f"evidence        : {classes}")
    if classes != ["confirmatory"]:
        print(
            "NOTE: these rows are not experimental results; the evidence_class column "
            "says what they are."
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
