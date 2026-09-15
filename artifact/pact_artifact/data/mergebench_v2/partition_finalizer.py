"""Git-free global finalization and cross-partition accounting."""
from __future__ import annotations

from collections import Counter
from typing import Iterable, Mapping

from . import SOURCE_CASE_COUNT


def validate_partition_accounting(partitions: Iterable[Mapping], expected_targets: Mapping[str, int]) -> dict:
    rows = list(partitions)
    ids = [row["partition_id"] for row in rows]
    if len(ids) != len(set(ids)): raise ValueError("duplicate partition status")
    if set(ids) != set(expected_targets): raise ValueError("partition set mismatch")
    for row in rows:
        if int(row["official_target"]) != int(expected_targets[row["partition_id"]]):
            raise ValueError(f"official target mismatch: {row['partition_id']}")
        accounted = sum(int(row.get(name, 0)) for name in ("exact_recovered", "ambiguous", "unresolved", "complete", "terminal_failure"))
        if accounted > int(row["official_target"]): raise ValueError(f"partition over-accounted: {row['partition_id']}")
    total = sum(int(row["official_target"]) for row in rows)
    if total != SOURCE_CASE_COUNT: raise ValueError("global official target mismatch")
    return {"partition_count": len(rows), "official_target": total,
            "accounted": sum(sum(int(row.get(name, 0)) for name in ("exact_recovered", "ambiguous", "unresolved", "complete", "terminal_failure")) for row in rows),
            "partition_states": Counter(row["state"] for row in rows), "git_accessed": False}


def validate_global_case_identity(case_rows: Iterable[Mapping], source_case_ids: set[str], *, partitions: Mapping[str, str] | None = None) -> dict:
    rows = list(case_rows)
    ids = [row["case_id"] for row in rows]
    if len(ids) != len(set(ids)): raise ValueError("duplicate official case assignment")
    if set(ids) != source_case_ids: raise ValueError("missing or extra official case assignment")
    if partitions:
        for row in rows:
            if row.get("partition_id") in partitions and row.get("language") != partitions[row["partition_id"]]:
                raise ValueError("cross-partition contamination")
    return {"official_cases": len(source_case_ids), "accounted": len(rows), "identity_passed": len(rows) == SOURCE_CASE_COUNT, "git_accessed": False}
