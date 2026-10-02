"""Semantic comparison primitives for reproduced JSON and CSV artifacts."""

from __future__ import annotations

import csv
import re
import json
import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Mapping

from .package import floats_equal


@dataclass(slots=True)
class ComparisonResult:
    equal: bool = True
    differences: list[str] = field(default_factory=list)

    def fail(self, message: str, *, limit: int = 100) -> None:
        self.equal = False
        if len(self.differences) < limit:
            self.differences.append(message)


def _tolerance(policy: Mapping[str, Any], group: str) -> tuple[float, float]:
    values = policy["floating_tolerances"][group]
    return float(values["rtol"]), float(values["atol"])


def _compare_value(
    expected: Any,
    actual: Any,
    *,
    path: str,
    policy: Mapping[str, Any],
    result: ComparisonResult,
) -> None:
    normalized_path = re.sub(r"\[\d+\]", ".*", path)
    if normalized_path in set(policy.get("ignored_json_path_patterns", ())):
        return
    leaf = path.rsplit(".", 1)[-1].split("[", 1)[0]
    if leaf in set(policy.get("ignored_fields", ())):
        return
    if type(expected) is not type(actual) and not (
        isinstance(expected, (int, float))
        and not isinstance(expected, bool)
        and isinstance(actual, (int, float))
        and not isinstance(actual, bool)
    ):
        result.fail(f"{path}: type {type(actual).__name__} != {type(expected).__name__}")
        return
    if isinstance(expected, Mapping):
        relocated_path = False
        if normalized_path in set(policy.get("sha256_bound_path_records", ())):
            digest = expected.get("sha256")
            relocated_path = (
                isinstance(digest, str) and re.fullmatch(r"[0-9a-f]{64}", digest) is not None
                and actual.get("sha256") == digest
                and isinstance(expected.get("path"), str)
                and isinstance(actual.get("path"), str)
            )
        expected_keys = set(expected) - set(policy.get("ignored_fields", ()))
        actual_keys = set(actual) - set(policy.get("ignored_fields", ()))
        if expected_keys != actual_keys:
            result.fail(f"{path}: key mismatch expected={sorted(expected_keys)} actual={sorted(actual_keys)}")
        for key in sorted(expected_keys & actual_keys):
            if key == "path" and relocated_path:
                continue
            _compare_value(
                expected[key], actual[key], path=f"{path}.{key}", policy=policy, result=result
            )
        return
    if isinstance(expected, list):
        if len(expected) != len(actual):
            result.fail(f"{path}: list length {len(actual)} != {len(expected)}")
        for index, (left, right) in enumerate(zip(expected, actual)):
            _compare_value(
                left, right, path=f"{path}[{index}]", policy=policy, result=result
            )
        return
    if isinstance(expected, (int, float)) and not isinstance(expected, bool):
        if leaf in set(policy.get("exact_fields", ())) or isinstance(expected, int):
            if actual != expected:
                result.fail(f"{path}: {actual!r} != {expected!r}")
            return
        group = "solver_gap_bound" if leaf in {"gap", "bound", "solver_gap", "solver_bound"} else "analysis"
        rtol, atol = _tolerance(policy, group)
        if not floats_equal(float(actual), float(expected), rtol=rtol, atol=atol):
            result.fail(f"{path}: {actual!r} != {expected!r} within rtol={rtol}, atol={atol}")
        return
    if actual != expected:
        result.fail(f"{path}: {actual!r} != {expected!r}")


def compare_json(expected_path: Path, actual_path: Path, policy: Mapping[str, Any]) -> ComparisonResult:
    expected = json.loads(expected_path.read_text(encoding="utf-8"))
    actual = json.loads(actual_path.read_text(encoding="utf-8"))
    result = ComparisonResult()
    _compare_value(expected, actual, path="$", policy=policy, result=result)
    return result


def _csv_key(row: Mapping[str, str], family_id: str, shard: str) -> tuple[str, ...]:
    def value(*names: str) -> str:
        for name in names:
            if name in row:
                return str(row[name])
        raise ValueError(f"CSV lacks canonical key field {names}")

    return (
        family_id,
        shard,
        value("manifest_id", "episode_id"),
        value("method_id", "method"),
        value("gamma"),
        value("seed_slot"),
        value("repetition_index"),
    )


def _parse_number(value: str) -> float | None:
    try:
        parsed = float(value)
    except ValueError:
        return None
    return parsed if math.isfinite(parsed) else float("nan")


def compare_csv(
    expected_path: Path,
    actual_path: Path,
    policy: Mapping[str, Any],
    *,
    family_id: str,
    shard: str,
) -> ComparisonResult:
    """Compare canonical-sorted CSV rows without loading the whole file."""
    result = ComparisonResult()
    with expected_path.open("r", encoding="utf-8", newline="") as left_stream, actual_path.open(
        "r", encoding="utf-8", newline=""
    ) as right_stream:
        left = csv.DictReader(left_stream)
        right = csv.DictReader(right_stream)
        if left.fieldnames != right.fieldnames:
            result.fail(f"CSV headers differ: {right.fieldnames} != {left.fieldnames}")
            return result
        prior_left: tuple[str, ...] | None = None
        prior_right: tuple[str, ...] | None = None
        row_number = 1
        while True:
            expected = next(left, None)
            actual = next(right, None)
            if expected is None or actual is None:
                if expected is not None or actual is not None:
                    result.fail("CSV row counts differ")
                break
            row_number += 1
            left_key = _csv_key(expected, family_id, shard)
            right_key = _csv_key(actual, family_id, shard)
            if prior_left is not None and left_key <= prior_left:
                result.fail(f"expected CSV is not canonical-sorted at row {row_number}")
            if prior_right is not None and right_key <= prior_right:
                result.fail(f"actual CSV is not canonical-sorted at row {row_number}")
            prior_left, prior_right = left_key, right_key
            if left_key != right_key:
                result.fail(f"row {row_number}: cell key {right_key} != {left_key}")
                continue
            for field_name in left.fieldnames or ():
                if field_name in set(policy.get("ignored_fields", ())):
                    continue
                expected_value = expected[field_name]
                actual_value = actual[field_name]
                if field_name in set(policy.get("exact_fields", ())):
                    if actual_value != expected_value:
                        result.fail(f"row {row_number}.{field_name}: exact mismatch")
                    continue
                left_number = _parse_number(expected_value)
                right_number = _parse_number(actual_value)
                if left_number is None or right_number is None:
                    if actual_value != expected_value:
                        result.fail(f"row {row_number}.{field_name}: value mismatch")
                    continue
                group = "solver_gap_bound" if field_name in {"gap", "bound", "solver_gap", "solver_bound"} else "execution"
                rtol, atol = _tolerance(policy, group)
                if not floats_equal(right_number, left_number, rtol=rtol, atol=atol):
                    result.fail(f"row {row_number}.{field_name}: numeric mismatch")
    return result
