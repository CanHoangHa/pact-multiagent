from __future__ import annotations

import hashlib, json
from dataclasses import dataclass

from . import PIPELINE_VERSION, SCHEMA_VERSION
from .ordering import builder_order, order_blocks, order_conflict_files, order_merges

QUERY_PROMPT = (
    "You are a semantic merge conflict resolution expert. Below is a snippet of code "
    "with surrounding context that includes a merge conflict.\n"
    "Return the entire snippet (including full context) in markdown code syntax as provided, make sure you do not modify the context at all and preserve the spacing as is.\n"
    "Think in terms of intent and semantics that both sides of the merge are trying to achieve.\n"
    "If you are not sure on how to resolve the conflict or if the intent is ambiguous, please return the same snippet with the conflict.\n"
    "Here is the code snippet:\n"
)

def build_query(conflict: str, language: str) -> str:
    return f"{QUERY_PROMPT}```{language}\n{conflict}\n```"

def fingerprint(question: str, answer: str) -> str:
    return hashlib.sha256((question + "\0" + answer).encode("utf-8")).hexdigest()

@dataclass(frozen=True)
class BuilderMerge:
    repository: str
    merge_commit: str
    parent_1: str
    parent_2: str
    branch_name: str = ""

@dataclass(frozen=True)
class BuilderConflictBlock:
    repository: str
    merge_commit: str
    parent_1: str
    parent_2: str
    conflicted_file: str
    language: str
    conflict_content: str
    resolved_content: str
    cutoff_commit: str | None = None
    cutoff_timestamp: str | None = None
    branch_ref: str = ""
    resolution_commit: str | None = None
    merge_exit_code: int | None = None
    replay_verified: bool = False
    candidate_key: str | None = None

class StreamingBuilderAdapter:
    """Capture Builder-compatible records before its lossy Dataset conversion."""
    def process_repository(self, merges: list[BuilderMerge], blocks: list[BuilderConflictBlock]) -> list[dict]:
        merge_rows = order_merges([m.__dict__ for m in merges])
        merge_key={(r["repository"],r["merge_commit"]):r for r in merge_rows}
        file_rows=[]
        for block in blocks:
            merge=merge_key.get((block.repository,block.merge_commit))
            if merge is None: raise ValueError("block references unknown merge")
            file_rows.append({**block.__dict__, "merge_idx":merge["merge_idx"],
                              "branch_name":merge.get("branch_name", ""),
                              "branch_ref":block.branch_ref or merge.get("branch_ref", "")})
        file_rows=order_conflict_files(file_rows)
        block_rows=order_blocks(file_rows)
        result=[]
        for row in builder_order(block_rows):
            question=build_query(row["conflict_content"],row["language"])
            answer=row["resolved_content"]
            result.append({**row, "question":question, "answer":answer,
                "conflict_filename":f"{row['merge_idx']}-{row['file_index']}-{row['block_index']}.conflict",
                "question_answer_fingerprint":fingerprint(question,answer),
                "conflict_sha256":hashlib.sha256(row["conflict_content"].encode()).hexdigest(),
                "resolved_sha256":hashlib.sha256(answer.encode()).hexdigest(),
                "builder_transformation":"build_query/v1", "schema_version":SCHEMA_VERSION,
                "pipeline_version":PIPELINE_VERSION})
        return result

def serialize_intermediate(rows: list[dict]) -> str:
    return json.dumps(rows, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
