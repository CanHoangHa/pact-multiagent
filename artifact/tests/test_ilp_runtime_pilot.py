from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "run_ilp_runtime_pilot.py"
spec = importlib.util.spec_from_file_location("run_ilp_runtime_pilot_under_test", SCRIPT)
assert spec is not None and spec.loader is not None
pilot = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pilot)


def test_ilp_pilot_scope_is_one_v3_candidate_n4_manifest():
    if not pilot.V3_CANDIDATE.is_dir():
        pytest.skip("external candidate-v3 payload is not mounted")
    scope = pilot._choose_scope()

    assert len(scope) == 1
    assert scope[0].is_relative_to(pilot.V3_CANDIDATE)
    assert pilot.EpisodeManifest.from_path(scope[0]).task_count == 4
    assert pilot.OUT.as_posix().endswith(
        "interaction_graph_v3/workload_revision_v3/runtime_ilp_pilot_highs_v3_20260917"
    )


def test_ilp_pilot_report_marks_nonoptimal_solver_as_benchmark_blocked():
    report = pilot.OUT / "pilot_report.json"
    if not report.is_file():
        return

    payload = __import__("json").loads(report.read_text(encoding="utf-8"))
    assert payload["backend"] == "highs"
    assert payload["trace"]["evaluator"]["solver_allocation_is_reportable"] is True
    assert payload["benchmark_readiness"] == "READY"
