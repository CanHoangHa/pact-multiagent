from __future__ import annotations

from collections import Counter, defaultdict

def builder_merge_key(row: dict) -> tuple:
    return (row["repository"], row["merge_commit"])

def order_merges(rows: list[dict]) -> list[dict]:
    """Reconstruct find_merges.py's final repository/merge ordering."""
    ordered = sorted(rows, key=builder_merge_key)
    seen = set()
    result = []
    for index, row in enumerate(ordered):
        key = builder_merge_key(row)
        if key in seen:
            raise ValueError("duplicate repository/merge_commit")
        seen.add(key)
        result.append({**row, "merge_idx": index})
    return result

def order_conflict_files(rows: list[dict]) -> list[dict]:
    grouped = defaultdict(list)
    for row in rows:
        grouped[row["merge_idx"]].append(row)
    result=[]
    for merge_idx in sorted(grouped):
        files = sorted(grouped[merge_idx], key=lambda r: r["conflicted_file"])
        for file_index, row in enumerate(files):
            result.append({**row, "file_index": file_index})
    return result

def order_blocks(rows: list[dict]) -> list[dict]:
    grouped=defaultdict(list)
    for row in rows: grouped[(row["merge_idx"],row["file_index"])].append(row)
    result=[]
    for key in sorted(grouped):
        for block_index, row in enumerate(grouped[key]):
            result.append({**row, "block_index": block_index,
                "candidate_key": row.get("candidate_key") or
                f"{row['merge_idx']}-{row['file_index']}-{block_index}"})
    return result

def builder_order(rows: list[dict]) -> list[dict]:
    # build_dataset.py uses sorted(Path(directory).glob("*.conflict"));
    # preserve lexical filename order when the adapter provides it.
    return sorted(rows, key=lambda r: r.get("conflict_filename", "") or
                  (f"{r['merge_idx']}-{r['file_index']}-{r['block_index']}.conflict"))

def assert_fingerprint_multiplicity(generated: list[dict], official: list[dict], field: str = "question_answer_fingerprint") -> None:
    g=Counter(r[field] for r in generated); o=Counter(r[field] for r in official)
    if g != o: raise ValueError("duplicate fingerprint multiplicity mismatch")
