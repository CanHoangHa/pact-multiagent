"""Materialize the active pre-pilot Candidate-G40 package through staging only."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import shutil
import subprocess
import sys
import uuid

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT / "artifact") not in sys.path:
    sys.path.insert(0, str(ROOT / "artifact"))

from pact_artifact.data.confirmatory.cache_audit import audit_candidate_g40_cache  # noqa: E402
from pact_artifact.data.confirmatory.preparation import prepare  # noqa: E402
from pact_artifact.interaction_graph.git_history.projected import build_candidate_g  # noqa: E402


def _path(value: str) -> Path:
    path = Path(value)
    return path if path.is_absolute() else ROOT / path


def _tracked_tree_is_clean() -> bool:
    completed = subprocess.run(
        ["git", "status", "--porcelain", "--untracked-files=no"],
        cwd=ROOT,
        check=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    return not completed.stdout.strip()


def _revision() -> str:
    return subprocess.run(
        ["git", "rev-parse", "HEAD"],
        cwd=ROOT,
        check=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
    ).stdout.strip()


def _stage_path(final: Path) -> Path:
    return final.with_name(f"{final.name}.staging-{uuid.uuid4().hex}")


def _write_stage_config(config: dict, stage_inputs: Path, stage_graph: Path) -> Path:
    staged = dict(config)
    staged["output_root"] = str(stage_inputs)
    staged["g_output_root"] = str(stage_graph)
    temporary = stage_inputs.parent / f".{stage_inputs.name}.config.json"
    if temporary.exists():
        raise FileExistsError(f"staging config already exists: {temporary}")
    temporary.write_text(
        json.dumps(staged, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    return temporary


def _validate_config(
    config: dict,
    inputs_root: Path,
    graph_root: Path,
    cache_root: Path,
    audit_output: Path,
) -> None:
    if config.get("schema") != "pact.confirmatory-preparation-config/v1":
        raise ValueError("unexpected Candidate-G40 config schema")
    if inputs_root.exists() or graph_root.exists():
        raise FileExistsError("Candidate-G40 destinations already exist; never overwrite")
    if not cache_root.is_dir():
        raise FileNotFoundError(f"cache root does not exist: {cache_root}")
    if not (cache_root / "repos").is_dir():
        raise FileNotFoundError("cache root must contain repos/{owner}__{repo}.git")
    if audit_output.exists():
        raise FileExistsError(f"cache audit output already exists: {audit_output}")
    for key in (
        "decision_record",
        "tasks",
        "h_nodes",
        "h_edges",
        "repositories",
        "parameters",
    ):
        source = _path(str(config.get(key, ""))).resolve()
        if not source.is_file():
            raise FileNotFoundError(f"Candidate-G40 source is missing: {key}={source}")
    decision = json.loads(
        _path(config["decision_record"]).read_text(encoding="utf-8-sig")
    )
    if (
        decision.get("status") != "FROZEN"
        or decision.get("interaction_graph_v1", {}).get("status") != "FROZEN"
    ):
        raise ValueError("Candidate-G40 scientific policy must be FROZEN")
    if not _tracked_tree_is_clean():
        raise ValueError("tracked tree must be clean before Candidate-G40 materialization")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", default="artifact/configs/confirmatory_data_v1.json")
    parser.add_argument("--cache-root", required=True)
    parser.add_argument(
        "--cache-audit-output",
        default="artifact/results/preflight/cache_audit_40.json",
    )
    parser.add_argument("--check-only", action="store_true")
    args = parser.parse_args(argv)
    config_path = _path(args.config).resolve()
    config = json.loads(config_path.read_text(encoding="utf-8-sig"))
    inputs_root = _path(config["output_root"]).resolve()
    graph_root = _path(config["g_output_root"]).resolve()
    cache_root = _path(args.cache_root).resolve()
    audit_output = _path(args.cache_audit_output).resolve()
    _validate_config(config, inputs_root, graph_root, cache_root, audit_output)
    if args.check_only:
        print(
            json.dumps(
                {
                    "status": "READY",
                    "builder_revision": _revision(),
                    "inputs_root": str(inputs_root),
                    "graph_root": str(graph_root),
                    "cache_root": str(cache_root),
                    "cache_audit_output": str(audit_output),
                },
                indent=2,
                sort_keys=True,
            )
        )
        return 0

    stage_inputs = _stage_path(inputs_root)
    stage_graph = _stage_path(graph_root)
    stage_config = _write_stage_config(config, stage_inputs, stage_graph)
    try:
        preparation = prepare(stage_config)
        manifest = stage_inputs / "confirmatory_40_manifest.json"
        audit = audit_candidate_g40_cache(
            decision_record=_path(config["decision_record"]),
            manifest_path=manifest,
            cache_root=cache_root,
            output=audit_output,
        )
        graph = build_candidate_g(
            stage_config,
            candidate_manifest_path=manifest,
            cache_root=cache_root,
        )
        for name in (
            "interaction_weights_primary.json",
            "interaction_weights_sensitivity_730d.json",
            "interaction_weights_sensitivity_include_large.json",
        ):
            if not (stage_graph / name).is_file():
                raise ValueError(f"Candidate-G40 graph output is missing: {name}")
        # Same-volume renames are atomic per directory.  The later external release
        # descriptor is the single publication point for the combined package.
        stage_inputs.replace(inputs_root)
        stage_graph.replace(graph_root)
        print(
            json.dumps(
                {
                    "status": "CANDIDATE_NOT_FROZEN",
                    "builder_revision": _revision(),
                    "preparation": preparation,
                    "cache_audit": audit,
                    "projected_g": graph,
                },
                indent=2,
                sort_keys=True,
            )
        )
        return 0
    except Exception:
        # Staging is owned by this command and has not been published.  Final
        # destinations are intentionally never removed or overwritten.
        for path in (stage_inputs, stage_graph):
            if path.exists():
                shutil.rmtree(path)
        raise
    finally:
        if stage_config.exists():
            stage_config.unlink()


if __name__ == "__main__":
    raise SystemExit(main())
