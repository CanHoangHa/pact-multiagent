from __future__ import annotations

import argparse, json
from dataclasses import replace
from pathlib import Path
from .provenance_pipeline import SourceLedger, build_provenance_plan, load_repository_candidates, write_plan
from .supervisor import SupervisorConfig

def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Merge-Bench v2 bounded control plane")
    sub = parser.add_subparsers(dest="command", required=True)
    smoke = sub.add_parser("smoke", help="validate a bounded smoke plan; no production run")
    smoke.add_argument("--repo", action="append", required=True)
    smoke.add_argument("--max-repositories", type=int, default=5)
    plan = sub.add_parser("plan", help="write a non-executing provenance run plan")
    plan.add_argument("--run-id", required=True)
    plan.add_argument("--builder-root", type=Path, default=Path("mergebench_v2/01_candidate_provenance"))
    plan.add_argument("--cache-root", type=Path, default=Path("mergebench_v2/cache"))
    plan.add_argument("--output", type=Path, default=Path("mergebench_v2/manifests/provenance_run_plan.json"))
    replay = sub.add_parser("replay", help="replay Git merge history for explicit local repositories")
    replay.add_argument("--repo-path", action="append", required=True)
    replay.add_argument("--repository", action="append", required=True)
    replay.add_argument("--language", action="append", required=True)
    replay.add_argument("--git-root", type=Path)
    replay.add_argument("--worktree-root", type=Path, required=True)
    replay.add_argument("--output", type=Path, required=True)
    replay.add_argument("--max-merges", type=int, default=50)
    replay.add_argument("--timeout-seconds", type=int, default=300)
    replay.add_argument("--allow-unfiltered-fallback", action="store_true")
    replay.add_argument("--fetch-pr-refs", action="store_true", help="fetch refs/pull/*/head before discovery")
    replay.add_argument("--source-parquet", type=Path)
    promote = sub.add_parser("promote", help="promote an existing replay artifact without Git replay")
    promote.add_argument("--input", type=Path, required=True)
    promote.add_argument("--output", type=Path, required=True)
    promote.add_argument("--source-parquet", type=Path, required=True)
    batch_replay = sub.add_parser("batch-replay", help="run resumable, resource-guarded Git replay from a manifest")
    batch_replay.add_argument("--manifest", type=Path, required=True)
    batch_replay.add_argument("--output-root", type=Path, required=True)
    batch_replay.add_argument("--git-root", type=Path)
    batch_replay.add_argument("--worktree-root", type=Path)
    batch_replay.add_argument("--max-merges", type=int, default=100)
    batch_replay.add_argument("--timeout-seconds", type=int, default=300)
    batch_replay.add_argument("--allow-unfiltered-fallback", action="store_true")
    batch_replay.add_argument("--fetch-pr-refs", action="store_true", help="fetch refs/pull/*/head before discovery")
    batch_replay.add_argument("--source-parquet", type=Path)
    batch_replay.add_argument("--no-resume", action="store_true")
    batch_replay.add_argument("--max-logical-workers", type=int)
    batch_replay.add_argument("--max-active-repositories", type=int)
    batch_replay.add_argument("--max-git-network-slots", type=int)
    batch_replay.add_argument("--max-cpu-analysis-slots", type=int)
    batch_replay.add_argument("--max-heavy-filesystem-slots", type=int)
    batch_replay.add_argument("--max-build-test-slots", type=int)
    batch_replay.add_argument("--reuse-source-batch-result", type=Path)
    batch_replay.add_argument("--reuse-source-checkpoint", type=Path)
    batch_replay.add_argument("--reuse-source-effective-config-hash")
    batch_replay.add_argument("--reuse-source-semantic-config-hash")
    sub.add_parser("production", help="intentionally disabled in implementation phase")
    args = parser.parse_args(argv)
    if args.command == "production":
        parser.error("production execution is disabled; use the bounded smoke plan")
    if args.command == "plan":
        # Keep the control-plane importable when Parquet extras are absent.
        from .partition_engine import official_partitions

        specs = official_partitions(args.builder_root)
        repository_counts = {
            spec.partition_id: len(load_repository_candidates(Path(spec.builder_input))) for spec in specs
        }
        config = SupervisorConfig.provenance_pass(args.cache_root)
        plan_value = build_provenance_plan(
            run_id=args.run_id,
            partition_specs=specs,
            repository_counts=repository_counts,
            config=config,
        )
        write_plan(args.output, plan_value)
        print(json.dumps({"output": str(args.output), **plan_value}, default=str, indent=2))
        return 0
    if args.command == "replay":
        if not (len(args.repo_path) == len(args.repository) == len(args.language)):
            parser.error("--repo-path, --repository and --language must have equal counts")
        from .replay_runner import ReplayConfig, replay_repository, write_replay_result

        config = ReplayConfig(
            worktree_root=args.worktree_root,
            git_root=args.git_root,
            max_merges=args.max_merges,
            command_timeout_seconds=args.timeout_seconds,
            allow_unfiltered_fallback=args.allow_unfiltered_fallback,
            fetch_pr_refs=args.fetch_pr_refs,
        )
        official_rows = None
        if args.source_parquet:
            official_rows = list(SourceLedger.from_parquet(args.source_parquet).source_rows.values())
        results = [
            replay_repository(
                Path(repo_path),
                repository=repository,
                language=language,
                config=config,
                official_rows=official_rows,
            )
            for repo_path, repository, language in zip(args.repo_path, args.repository, args.language)
        ]
        envelope = {
            "schema": "pact.mergebench-v2-git-replay-batch/2",
            "status": "REPLAY_COMPLETE" if all(item["status"] == "REPLAY_COMPLETE" for item in results) else "REPLAY_PARTIAL",
            "repositories": results,
        }
        write_replay_result(args.output, envelope)
        print(json.dumps({"output": str(args.output), "status": envelope["status"], "repositories": len(results)}, indent=2))
        return 0
    if args.command == "promote":
        from .replay_runner import promote_replay_result, write_replay_result

        result = json.loads(args.input.read_text(encoding="utf-8"))
        official_rows = list(SourceLedger.from_parquet(args.source_parquet).source_rows.values())
        promoted = promote_replay_result(result, official_rows)
        write_replay_result(args.output, promoted)
        print(json.dumps({
            "input": str(args.input),
            "output": str(args.output),
            "verified_case_count": promoted["verified_case_count"],
            "hunk_count": promoted.get("hunk_count", 0),
        }, indent=2))
        return 0
    if args.command == "batch-replay":
        from .replay_batch import BatchReplayConfig, run_replay_batch

        supervisor = SupervisorConfig.provenance_pass(args.output_root)
        supervisor_overrides = {
            name: value
            for name, value in {
                "max_logical_workers": args.max_logical_workers,
                "max_active_repositories": args.max_active_repositories,
                "max_git_network_slots": args.max_git_network_slots,
                "max_cpu_analysis_slots": args.max_cpu_analysis_slots,
                "max_heavy_filesystem_slots": args.max_heavy_filesystem_slots,
                "max_build_test_slots": args.max_build_test_slots,
            }.items()
            if value is not None
        }
        if supervisor_overrides:
            supervisor = replace(supervisor, **supervisor_overrides)
        summary = run_replay_batch(
            args.manifest,
            BatchReplayConfig(
                output_root=args.output_root,
                git_root=args.git_root,
                worktree_root=args.worktree_root,
                max_merges=args.max_merges,
                timeout_seconds=args.timeout_seconds,
                resume=not args.no_resume,
                allow_unfiltered_fallback=args.allow_unfiltered_fallback,
                fetch_pr_refs=args.fetch_pr_refs,
                supervisor=supervisor,
                reuse_source_batch_result=args.reuse_source_batch_result,
                reuse_source_checkpoint=args.reuse_source_checkpoint,
                reuse_source_effective_config_hash=args.reuse_source_effective_config_hash,
                reuse_source_semantic_config_hash=args.reuse_source_semantic_config_hash,
            ),
            source_parquet=args.source_parquet,
        )
        print(json.dumps({"output": str(args.output_root / "batch_result.json"), **summary}, indent=2, default=str))
        return 0
    if len(args.repo) > args.max_repositories:
        parser.error("smoke plan exceeds configured repository bound")
    if len(set(args.repo)) != len(args.repo):
        parser.error("duplicate repository in smoke plan")
    print(json.dumps({"mode":"smoke-plan","repositories":args.repo,
                      "config":SupervisorConfig().__dict__,"executed":False}, default=str, indent=2))
    return 0

if __name__ == "__main__":
    raise SystemExit(main())

