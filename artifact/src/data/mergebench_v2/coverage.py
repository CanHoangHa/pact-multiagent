from __future__ import annotations

def validate_coverage(coverage_rows: list[dict], resource_ids: set[str]) -> None:
    for row in coverage_rows:
        if row["test_resource_id"] not in resource_ids or row["target_resource_id"] not in resource_ids:
            raise ValueError("G6 coverage references unknown resource")
        if not row["coverage_verified"]:
            raise ValueError("G6 coverage evidence not verified")

