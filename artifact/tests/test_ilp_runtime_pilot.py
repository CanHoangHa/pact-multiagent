from __future__ import annotations

import importlib.util
import json
from pathlib import Path


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "run_ilp_runtime_pilot.py"
spec = importlib.util.spec_from_file_location("run_ilp_runtime_pilot_under_test", SCRIPT)
assert spec is not None and spec.loader is not None
pilot = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pilot)


def test_ilp_pilot_scope_is_one_v3_candidate_n4_manifest(tmp_path):
    level = tmp_path / pilot.PILOT_LEVEL
    level.mkdir()
    fixtures = (
        ("repo-b", 0.5, 4),
        ("repo-a", 0.8, 4),
        ("repo-a", 0.2, 4),
        ("repo-a", 0.1, 8),
    )
    for index, (repository, delta, task_count) in enumerate(fixtures):
        (level / f"candidate-{index}.json").write_text(
            json.dumps(
                {
                    "repository": repository,
                    "notes": {"actual_delta": delta, "task_count": task_count},
                }
            ),
            encoding="utf-8",
        )

    scope = pilot._choose_scope(tmp_path)

    assert len(scope) == 1
    assert scope[0].is_relative_to(tmp_path)
    selected = json.loads(scope[0].read_text(encoding="utf-8"))
    assert selected["repository"] == "repo-a"
    assert selected["notes"] == {"actual_delta": 0.2, "task_count": 4}
    assert pilot.OUT.as_posix().endswith(
        "interaction_graph_v3/workload_revision_v3/runtime_ilp_pilot_highs_v3_20260917"
    )


def test_ilp_pilot_report_never_claims_statistical_benchmark_readiness():
    report = pilot.OUT / "pilot_report.json"
    if not report.is_file():
        return

    payload = __import__("json").loads(report.read_text(encoding="utf-8"))
    assert payload["backend"] == "highs"
    assert payload["trace"]["evaluator"]["solver_allocation_is_reportable"] is True
    assert payload["benchmark_readiness"] == "BLOCKED_STATISTICAL_GATE_NOT_RUN"
    assert payload["pilot_gate_status"] == "NOT_RUN"
