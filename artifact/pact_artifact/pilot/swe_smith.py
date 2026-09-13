"""Build P0 task manifests from local SWE-smith exports without exposing bug patches.

This module reads an already downloaded SWE-smith JSON/JSONL/Parquet export. It
does not download the dataset, start containers, call an agent, or run tests.

Examples:
    python -m pact_artifact.pilot.swe_smith inspect --input SWE-smith.parquet
    python -m pact_artifact.pilot.swe_smith build-config --input SWE-smith.parquet \
        --footprints footprints.json --template study.json \
        --dataset-revision <revision> --split train --output p0_swe_smith.json

The footprint map is deliberately supplied separately. The dataset patch creates
the synthetic bug; it is used only to record changed paths as provenance. Neither
its text nor a generated solution is written to the output manifest.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import sys
from typing import Sequence, cast

from . import p0
from .p0_types import Footprint, P0Config, SWEsmithSource, SWEsmithTask


DEFAULT_DATASET = "SWE-bench/SWE-smith"
REQUIRED_ROW_KEYS = {"instance_id", "patch", "FAIL_TO_PASS", "PASS_TO_PASS", "image_name", "repo",
                     "problem_statement"}


def rows_from_file(path: str | Path) -> list[object]:
    """Đọc export cục bộ JSON/JSONL/Parquet; Parquet cần ``pyarrow`` và không tự tải data."""
    source = Path(path)
    if source.suffix.lower() == ".jsonl":
        rows: list[object] = []
        for number, line in enumerate(source.read_text(encoding="utf-8-sig").splitlines(), 1):
            if line.strip():
                rows.append(p0.parse_json(line, f"{source}, line {number}"))
        return rows
    if source.suffix.lower() == ".json":
        value = p0.read_json(source)
        p0.check(isinstance(value, list), f"{source}: expected a JSON array of SWE-smith rows")
        return value
    if source.suffix.lower() == ".parquet":
        try:
            import pyarrow.parquet as parquet
        except ImportError as exc:
            raise p0.P0Error("Reading Parquet requires optional dependency pyarrow; "
                             "install it or export the selected rows as JSONL first") from exc
        return parquet.read_table(source).to_pylist()
    raise p0.P0Error(f"Unsupported input {source}; use .parquet, .jsonl, or .json")


def patch_paths(patch: str) -> list[str]:
    """Rút path đã đổi từ unified diff mà không giữ lại nội dung patch tạo bug."""
    paths: set[str] = set()
    for line in patch.splitlines():
        match = re.fullmatch(r"diff --git a/(.+) b/(.+)", line)
        if not match:
            continue
        for candidate in match.groups():
            if candidate != "/dev/null":
                paths.add(p0.relative_file(candidate))
    p0.check(paths, "SWE-smith patch has no parseable changed paths")
    return sorted(paths)


def string_list(value: object, label: str, allow_empty: bool) -> list[str]:
    """Xác thực và trả danh sách string không trùng cho field test của SWE-smith."""
    p0.check(isinstance(value, list) and (allow_empty or bool(value)) and
             all(p0.nonempty(item) for item in value),
             f"{label} must be a {'possibly empty' if allow_empty else 'nonempty'} list of strings")
    result = cast(list[str], value)
    p0.check(len(result) == len(set(result)), f"{label} has duplicate values")
    return result


def source_from_row(row: object, dataset: str, revision: str, split: str) -> tuple[SWEsmithSource, str]:
    """Đổi một row SWE-smith thành source metadata an toàn và prompt cho task P0."""
    p0.check(isinstance(row, dict), "SWE-smith row must be an object")
    row = cast(dict[str, object], row)
    p0.check(REQUIRED_ROW_KEYS.issubset(row),
             f"SWE-smith row is missing required fields {sorted(REQUIRED_ROW_KEYS - set(row))}")
    instance_id = row["instance_id"]
    repo = row["repo"]
    image_name = row["image_name"]
    prompt = row["problem_statement"]
    patch = row["patch"]
    for name, value in (("instance_id", instance_id), ("repo", repo), ("image_name", image_name),
                        ("problem_statement", prompt), ("patch", patch), ("dataset", dataset),
                        ("dataset_revision", revision), ("split", split)):
        p0.check(p0.nonempty(value), f"SWE-smith {name} must be a nonempty string")
    source: SWEsmithSource = {
        "kind": "swe_smith", "dataset": dataset, "dataset_revision": revision, "split": split,
        "instance_id": cast(str, instance_id), "repo": cast(str, repo), "image_name": cast(str, image_name),
        "fail_to_pass": string_list(row["FAIL_TO_PASS"], "FAIL_TO_PASS", allow_empty=False),
        "pass_to_pass": string_list(row["PASS_TO_PASS"], "PASS_TO_PASS", allow_empty=True),
        "bug_patch_paths": patch_paths(cast(str, patch)),
    }
    return p0.validate_swe_smith_source(source), cast(str, prompt)


def footprints_from_file(path: str | Path) -> dict[str, tuple[str, list[Footprint]]]:
    """Đọc map footprint do nhóm thiết kế, được khóa theo ``instance_id``."""
    value = p0.read_json(path)
    p0.check(isinstance(value, dict) and value, "Footprint file must be a nonempty object keyed by instance_id")
    result: dict[str, tuple[str, list[Footprint]]] = {}
    for instance_id, plan in value.items():
        p0.check(p0.nonempty(instance_id), "Footprint map has an empty instance_id")
        p0.fields(plan, {"reference_footprint_id", "footprints"}, f"footprints[{instance_id}]")
        plan = cast(dict[str, object], plan)
        reference = plan["reference_footprint_id"]
        footprints = plan["footprints"]
        p0.check(p0.nonempty(reference), f"footprints[{instance_id}].reference_footprint_id is required")
        p0.check(isinstance(footprints, list) and len(footprints) >= 2,
                 f"footprints[{instance_id}] needs at least two candidate footprints")
        typed = cast(list[Footprint], footprints)
        result[instance_id] = (cast(str, reference), typed)
    return result


def config_from_rows(rows: list[object], template: object, footprints: dict[str, tuple[str, list[Footprint]]],
                     dataset: str, revision: str, split: str) -> P0Config:
    """Kết hợp row dataset, study template và footprint map thành config P0 hợp lệ."""
    p0.fields(template, {"schema_version", "study_id", "data_kind", "agent", "budget", "seeds"},
              "SWE-smith study template")
    template = cast(dict[str, object], template)
    tasks: list[SWEsmithTask] = []
    seen: set[str] = set()
    for row in rows:
        source, prompt = source_from_row(row, dataset, revision, split)
        instance_id = source["instance_id"]
        p0.check(instance_id not in seen, f"Duplicate SWE-smith instance_id: {instance_id}")
        seen.add(instance_id)
        p0.check(instance_id in footprints, f"Missing footprint plan for SWE-smith instance {instance_id}")
        reference, candidates = footprints[instance_id]
        tasks.append({"task_id": instance_id, "repo_id": source["repo"], "prompt": prompt,
                      "reference_footprint_id": reference, "footprints": candidates, "source": source})
    p0.check(tasks, "No SWE-smith tasks were selected")
    unused = set(footprints) - seen
    p0.check(not unused, f"Footprint map has unknown instance_id values: {sorted(unused)}")
    config = dict(template, tasks=tasks)
    return p0.validate_config(config)


def inspect_rows(rows: list[object], dataset: str, revision: str, split: str) -> dict[str, object]:
    """Tóm tắt row dùng được và đếm row thiếu đề bài mà không lộ patch tạo bug."""
    sources: list[SWEsmithSource] = []
    missing_problem_statement: list[str] = []
    for index, row in enumerate(rows):
        p0.check(isinstance(row, dict), f"SWE-smith row {index} must be an object")
        typed_row = cast(dict[str, object], row)
        p0.check(REQUIRED_ROW_KEYS.issubset(typed_row),
                 f"SWE-smith row {index} is missing required fields "
                 f"{sorted(REQUIRED_ROW_KEYS - set(typed_row))}")
        if not p0.nonempty(typed_row["problem_statement"]):
            instance_id = typed_row["instance_id"]
            missing_problem_statement.append(
                cast(str, instance_id) if isinstance(instance_id, str) and instance_id else f"row-{index}")
            continue
        sources.append(source_from_row(typed_row, dataset, revision, split)[0])
    return {"dataset": dataset, "dataset_revision": revision, "split": split, "rows": len(rows),
            "eligible_rows": len(sources), "excluded_rows": len(missing_problem_statement),
            "excluded_by_reason": {"missing_problem_statement": len(missing_problem_statement)},
            "excluded_sample_instance_ids": missing_problem_statement[:10],
            "repositories": len({source["repo"] for source in sources}),
            "sample": [{"instance_id": source["instance_id"], "repo": source["repo"],
                        "image_name": source["image_name"], "fail_to_pass_count": len(source["fail_to_pass"]),
                        "pass_to_pass_count": len(source["pass_to_pass"]),
                        "bug_patch_paths": source["bug_patch_paths"]}
                       for source in sources[:3]],
            "note": "The bug-generating patch text is intentionally not emitted."}


def main(argv: Sequence[str] | None = None) -> int:
    """Điểm vào CLI cho inspect và build-config của SWE-smith importer."""
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("inspect", "build-config"):
        command = commands.add_parser(name)
        command.add_argument("--input", required=True, help="Local SWE-smith .parquet, .jsonl, or .json export")
        command.add_argument("--dataset", default=DEFAULT_DATASET)
        command.add_argument("--dataset-revision", required=True,
                             help="Immutable Hugging Face revision or local export checksum")
        command.add_argument("--split", required=True)
    build = commands.choices["build-config"]
    build.add_argument("--template", required=True, help="P0 study fields excluding tasks")
    build.add_argument("--footprints", required=True, help="JSON map from instance_id to footprint plan")
    build.add_argument("--output", required=True, help="New P0 config path")
    args = parser.parse_args(argv)
    try:
        rows = rows_from_file(args.input)
        if args.command == "inspect":
            p0.emit(inspect_rows(rows, args.dataset, args.dataset_revision, args.split))
        else:
            config = config_from_rows(rows, p0.read_json(args.template), footprints_from_file(args.footprints),
                                      args.dataset, args.dataset_revision, args.split)
            p0.emit(config, args.output)
    except (p0.P0Error, OSError, ValueError) as exc:
        print(f"SWE-smith import error: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
