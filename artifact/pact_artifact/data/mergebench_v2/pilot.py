"""CLI for the bounded offline PACT pilot pipeline.

Commands are intentionally separate from replay/collection commands.  They
consume immutable replay outputs and write only under an explicit pilot output
directory.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from .pilot_bridge import bridge_freeze
from .pilot_cohort import build_pilot_cohort
from .pilot_coverage import analyze_summary, write_coverage_report
from .pilot_enrichment import audit_bridged_cases, parser_capabilities
from .pilot_execute import run_pilot
from .pilot_prepare import build_enrichment_manifest, select_pilot_cases
from .standardization import run_standardization
from .discovery_fit import run_discovery_fit
from .discovery_baseline import build_discovery_bundle, run_fixed_signal_baseline, verify_git_sample
from .branch_change import _read_policy, run_branch_change_extraction


def _official_rows(path: Path) -> list[dict]:
    import pyarrow.parquet as pq

    return [dict(row) for row in pq.read_table(path).to_pylist()]


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="PACT offline Merge-Bench pilot")
    sub = parser.add_subparsers(dest="command", required=True)
    bridge = sub.add_parser("bridge", help="stream a frozen replay batch into a raw-case bridge")
    bridge.add_argument("--freeze", type=Path, required=True)
    bridge.add_argument("--artifact-root", type=Path, required=True)
    bridge.add_argument("--official-source", type=Path, required=True)
    bridge.add_argument("--output-dir", type=Path, required=True)
    cohort = sub.add_parser("cohort", help="select the deterministic small pilot cohort")
    cohort.add_argument("--summary", type=Path, required=True)
    cohort.add_argument("--output", type=Path, required=True)
    cohort.add_argument("--max-cases-per-repo", type=int, default=8)
    prepare = sub.add_parser("prepare", help="prepare bounded case selection and enrichment manifest")
    prepare.add_argument("--raw-cases", type=Path, required=True)
    prepare.add_argument("--cohort", type=Path, required=True)
    prepare.add_argument("--output-dir", type=Path, required=True)
    audit = sub.add_parser("audit", help="validate compact raw cases against source replay artifacts")
    audit.add_argument("--raw-cases", type=Path, required=True)
    audit.add_argument("--output", type=Path, required=True)
    enrich = sub.add_parser("enrich", help="run bounded seven-stage enrichment pilot")
    enrich.add_argument("--raw-cases", type=Path, required=True)
    enrich.add_argument("--cohort", type=Path, required=True)
    enrich.add_argument("--output-dir", type=Path, required=True)
    enrich.add_argument("--git-root", type=Path)
    coverage = sub.add_parser("coverage", help="analyze compact repository coverage")
    coverage.add_argument("--summary", type=Path, required=True)
    coverage.add_argument("--selection", action="append", required=True, metavar="N=PATH")
    coverage.add_argument("--output", type=Path, required=True)
    coverage.add_argument("--bootstrap-seed", type=int, default=800)
    coverage.add_argument("--bootstrap-replicates", type=int, default=500)
    standardize = sub.add_parser("standardize", help="rebuild auditable v2 pilot derived artifacts")
    standardize.add_argument("--freeze", type=Path, required=True)
    standardize.add_argument("--artifact-root", type=Path, required=True)
    standardize.add_argument("--official-source", type=Path, required=True)
    standardize.add_argument("--cohort-v1", type=Path, required=True)
    standardize.add_argument("--output-dir", type=Path, required=True)
    standardize.add_argument("--git-root", type=Path)
    standardize.add_argument("--selection", action="append", metavar="N=PATH")
    discovery_fit = sub.add_parser("discovery-fit", help="evaluate an explicit Interaction Graph formula on discovery repositories")
    discovery_fit.add_argument("--modeling-table", type=Path, required=True)
    discovery_fit.add_argument("--feature-table", type=Path, required=True)
    discovery_fit.add_argument("--output-dir", type=Path, required=True)
    discovery_fit.add_argument("--split-field", default="split")
    discovery_fit.add_argument("--group-field", default="repository_uid")
    discovery_fit.add_argument("--formula", type=Path, required=True)
    discovery_fit.add_argument("--readiness", type=Path)
    discovery_fit.add_argument("--seed", type=int, default=0)
    baseline_bundle = sub.add_parser("materialize-fixed-baseline-bundle", help="materialize a branch-change discovery input bundle")
    baseline_bundle.add_argument("--modeling-table", type=Path, required=True)
    baseline_bundle.add_argument("--branch-feature-table", type=Path, required=True)
    baseline_bundle.add_argument("--branch-overlap", type=Path, required=True)
    baseline_bundle.add_argument("--cohort", type=Path, required=True)
    baseline_bundle.add_argument("--exclusion-ledger", type=Path, required=True)
    baseline_bundle.add_argument("--protocol-overlay", type=Path, required=True)
    baseline_bundle.add_argument("--protocol-resolution", type=Path, required=True)
    baseline_bundle.add_argument("--branch-manifest", type=Path, required=True)
    baseline_bundle.add_argument("--branch-policy", type=Path, required=True)
    baseline_bundle.add_argument("--audit-dir", type=Path, required=True)
    baseline_bundle.add_argument("--output-dir", type=Path, required=True)
    fixed_baseline = sub.add_parser("fixed-signal-baseline", help="evaluate fixed branch-change ranking signal on discovery bundle")
    fixed_baseline.add_argument("--input-bundle", type=Path, required=True)
    fixed_baseline.add_argument("--output-dir", type=Path, required=True)
    fixed_baseline.add_argument("--git-root", type=Path)
    fixed_baseline.add_argument("--seed", type=int, default=20260913)
    fixed_baseline.add_argument("--sample-size", type=int, default=12)
    branch_change = sub.add_parser("branch-change", help="reconstruct branch-change footprints from an existing Git cache")
    branch_change.add_argument("--modeling-table", type=Path, required=True)
    branch_change.add_argument("--feature-table", type=Path, required=True)
    branch_change.add_argument("--git-root", type=Path, required=True)
    branch_change.add_argument("--output-dir", type=Path, required=True)
    branch_change.add_argument("--policy", type=Path)
    branch_change.add_argument("--workers", type=int, default=4)
    branch_change.add_argument("--timeout-seconds", type=int, default=120)
    branch_change.add_argument("--max-repositories", type=int)
    branch_change.add_argument("--no-resume", action="store_true")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    if args.command == "bridge":
        result = bridge_freeze(
            args.freeze.resolve(),
            args.artifact_root.resolve(),
            _official_rows(args.official_source.resolve()),
            args.output_dir.resolve(),
            official_source_path=args.official_source.resolve(),
        )
    elif args.command == "cohort":
        rows = []
        with args.summary.open(encoding="utf-8") as stream:
            for line in stream:
                if line.strip():
                    rows.append(json.loads(line))
        result = build_pilot_cohort(rows, max_cases_per_repo=args.max_cases_per_repo)
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    elif args.command == "prepare":
        cohort = json.loads(args.cohort.read_text(encoding="utf-8"))
        case_output = args.output_dir / "pilot_case_selection.jsonl"
        selection_report = select_pilot_cases(args.raw_cases.resolve(), cohort, case_output)
        manifest = build_enrichment_manifest(
            str(args.cohort.resolve()),
            [str(row["repository_uid"]) for row in cohort.get("repositories", [])],
            parser_capabilities(),
        )
        manifest["case_selection"] = str(case_output.resolve())
        args.output_dir.mkdir(parents=True, exist_ok=True)
        (args.output_dir / "enrichment_manifest.json").write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        result = {"selection": selection_report, "manifest": manifest}
    elif args.command == "audit":
        result = audit_bridged_cases(args.raw_cases.resolve())
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    elif args.command == "enrich":
        result = run_pilot(args.raw_cases.resolve(), args.cohort.resolve(), args.output_dir.resolve(), git_root=args.git_root.resolve() if args.git_root else None)
    elif args.command == "standardize":
        selections = {}
        for value in args.selection or []:
            target, separator, path = value.partition("=")
            if not separator or not target.isdigit() or not path:
                raise SystemExit(f"invalid --selection {value!r}; expected N=PATH")
            selections[int(target)] = Path(path).resolve()
        result = run_standardization(
            args.freeze.resolve(), args.artifact_root.resolve(), args.official_source.resolve(), args.cohort_v1.resolve(), args.output_dir.resolve(),
            selections=selections, git_root=args.git_root.resolve() if args.git_root else None,
        )
    elif args.command == "discovery-fit":
        result = run_discovery_fit(
            args.modeling_table.resolve(), args.feature_table.resolve(), args.output_dir.resolve(), args.formula.resolve(),
            split_field=args.split_field, group_field=args.group_field, seed=args.seed,
            readiness_path=args.readiness.resolve() if args.readiness else None,
        )
    elif args.command == "materialize-fixed-baseline-bundle":
        result = build_discovery_bundle(
            args.modeling_table.resolve(), args.branch_feature_table.resolve(), args.cohort.resolve(),
            args.exclusion_ledger.resolve(), args.protocol_overlay.resolve(), args.output_dir.resolve(),
            overlap_path=args.branch_overlap.resolve(), branch_manifest_path=args.branch_manifest.resolve(),
            policy_path=args.branch_policy.resolve(), protocol_path=args.protocol_resolution.resolve(),
            audit_dir=args.audit_dir.resolve(),
        )
    elif args.command == "fixed-signal-baseline":
        result = run_fixed_signal_baseline(args.input_bundle.resolve(), args.output_dir.resolve(), seed=args.seed, git_root=args.git_root.resolve() if args.git_root else None, sample_size=args.sample_size)
        if args.git_root:
            sample = verify_git_sample(args.input_bundle.resolve(), args.git_root.resolve(), sample_size=args.sample_size, seed=args.seed)
            sample_path = args.output_dir.resolve() / "determinism_git_sample.json"
            sample_path.write_text(json.dumps(sample, indent=2, sort_keys=True) + "\n", encoding="utf-8", newline="\n")
            result["determinism_git_sample"] = sample
            determinism_path = args.output_dir.resolve() / "determinism_report.json"
            determinism = json.loads(determinism_path.read_text(encoding="utf-8"))
            determinism["git_sample"] = sample.get("status")
            determinism["git_sample_evidence_path"] = str(sample_path)
            determinism["status"] = "PASS" if sample.get("status") == "PASS" and determinism["score_input_order_invariance"] == "PASS" else "UNVERIFIED"
            determinism_path.write_text(json.dumps(determinism, indent=2, sort_keys=True) + "\n", encoding="utf-8", newline="\n")
    elif args.command == "branch-change":
        policy = _read_policy(args.policy.resolve() if args.policy else None, args.workers, args.timeout_seconds)
        result = run_branch_change_extraction(
            args.modeling_table.resolve(), args.feature_table.resolve(), args.git_root.resolve(), args.output_dir.resolve(),
            policy=policy, resume=not args.no_resume, max_repositories=args.max_repositories,
        )
    else:
        selections = {}
        for value in args.selection:
            target, separator, path = value.partition("=")
            if not separator or not target.isdigit() or not path:
                raise SystemExit(f"invalid --selection {value!r}; expected N=PATH")
            selections[int(target)] = Path(path).resolve()
        result = analyze_summary(
            args.summary.resolve(), selections,
            bootstrap_seed=args.bootstrap_seed,
            bootstrap_replicates=args.bootstrap_replicates,
        )
        write_coverage_report(result, args.output.resolve())
    print(json.dumps({"command": args.command, "output": str(getattr(args, "output_dir", getattr(args, "output", ""))), "result": result}, default=str, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
