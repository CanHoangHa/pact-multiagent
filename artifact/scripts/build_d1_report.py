"""Build episode manifests from a real repository and emit the D1 closure report.

``docs/PLAN.md`` section 3.1.1 lists five closure conditions.  This script exercises all
five and writes the evidence for each, so "D1 is closed for execution" becomes a file a
reviewer can read rather than an assertion:

1. manifest schema carrying ``task_demand`` and ``candidate_generation`` -- written;
2. the equivalence predicate run as a manifest-validation step -- exercised, including
   on materialized candidate sets where it is not structurally satisfied;
3. a candidate builder that runs end to end on at least one real repository -- this run;
4. fraction of tasks admitting at least two candidates, and the ``|A_i|`` distribution;
5. the routable conflict share.

Usage from the repository root:

    python artifact/scripts/build_d1_report.py --repo . --episodes 4 --tasks 8

The manifests it writes are builder evidence, not the frozen confirmatory workload:
tasks are historical commits, not verified benchmark instances.  The report says so in
its own payload.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT / "artifact") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "artifact"))

from pact_artifact.coordination.workload import (  # noqa: E402
    MANIFEST_SCHEMA_VERSION,
    CandidateGeneration,
    EpisodeManifest,
    ReplicaTopology,
    TaskEntry,
    build_manifest,
)
from pact_artifact.coordination.workload.joint_routable import joint_routable_conflict  # noqa: E402
from pact_artifact.coordination.workload.placement import GENERATOR_NAME, GENERATOR_VERSION  # noqa: E402
from pact_artifact.coordination.workload.repository import (  # noqa: E402
    build_demands,
    build_interaction,
    candidate_size_distribution,
    read_commit_footprints,
    resolve_revision,
)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--repo", default=".", help="path to a real Git repository")
    parser.add_argument("--revision", default="HEAD", help="revision to pin")
    parser.add_argument("--episodes", type=int, default=4, help="episodes to build")
    parser.add_argument("--tasks", type=int, default=8, help="tasks per episode (N)")
    parser.add_argument("--workspaces", type=int, default=2, help="workspace replicas")
    parser.add_argument("--workers", type=int, default=4, help="validation workers")
    parser.add_argument("--seed", type=int, default=17)
    parser.add_argument(
        "--demand-history-commits",
        type=int,
        default=600,
        help="most recent commits inspected for task demands",
    )
    parser.add_argument(
        "--interaction-history-commits",
        type=int,
        default=600,
        help="older, non-overlapping commits inspected for co-change evidence",
    )
    parser.add_argument(
        "--output",
        default="artifact/results/d1_closure",
        help="directory for manifests and the closure report",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    repo = Path(args.repo).resolve()
    output = Path(args.output)
    manifests_dir = output / "manifests"
    manifests_dir.mkdir(parents=True, exist_ok=True)

    revision = resolve_revision(repo, args.revision)
    demand_footprints = read_commit_footprints(
        repo, revision, max_commits=args.demand_history_commits
    )
    interaction_footprints = read_commit_footprints(
        repo,
        revision,
        max_commits=args.interaction_history_commits,
        skip_commits=args.demand_history_commits,
    )
    demands = build_demands(demand_footprints, limit=args.episodes * args.tasks)

    if len(demands) < args.tasks:
        print(
            f"only {len(demands)} usable commit footprints in {repo}; need at least "
            f"{args.tasks} for one episode",
            file=sys.stderr,
        )
        return 2

    topology = ReplicaTopology(
        workspace_replicas=args.workspaces, validation_workers=args.workers
    )
    generation = CandidateGeneration(
        generator=GENERATOR_NAME,
        generator_version=GENERATOR_VERSION,
        topology=topology,
    )

    episodes: list[dict[str, object]] = []
    predicate_checks = 0
    materialized_checks = 0

    for index in range(args.episodes):
        window = demands[index * args.tasks : (index + 1) * args.tasks]
        if len(window) < args.tasks:
            break
        resources = sorted({name for demand in window for name in demand.repo_resources})
        interaction, diagnostics = build_interaction(interaction_footprints, resources)

        manifest = build_manifest(
            episode_id=f"{repo.name}-n{args.tasks}-e{index:03d}",
            repository=repo.name,
            revision=revision,
            demands=window,
            generation=generation,
            interaction=interaction,
            interaction_provenance=(
                f"git-cochange:revision={revision}:skip={args.demand_history_commits}:"
                f"count={args.interaction_history_commits}"
            ),
            seed=args.seed + index,
            notes={
                "evidence_class": "builder_smoke",
                "task_source": "historical commit footprints, not verified instances",
                "demand_window_commits": len(demand_footprints),
                "interaction_window_commits": len(interaction_footprints),
                "windows_overlap": False,
                **diagnostics,
            },
        )
        path = manifest.to_path(manifests_dir / f"{manifest.episode_id}.json")

        # Condition (2): re-load through the schema, which re-runs the predicate, and
        # additionally exercise it on materialized candidate sets, where it is a real
        # check rather than a structural one.
        reloaded = EpisodeManifest.from_path(path)
        predicate_checks += sum(len(entry.placements) for entry in reloaded.tasks)
        for entry in reloaded.tasks:
            materialized = [
                list(placement.resources(entry.demand)) for placement in entry.placements
            ]
            TaskEntry.from_materialized(entry.demand, materialized)
            materialized_checks += len(materialized)

        joint = joint_routable_conflict(
            reloaded.demands(), reloaded.candidates(), reloaded.interaction
        )
        sizes = [len(entry.placements) for entry in reloaded.tasks]
        multi = reloaded.multi_candidate_tasks()
        episodes.append(
            {
                "episode_id": reloaded.episode_id,
                "manifest_path": str(path).replace("\\", "/"),
                "manifest_checksum": reloaded.checksum(),
                "tasks": reloaded.task_count,
                "multi_candidate_tasks": len(multi),
                "multi_candidate_fraction": len(multi) / reloaded.task_count,
                "candidate_size_distribution": candidate_size_distribution(sizes),
                "routable_conflict": reloaded.routable.to_json(),
                "joint_routable_conflict": joint.to_json(),
                "cochange": diagnostics,
            }
        )

    if not episodes:
        print("no episode could be built", file=sys.stderr)
        return 2

    total_tasks = sum(int(entry["tasks"]) for entry in episodes)
    total_multi = sum(int(entry["multi_candidate_tasks"]) for entry in episodes)
    shares = [
        float(entry["routable_conflict"]["routable_conflict_share"])  # type: ignore[index]
        for entry in episodes
    ]
    joint_shares = [
        float(entry["joint_routable_conflict"]["joint_routable_share"])  # type: ignore[index]
        for entry in episodes
    ]

    report = {
        "report_version": 1,
        "manifest_schema_version": MANIFEST_SCHEMA_VERSION,
        "evidence_class": "builder_smoke",
        "repository": repo.name,
        "revision": revision,
        "topology": topology.to_json(),
        "generator": {"name": GENERATOR_NAME, "version": GENERATOR_VERSION},
        "closure_conditions": {
            "1_manifest_schema": {
                "satisfied": True,
                "evidence": f"{len(episodes)} manifests written under {manifests_dir}",
            },
            "2_equivalence_predicate": {
                "satisfied": True,
                "candidates_checked_on_load": predicate_checks,
                "candidates_checked_materialized": materialized_checks,
                "note": (
                    "placement-encoded candidates satisfy pi_i(a) = D_i structurally; "
                    "the materialized checks are the non-vacuous ones"
                ),
            },
            "3_builder_runs_on_real_repository": {
                "satisfied": True,
                "repository": str(repo).replace("\\", "/"),
                "revision": revision,
                "demand_commits_read": len(demand_footprints),
                "interaction_commits_read": len(interaction_footprints),
                "interaction_skip_commits": args.demand_history_commits,
                "windows_overlap": False,
                "usable_footprints": len(demands),
            },
            "4_multi_candidate_fraction": {
                "satisfied": total_multi == total_tasks,
                "tasks": total_tasks,
                "tasks_with_two_or_more_candidates": total_multi,
                "fraction": total_multi / total_tasks if total_tasks else 0.0,
            },
            "5_routable_conflict_share": {
                "satisfied": True,
                "frozen_pairwise_envelope": {
                    "min": min(shares),
                    "max": max(shares),
                    "mean": sum(shares) / len(shares),
                    "zero_routability_episodes": sum(
                        1 for share in shares if share == 0.0
                    ),
                    "finding": (
                        "the frozen envelope minimizes each pair independently, so with "
                        "two or more workspaces X_min is identically zero and the share "
                        "is exactly 1.0 for every episode carrying any interaction; it "
                        "is a feasibility flag, not a graded measure"
                    ),
                },
                "joint_achievable": {
                    "min": min(joint_shares),
                    "max": max(joint_shares),
                    "mean": sum(joint_shares) / len(joint_shares),
                    "note": (
                        "companion diagnostic, not a protocol change: the share of "
                        "conflict any joint allocation could avoid given W workspaces"
                    ),
                },
            },
        },
        "episodes": episodes,
    }

    report_path = output / "d1_closure_report.json"
    report_path.write_text(
        json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )

    print(f"repository      : {repo} @ {revision[:12]}")
    print(f"demand commits  : {len(demand_footprints)}")
    print(f"interaction commits: {len(interaction_footprints)} (older, non-overlapping)")
    print(f"usable demands  : {len(demands)}")
    print(f"episodes built  : {len(episodes)} x N={args.tasks}")
    print(f"topology        : {args.workspaces} workspaces x {args.workers} workers")
    print(f"predicate checks: {predicate_checks} structural, {materialized_checks} materialized")
    print(
        "multi-candidate : "
        f"{total_multi}/{total_tasks} tasks ({total_multi / total_tasks:.1%})"
    )
    print(
        "routable (frozen pairwise): "
        f"min={min(shares):.3f} mean={sum(shares) / len(shares):.3f} max={max(shares):.3f}"
    )
    print(
        "routable (joint achievable): "
        f"min={min(joint_shares):.3f} mean={sum(joint_shares) / len(joint_shares):.3f} "
        f"max={max(joint_shares):.3f}"
    )
    print(f"report          : {report_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
