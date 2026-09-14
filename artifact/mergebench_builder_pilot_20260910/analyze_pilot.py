from __future__ import annotations

import hashlib
import json
import statistics
import sys
from collections import Counter
from pathlib import Path

import pandas as pd
from datasets import load_from_disk


ROOT = Path(__file__).resolve().parent
PACT = ROOT.parents[1]
BUILDER_SRC = ROOT / "builder_snapshot" / "src"
sys.path.insert(0, str(BUILDER_SRC))
from build_dataset import build_query  # noqa: E402


def fingerprint(question: str, answer: str) -> str:
    return hashlib.sha256((question + "\0" + answer).encode("utf-8")).hexdigest()


raw = ROOT / "runtime_pathfix" / "python" / "raw"
blocks_dir = ROOT / "runtime_pathfix" / "python" / "conflict_blocks"
all_merges = pd.read_csv(raw / "all_merges.csv")
conflict_files = pd.read_csv(raw / "conflict_files.csv")

dataset = load_from_disk(str(ROOT / "runtime_pathfix" / "python" / "dataset_unfiltered"))
builder = dataset["test"].to_pandas()
builder["content_hash"] = [
    fingerprint(question, answer)
    for question, answer in zip(builder["question"], builder["answer"])
]

official_path = PACT / "artifact" / "mergebench_v2" / "00_source" / "official_cases.parquet"
official = pd.read_parquet(official_path)
official_counts = Counter(official["content_hash"])
match_multiplicity = [official_counts[value] for value in builder["content_hash"]]

question_rebuild = official.apply(
    lambda row: build_query(row["conflict_snippet"], row["language"]) == row["question"],
    axis=1,
)


def prompt_is_exact(row: pd.Series) -> bool:
    try:
        return json.loads(row["prompt_json"]) == [
            {"role": "user", "content": row["question"]}
        ]
    except (TypeError, json.JSONDecodeError):
        return False


prompt_exact = official.apply(prompt_is_exact, axis=1)

pact_path = (
    PACT
    / "artifact"
    / "mergebench_v2"
    / "audits"
    / "replay_6repos_v3"
    / "repositories"
    / "0000_mitsuhiko_flask.json"
)
pact = json.loads(pact_path.read_text(encoding="utf-8"))
pact_merges = {row["merge_commit"] for row in pact.get("merges", [])}
pact_records = pact.get("builder_records", [])
pact_mapping_counts = Counter(row.get("mapping_status") for row in pact_records)

sample_conflict = (blocks_dir / "8-0-1.conflict").read_text(encoding="utf-8")
sample_resolved = (blocks_dir / "8-0-1.resolved_conflict").read_text(encoding="utf-8")
ours = sample_conflict.split("<<<<<<< HEAD\n", 1)[1].split("=======\n", 1)[0]
theirs = sample_conflict.split("=======\n", 1)[1].split(">>>>>>>", 1)[0]

summary = {
    "pilot": {
        "builder_commit": "75efa749a7afb9612d0689dd4abe88a037de140d",
        "repositories_planned": [
            {"repository": "mitsuhiko/flask", "language": "python", "merge_limit": 15},
            {
                "repository": "iluwatar/java-design-patterns",
                "language": "java",
                "merge_limit": 15,
            },
        ],
        "python": {
            "merge_candidates": int(len(all_merges)),
            "conflicting_merges": int(len(conflict_files)),
            "raw_conflict_files": len(list((raw / "conflict_files").glob("*.conflict"))),
            "raw_final_merged_files": len(
                list((raw / "conflict_files").glob("*.final_merged"))
            ),
            "extracted_blocks": len(list(blocks_dir.glob("*.conflict"))),
            "extracted_resolutions": len(
                list(blocks_dir.glob("*.resolved_conflict"))
            ),
            "qa_records": int(len(builder)),
            "skipped_context_match_blocks": 1,
        },
        "java": {
            "merge_candidates": 15,
            "replay_attempts": 15,
            "successful_replays": 0,
            "obstacle": "Windows checkout path-length failures in Builder .workdir",
        },
        "instrumentation": [
            "disabled timeout_decorator on Windows to avoid nested spawn/pickling failure",
            "used conflict_file.as_posix() for git-show object path",
        ],
    },
    "official_compatibility": {
        "official_rows": int(len(official)),
        "official_question_rebuilt_exactly_by_builder_build_query": int(
            question_rebuild.sum()
        ),
        "official_question_rebuild_rate": float(question_rebuild.mean()),
        "official_prompt_json_exact": int(prompt_exact.sum()),
        "official_prompt_json_rate": float(prompt_exact.mean()),
        "official_unique_content_hashes": int(official["content_hash"].nunique()),
        "official_duplicate_rows": int(
            official.groupby("content_hash").size().loc[lambda value: value > 1].sum()
        ),
        "official_ambiguous_hash_groups": int(
            (official.groupby("content_hash").size() > 1).sum()
        ),
        "builder_records_total": int(len(builder)),
        "exact_unique_matches": int(sum(count == 1 for count in match_multiplicity)),
        "ambiguous_matches": int(sum(count > 1 for count in match_multiplicity)),
        "no_matches": int(sum(count == 0 for count in match_multiplicity)),
        "exact_match_rate": float(sum(count == 1 for count in match_multiplicity) / len(builder)),
    },
    "pact_comparison": {
        "pact_artifact": str(pact_path),
        "pact_merges_inspected": pact.get("merges_inspected"),
        "pact_merges_replayed": pact.get("merges_replayed"),
        "pact_builder_records": len(pact_records),
        "pact_mapping_status_counts": dict(pact_mapping_counts),
        "pact_answer_equals_resolved_full_file": sum(
            row.get("answer") == row.get("resolved_content") for row in pact_records
        ),
        "pact_answer_length_min_median_max": [
            min(len(row["answer"]) for row in pact_records),
            statistics.median(len(row["answer"]) for row in pact_records),
            max(len(row["answer"]) for row in pact_records),
        ],
        "same_merge_candidates": sorted(set(all_merges["merge_commit"]) & pact_merges),
        "same_qa_fingerprints": sorted(
            set(builder["content_hash"])
            & {row.get("question_answer_fingerprint") for row in pact_records}
        ),
    },
    "sample": {
        "repository": "mitsuhiko/flask",
        "merge_idx": 8,
        "merge_commit": "6a2f545bfd8ed31e19066a299296917e034aca58",
        "parent_1": "36e4a824f340fdee7ed50937ba8e7f6bc7d17f81",
        "parent_2": "30d1c5d6fcbd62d9e902209d7a207f7510e9f5dc",
        "branch_name": "refs/heads/main",
        "observed_original_file_path": "src/flask/cli.py",
        "artifact_id": "8-0",
        "block_artifact_id": "8-0-1",
        "content_hash": builder.iloc[0]["content_hash"],
        "ours": ours,
        "theirs": theirs,
        "resolved_snippet": sample_resolved,
        "question": builder.iloc[0]["question"],
        "answer": builder.iloc[0]["answer"],
        "prompt": builder.iloc[0]["prompt"].tolist(),
    },
}

(ROOT / "analysis_summary.json").write_text(
    json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
)
print(json.dumps(summary, ensure_ascii=False, indent=2))
