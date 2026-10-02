"""Build the reportable manuscript outputs as one fail-closed transaction."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import sys
import tempfile
import zipfile
from collections import Counter
from itertools import combinations
from pathlib import Path, PurePosixPath

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(REPO_ROOT / "artifact"), str(REPO_ROOT / "artifact" / "scripts")]

from pact_artifact.analysis import read_locked_analysis_cells, validate_analysis_inputs  # noqa: E402
from pact_artifact.coordination.protocol import load_runtime_protocol  # noqa: E402
from pact_artifact.coordination.evaluator import is_exact_reference_eligible  # noqa: E402
from pact_artifact.coordination.workload.manifest import EpisodeManifest  # noqa: E402
import render_figures  # noqa: E402
import render_results  # noqa: E402
from pact_artifact.reproduction.reporting import require_reporting_summary  # noqa: E402
from pact_artifact.reproduction.compact_rows import iter_compact_episode_rows  # noqa: E402


REQUIRED_TEXT = {
    "abstract_result.tex", "workload_table.tex", "primary_results.tex",
    "ablation_results.tex", "statistics_summary.tex", "rq1_finding.tex",
    "rq2_finding.tex", "rq3_finding.tex", "rq4_finding.tex",
    "discussion_summary.tex", "conclusion_findings.tex",
}
REQUIRED_FIGURES = {
    "primary_effect.pdf", "density_tradeoff.pdf", "optimality_gap.pdf",
    "ablation.pdf", "scaling.pdf",
}


class EpisodeRows:
    """Reopen CSV shards for each pass instead of retaining expanded row dictionaries."""

    def __init__(self, paths: list[Path]):
        self.paths = paths
        required = {
            "manifest_checksum", "repository", "method", "gamma",
            "modeled_social_cost", "termination", "evidence_class",
        }
        for path in paths:
            with path.open("r", encoding="utf-8", newline="") as stream:
                reader = csv.DictReader(stream)
                missing = required - set(reader.fieldnames or ())
                if missing:
                    raise ValueError(f"{path} is missing required columns {sorted(missing)}")

    def __iter__(self):
        yield from iter_compact_episode_rows(self.paths)

    def __bool__(self):
        return bool(self.paths)


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _manifest_interaction_density(manifest: EpisodeManifest) -> float:
    demands = manifest.demands()
    pair_count = manifest.task_count * (manifest.task_count - 1) // 2
    positive_pairs = sum(
        manifest.interaction.pair_weight(demands[left], demands[right]) > 0
        for left, right in combinations(sorted(demands), 2)
    )
    return positive_pairs / pair_count if pair_count else 0.0


def _staging_directory(generated: Path, figures: Path):
    generated.parent.mkdir(parents=True, exist_ok=True)
    figures.parent.mkdir(parents=True, exist_ok=True)
    if generated.parent.stat().st_dev != figures.parent.stat().st_dev:
        raise ValueError("generated text and figure outputs must share a filesystem")
    return tempfile.TemporaryDirectory(
        prefix=".pact-manuscript-", dir=generated.parent
    )


def require_summary(summary: dict, scope: str, inputs: list[Path], protocol) -> None:
    require_reporting_summary(summary, scope)
    if summary.get("analysis_scope") != scope:
        raise ValueError(f"expected {scope} summary, got {summary.get('analysis_scope')!r}")
    provenance = summary.get("provenance") or {}
    if summary.get("analysis_protocol_checksum") != provenance.get("analysis_protocol_checksum"):
        raise ValueError(f"{scope} analysis protocol checksum mismatch")
    if provenance.get("protocol_checksum") != protocol.checksum:
        raise ValueError(f"{scope} runtime protocol checksum mismatch")
    current = [sha256(path) for path in inputs]
    recorded = [item.get("sha256") for item in summary.get("input_files", [])]
    if current != recorded:
        raise ValueError(f"{scope} summary inputs do not match the supplied CSVs")


def summarize_workload(archives: list[Path], rows, primary: dict) -> dict:
    manifests = {}
    archive_hashes = {}
    task_counts = Counter()
    candidate_sizes = Counter()
    worker_counts, replicas = set(), set()
    interaction_classes = Counter()
    for archive in archives:
        archive_hashes[str(archive)] = sha256(archive)
        with zipfile.ZipFile(archive) as bundle:
            for name in bundle.namelist():
                # Frozen input ZIPs also contain freeze_lock.json and reports.
                # These are provenance, not EpisodeManifest objects.
                if not name.endswith(".json") or "manifests" not in PurePosixPath(name).parts:
                    continue
                raw = bundle.read(name)
                digest = hashlib.sha256(raw).hexdigest()
                if digest in manifests:
                    raise ValueError(f"duplicate frozen manifest across archives: {digest}")
                item = json.loads(raw)
                manifest = EpisodeManifest.from_json(item, validate=False)
                notes = item.get("notes", {})
                if notes.get("evidence_class") != "confirmatory":
                    raise ValueError(f"non-confirmatory workload manifest: {name}")
                tasks = item.get("tasks", [])
                topology = item.get("candidate_generation", {}).get("topology", {})
                capacity = notes.get("validation_worker_multiplier")
                if capacity is None or not tasks:
                    raise ValueError(f"workload manifest is missing coverage metadata: {name}")
                manifests[digest] = (
                    item["repository"], len(tasks),
                    _manifest_interaction_density(manifest), float(capacity)
                )
                task_counts[len(tasks)] += 1
                worker_counts.add(int(topology.get("validation_workers", 0)))
                replicas.add(int(topology.get("workspace_replicas", 0)))
                interaction_classes[notes.get("interaction_control_class", "unspecified")] += 1
                for task in tasks:
                    candidates = task.get("candidates")
                    if not isinstance(candidates, list):
                        raise ValueError(f"manifest {digest} has no candidate list")
                    candidate_sizes[len(candidates)] += 1

    row_manifest = {}
    exact_manifests = set()
    for row in rows:
        digest = row["manifest_checksum"]
        data = (
            row["repository"], int(row["task_count"]),
            float(row["interaction_density"]), float(row["validation_capacity"]),
        )
        if digest in row_manifest and row_manifest[digest] != data:
            raise ValueError(f"mixed workload metadata for manifest {digest}")
        row_manifest[digest] = data
        if row["method"] == "ilp" and is_exact_reference_eligible(row):
            exact_manifests.add(digest)
    if row_manifest != manifests:
        raise ValueError("workload archives and primary CSV metadata differ")
    if set(manifests) != set(primary["provenance"].get("manifest_checksums", [])):
        raise ValueError("summary manifest population differs from the frozen workload archives")

    repositories = {item[0] for item in manifests.values()}
    densities = {item[2] for item in manifests.values()}
    capacities = {item[3] for item in manifests.values()}
    exact_exclusions = primary.get("exclusions", {}).get("exact_reference", {})
    exact_eligible = len(exact_manifests)
    exact = next(item for item in primary["optimality_gaps"] if item["method"] == "pact")
    if exact_eligible + sum(exact_exclusions.values()) != len(manifests):
        raise ValueError("exact-reference included and excluded manifest counts do not reconcile")
    if len(repositories) != primary["primary"]["repository_count"]:
        raise ValueError("workload repository count differs from the primary summary")

    task_dist = ", ".join(f"{n}: {count:,}" for n, count in sorted(task_counts.items()))
    candidate_dist = ", ".join(f"{n}: {count:,}" for n, count in sorted(candidate_sizes.items()))
    class_dist = ", ".join(f"{name.replace('_', ' ')}: {count:,}" for name, count in sorted(interaction_classes.items()))
    table_rows = [
        ("Repositories (generalization unit)", f"{len(repositories):,}"),
        ("Unique workload instances", f"{len(manifests):,}"),
        ("Primary paired observations", f"{primary['primary']['episode_count']:,}"),
        ("Tasks per instance (count: instances)", task_dist),
        ("Interaction density", f"{min(densities):.4g}--{max(densities):.4g} ({len(densities)} registered levels)"),
        ("Validation-capacity multipliers", ", ".join(f"{x:g}" for x in sorted(capacities))),
        ("Candidate placements per task (count: tasks)", candidate_dist),
        ("Workspace replicas / validation workers", f"{', '.join(map(str, sorted(replicas)))} / {min(worker_counts)}--{max(worker_counts)}"),
        ("Interaction classes (instances)", class_dist),
        ("Verified exact instances / paired cells", f"{exact_eligible:,} / {len(manifests):,} instances; {exact['episode_count']:,} cells per method"),
        ("Exact-reference exclusions", "; ".join(
            f"{name.replace('_', ' ')}: {count:,}" for name, count in sorted(exact_exclusions.items())
        )),
    ]
    return {
        "manifest_count": len(manifests),
        "repositories": sorted(repositories),
        "exact_eligible_manifests": exact_eligible,
        "exact_reference_max_tasks": 16,
        "table_rows": table_rows,
        "archive_sha256": archive_hashes,
        "task_count_distribution": dict(task_counts),
        "candidate_count_distribution": dict(candidate_sizes),
        "interaction_classes": dict(interaction_classes),
        "primary_pair_count": primary["primary"]["episode_count"],
        "exact_exclusions": exact_exclusions,
    }


def require_output_contract(text: dict[str, str], figure_names: list[str], figure_dir: Path) -> None:
    if set(text) != REQUIRED_TEXT:
        raise ValueError(f"text artifacts mismatch: missing={sorted(REQUIRED_TEXT - set(text))}, extra={sorted(set(text) - REQUIRED_TEXT)}")
    if set(figure_names) != REQUIRED_FIGURES:
        raise ValueError(f"figure artifacts mismatch: missing={sorted(REQUIRED_FIGURES - set(figure_names))}, extra={sorted(set(figure_names) - REQUIRED_FIGURES)}")
    missing = sorted(name for name in REQUIRED_FIGURES if not (figure_dir / name).is_file())
    if missing:
        raise ValueError(f"required figures were not created: {missing}")


def same_pact_outcomes(*populations: list[dict[str, str]]) -> None:
    def outcome(row):
        return (
            row["repository"], row["modeled_social_cost"],
            row["congestion_cost"], row["conflict_cost"],
        )
    seen = {}
    for rows in populations:
        current = {
            (row["manifest_checksum"], row["gamma"], row["seed_slot"], row["repetition_index"]): outcome(row)
            for row in rows if row["method"] == "pact"
        }
        for key, value in current.items():
            if key in seen and seen[key] != value:
                raise ValueError(f"PACT outcome differs across cohorts for cell {key}")
            seen[key] = value


def render(args) -> dict:
    generated = Path(args.generated_dir)
    figures = Path(args.figures_dir)
    manifest_path = generated / "artifact_manifest.json"
    tex_manifest_path = generated / "artifact_manifest.tex"

    protocol = load_runtime_protocol(args.protocol)
    primary_files, core_files, log_files = map(
        lambda group: [Path(path) for path in group],
        (args.input, args.core_ablation_input, args.log_linear_input),
    )
    summaries = [
        json.loads(Path(path).read_text(encoding="utf-8"))
        for path in (args.summary, args.core_ablation_summary, args.log_linear_summary)
    ]
    for summary, scope, inputs in zip(
        summaries, ("PRIMARY", "CORE_ABLATION", "LOG_LINEAR"),
        (primary_files, core_files, log_files), strict=True,
    ):
        require_summary(summary, scope, inputs, protocol)

    identities = {
        (
            item["provenance"]["protocol_checksum"],
            item["provenance"]["method_registry_checksum"],
            tuple(item["provenance"]["parameters_checksums"]),
        )
        for item in summaries
    }
    if len(identities) != 1:
        raise ValueError("confirmatory summaries use mixed method or parameter identities")

    rows = [EpisodeRows(group) for group in (primary_files, core_files, log_files)]
    locked_cells = read_locked_analysis_cells(args.log_linear_lock)
    if len(locked_cells) != int(summaries[2]["provenance"].get("locked_cell_count", -1)):
        raise ValueError("log-linear lock cell count differs from the confirmatory summary")
    for data, scope in zip(rows, ("PRIMARY", "CORE_ABLATION", "LOG_LINEAR"), strict=True):
        validate_analysis_inputs(data, protocol, analysis_scope=scope, locked_cells=locked_cells if scope == "LOG_LINEAR" else None)
        if {row.get("evidence_class") for row in data} != {"confirmatory"}:
            raise ValueError(f"{scope} rows contain mixed evidence classes")
    same_pact_outcomes(*rows)

    workload = summarize_workload([Path(path) for path in args.workload_archive], rows[0], summaries[0])
    text = render_results.render_submission_fragments(*summaries, *rows, workload)

    with _staging_directory(generated, figures) as temporary:
        stage = Path(temporary)
        staged_figures = stage / "figures"
        figure_names = render_figures.render_submission_figures(
            *rows, *summaries, staged_figures
        )
        require_output_contract(text, figure_names, staged_figures)

        for name, content in text.items():
            (stage / name).write_text(content, encoding="utf-8")
        output_hashes = {
            name: hashlib.sha256((stage / name).read_bytes()).hexdigest()
            for name in sorted(REQUIRED_TEXT)
        }
        output_hashes.update({
            name: sha256(staged_figures / name) for name in sorted(REQUIRED_FIGURES)
        })

        input_paths = primary_files + core_files + log_files
        summary_paths = [Path(args.summary), Path(args.core_ablation_summary), Path(args.log_linear_summary)]
        source_paths = input_paths + summary_paths + [Path(args.protocol)] + [Path(path) for path in args.workload_archive] + [Path(path) for path in args.log_linear_lock]
        sources = {}
        for path in source_paths:
            resolved = path.resolve()
            try:
                key = str(resolved.relative_to(REPO_ROOT))
            except ValueError:
                key = f"external/{path.name}"
            sources[key] = sha256(path)
        provenance = summaries[0]["provenance"]
        manifest = {
            "schema_version": "1.0",
            "evidence_classes": ["confirmatory"],
            "reportable": True,
            "analysis_scopes": [item["analysis_scope"] for item in summaries],
            "family_reporting": {item["analysis_scope"]: {
                "analysis_classification": item.get("analysis_classification", "confirmatory"),
                "reportable_as_confirmatory": item["reportable"],
            } for item in summaries},
            "source_sha256": sources,
            "protocol_checksum": protocol.checksum,
            "analysis_protocol_checksums": [item["analysis_protocol_checksum"] for item in summaries],
            "method_registry_checksum": provenance["method_registry_checksum"],
            "parameters_checksums": provenance["parameters_checksums"],
            "population": {
                "repository_count": len(workload["repositories"]),
                "manifest_count": workload["manifest_count"],
                "primary_paired_observations": workload["primary_pair_count"],
                "exact_eligible_manifests": workload["exact_eligible_manifests"],
                "filters": {
                    "evidence_class": "confirmatory",
                    "primary_methods": summaries[0]["provenance"]["expected_methods"],
                    "core_ablation_methods": summaries[1]["provenance"]["expected_methods"],
                    "log_linear_methods": summaries[2]["provenance"]["expected_methods"],
                    "eligible_terminations": ["completed", "converged"],
                    "log_linear_additional_termination": "budget_exhausted",
                },
                "exclusions": {
                    "exact_reference": workload["exact_exclusions"],
                    "nonconfirmatory_rows": 0,
                },
            },
            "outputs_sha256": output_hashes,
        }
        manifest["content_sha256"] = hashlib.sha256(
            json.dumps(manifest, sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest()
        (stage / "artifact_manifest.json").write_text(
            json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
        (stage / "artifact_manifest.tex").write_text(
            "% Generated by artifact/scripts/render_manuscript.py; do not edit.\n"
            f"% content_sha256={manifest['content_sha256']}\n"
            f"% protocol_checksum={protocol.checksum}\n"
            "\\relax\n",
            encoding="utf-8",
        )

        figure_manifest = {
            "schema_version": "1.0",
            "evidence_classes": ["confirmatory"],
            "reportable": True,
            "family_reporting": manifest["family_reporting"],
            "sources_sha256": sources,
            "protocol_checksum": protocol.checksum,
            "outputs_sha256": {name: output_hashes[name] for name in sorted(REQUIRED_FIGURES)},
        }
        (stage / "figure_manifest.json").write_text(
            json.dumps(figure_manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
        generated.mkdir(parents=True, exist_ok=True)
        figures.mkdir(parents=True, exist_ok=True)
        for name in sorted(REQUIRED_TEXT):
            os.replace(stage / name, generated / name)
        for name in sorted(REQUIRED_FIGURES):
            os.replace(staged_figures / name, figures / name)
        os.replace(stage / "figure_manifest.json", figures / "figure_manifest.json")
        os.replace(stage / "artifact_manifest.tex", tex_manifest_path)
        os.replace(stage / "artifact_manifest.json", manifest_path)
    return manifest


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    for option in ("input", "core-ablation-input", "log-linear-input", "workload-archive", "log-linear-lock"):
        parser.add_argument(f"--{option}", action="append", required=True)
    parser.add_argument("--summary", required=True)
    parser.add_argument("--core-ablation-summary", required=True)
    parser.add_argument("--log-linear-summary", required=True)
    parser.add_argument("--protocol", required=True)
    parser.add_argument("--generated-dir", default="manuscript/generated")
    parser.add_argument("--figures-dir", default="manuscript/figures/generated")
    args = parser.parse_args(argv)
    try:
        manifest = render(args)
    except (OSError, RuntimeError, ValueError, zipfile.BadZipFile) as error:
        print(f"manuscript rendering refused: {error}", file=sys.stderr)
        return 2
    print(f"reportable manuscript artifacts -> {args.generated_dir}")
    print(f"manifest content sha256={manifest['content_sha256']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
