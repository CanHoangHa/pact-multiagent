from __future__ import annotations

import signal

from pact_artifact.coordination.runtime import RuntimeRunSpec, SolverConfig
from pact_artifact.coordination.contracts import CoordinationInstance, RunBudget
from pact_artifact.coordination.methods import ilp
from pact_artifact.coordination.methods.ilp import (
    APPROVED_HIGHS_SOLVER_IDENTITY,
    APPROVED_SOLVER_IDENTITY,
    CbcExecution,
    cbc_seed_pair,
    solver_config_from_protocol,
    solver_identity_checksum,
    validate_solver_protocol,
    approved_solver_identity,
    map_canonical_solver_status,
    map_cbc_result,
    pulp_solver_options,
    supervise_process,
)
from pact_artifact.coordination.methods.ilp import SolverReport
from pact_artifact.coordination.protocol import (
    approved_solver_profile,
    iter_protocol_cells,
    load_runtime_protocol,
)
from pact_artifact.game import (
    AgentId,
    Allocation,
    Bundle,
    CandidateSet,
    GameConfig,
    ResourceId,
)
from tests.game.fakes import InMemoryInteractionGraph, LinearDelayProvider


def _single_bundle_instance() -> CoordinationInstance:
    agent = AgentId("agent")
    bundle = Bundle([ResourceId("resource")])
    return CoordinationInstance(
        candidates={agent: CandidateSet([bundle])},
        initial_allocation=Allocation({agent: bundle}),
        graph=InMemoryInteractionGraph(),
        delays=LinearDelayProvider(1.0),
        game_config=GameConfig(gamma=1.0),
    )


def test_solver_config_is_immutable_and_serializable():
    config = SolverConfig(
        backend="cbc", solver_time_limit_seconds=2.5,
        process_time_limit_seconds=5.0, threads=1, logical_solver_seed=17,
        relative_gap=0.01
    )
    spec = RuntimeRunSpec(
        # This unit test exercises the standalone immutable config contract, not
        # production confirmatory execution.  Keep it explicitly historical so it
        # does not pretend that ad-hoc pilot controls are a production protocol.
        protocol_version="runtime-v1",
        seed_namespace="pilot",
        seed_slot=0,
        effective_seed=3,
        activation_order=("a",),
        method_id="ilp",
        gamma=1.0,
        solver_config=config,
    )
    assert spec.to_json()["solver_config"] == {
        "backend": "cbc", "solver_time_limit_seconds": 2.5,
        "process_time_limit_seconds": 5.0, "threads": 1,
        "logical_solver_seed": 17, "relative_gap": 0.01,
    }
    assert SolverConfig.from_json(spec.to_json()["solver_config"]) == config


def test_solver_config_rejects_implicit_or_invalid_values():
    for values in (
        {"backend": ""},
        {"backend": "cbc", "solver_time_limit_seconds": 0},
        {"backend": "cbc", "threads": 0},
        {"backend": "cbc", "logical_solver_seed": -1},
        {"backend": "cbc", "relative_gap": -0.1},
    ):
        try:
            SolverConfig(**values)
        except (TypeError, ValueError):
            pass
        else:
            raise AssertionError(f"accepted invalid solver config: {values}")


def test_cbc_backend_options_receive_every_runtime_control():
    clp_seed, cbc_seed = cbc_seed_pair(91, "episode-a", 0)
    assert pulp_solver_options({
        "solver_time_limit_seconds": 7.5, "process_time_limit_seconds": 9.0,
        "threads": 1, "logical_solver_seed": 91,
        "clp_seed": clp_seed, "cbc_seed": cbc_seed,
        "relative_gap": 0.02,
    }) == {
        "timeLimit": 7.5, "threads": 1, "gapRel": 0.02,
        "timeMode": "elapsed",
        "options": ["randomSeed", str(clp_seed), "randomCbcSeed", str(cbc_seed)],
    }


def test_cbc_argv_keeps_seed_values_positive():
    builder = getattr(ilp, "build_cbc_argv", None)
    assert builder is not None, "CBC argv builder is not available"
    argv = builder(
        "cbc.exe", "problem.mps", "solution.sol", time_limit=1.0,
        options=["randomSeed", "17", "randomCbcSeed", "23"],
        generated_options=["threads 1", "timeMode elapsed"],
    )

    assert argv[argv.index("-randomSeed") + 1] == "17"
    assert argv[argv.index("-randomCbcSeed") + 1] == "23"
    assert "-17" not in argv
    assert "-23" not in argv


def test_cbc_argv_prefixes_generated_option_names():
    argv = ilp.build_cbc_argv(
        "cbc.exe", "problem.mps", "solution.sol", time_limit=1.0,
        options=[],
        generated_options=["threads 1", "ratio 0.0", "timeMode elapsed"],
    )

    assert argv[argv.index("-threads") + 1] == "1"
    assert argv[argv.index("-ratio") + 1] == "0.0"
    assert argv[argv.index("-timeMode") + 1] == "elapsed"
    assert "threads" not in argv
    assert "ratio" not in argv
    assert "timeMode" not in argv


def test_supervised_cbc_writes_mps_to_mps_file_and_reads_solution():
    pulp = __import__("pytest").importorskip("pulp")
    problem = pulp.LpProblem("cbc_suffix_regression", pulp.LpMinimize)
    variable = pulp.LpVariable("x", cat="Binary")
    problem += variable
    problem += variable >= 0

    execution = ilp.solve_cbc_supervised(
        problem,
        {
            "solver_time_limit_seconds": 1.0,
            "process_time_limit_seconds": 2.0,
            "threads": 1,
            "relative_gap": 0.0,
            "clp_seed": 17,
            "cbc_seed": 23,
        },
    )

    assert execution.process_gone is True
    assert execution.raw_status != "MissingSolution"
    assert execution.solution_verified is True


def test_solver_status_mapping_distinguishes_timeout_without_incumbent():
    assert SolverReport("timed_out", 10.0, None, 1.0, "cbc").diagnostics()[
        "solver_status_canonical"
    ] == "TIMEOUT_NO_SOLUTION"
    assert SolverReport(
        "timed_out", 10.0, None, 1.0, "cbc", solution_verified=True
    ).diagnostics()["solver_status_canonical"] == "FEASIBLE_TIMEOUT"
    assert SolverReport("timed_out", None, None, 1.0, "cbc").diagnostics()[
        "solver_status_canonical"
    ] == "TIMEOUT_NO_SOLUTION"


def test_optimal_status_requires_verified_solution_and_proof():
    with __import__("pytest").raises(ValueError, match="optimality proof"):
        SolverReport(
            "optimal", 10.0, 10.0, 1.0, "cbc", solution_verified=True
        )

    report = SolverReport(
        "optimal", 10.0, 10.0, 1.0, "cbc",
        solution_verified=True, optimality_proven=True,
    )
    diagnostics = report.diagnostics()
    assert diagnostics["solver_is_exact"] is True
    assert diagnostics["solver_optimality_proven"] is True


def test_timeout_incumbent_is_verified_but_never_exact():
    report = SolverReport(
        "timed_out", 10.0, None, 1.0, "cbc", solution_verified=True,
        process_gone=True,
    )
    diagnostics = report.diagnostics()
    assert diagnostics["solver_solution_verified"] is True
    assert diagnostics["solver_optimality_proven"] is False
    assert diagnostics["solver_is_exact"] is False
    assert diagnostics["solver_allocation_is_reportable"] is True


def test_solver_status_mapping_keeps_mathematical_and_execution_failures_distinct():
    assert map_canonical_solver_status("Infeasible", has_incumbent=False) == "INFEASIBLE"
    assert map_canonical_solver_status(
        "Optimal - objective value 10", has_incumbent=True, solution_verified=True,
        optimality_proven=True,
    ) == "OPTIMAL"
    assert map_canonical_solver_status(
        "Stopped on time - objective 10", has_incumbent=True,
        solution_verified=True,
    ) == "FEASIBLE_TIMEOUT"
    assert map_canonical_solver_status("Unbounded", has_incumbent=False) == "UNBOUNDED"
    assert map_canonical_solver_status("Unavailable", has_incumbent=False) == "UNAVAILABLE"
    assert map_canonical_solver_status("Undefined", has_incumbent=False) == "ERROR"
    assert map_canonical_solver_status("ProcessHardTimeout", has_incumbent=False) == "TIMEOUT_NO_SOLUTION"


def test_highs_timeout_with_raw_optimal_token_is_never_canonical_optimal():
    report = SolverReport(
        "timed_out",
        10.0,
        None,
        5.0,
        "highs",
        raw_status="Optimal",
        solution_verified=True,
        optimality_proven=False,
        process_gone=True,
    )

    diagnostics = report.diagnostics()

    assert diagnostics["solver_status_canonical"] == "FEASIBLE_TIMEOUT"
    assert diagnostics["solver_is_exact"] is False


def test_cbc_result_uses_raw_termination_and_verified_incumbent():
    optimal = map_cbc_result(raw_status="Optimal", timed_out=False,
                             incumbent_objective=10.0, bound=10.0,
                             solution_verified=True, optimality_proven=True,
                             solution_status=1)
    assert optimal.status == "OPTIMAL"
    assert optimal.best_bound == 10.0

    stopped = map_cbc_result(raw_status="Stopped on time - objective 10",
                             timed_out=True, incumbent_objective=10.0, bound=10.0,
                             solution_verified=True)
    assert stopped.status == "FEASIBLE_TIMEOUT"
    assert stopped.best_bound is None

    no_solution = map_cbc_result(raw_status="Stopped", timed_out=True,
                                 incumbent_objective=None, bound=None,
                                 solution_verified=False)
    assert no_solution.status == "TIMEOUT_NO_SOLUTION"


def test_cbc_status_reconciliation_rejects_inconsistent_solution_status():
    inconsistent = map_cbc_result(
        raw_status="Optimal - objective value 10", timed_out=False,
        incumbent_objective=10.0, bound=10.0, solution_verified=True,
        optimality_proven=True, solution_status=2,
    )
    assert inconsistent.status == "ERROR"
    assert inconsistent.optimality_proven is False

    stopped = map_cbc_result(
        raw_status="Stopped on time - objective 10", timed_out=False,
        incumbent_objective=10.0, bound=10.0, solution_verified=True,
        optimality_proven=False, solution_status=2,
    )
    assert stopped.status == "FEASIBLE_TIMEOUT"
    assert stopped.solution_verified is True


def test_production_execution_requires_pulp_solution_status_for_optimality():
    execution = CbcExecution(
        lp_status="Optimal",
        raw_status="Optimal - objective value 10",
        hard_timeout=False,
        process_wall_clock_seconds=0.2,
        process_gone=True,
        solution_verified=True,
        optimality_proven=True,
        solution_status=2,
    )
    mapped = ilp.map_cbc_execution(execution, incumbent_objective=10.0)
    assert mapped.status == "ERROR"
    assert mapped.optimality_proven is False
    assert mapped.solution_status == 2


def test_solver_report_diagnostics_reconciles_raw_and_pulp_statuses():
    report = SolverReport(
        "optimal", 10.0, 10.0, 1.0, "cbc",
        raw_status="Optimal - objective value 10",
        solution_verified=True,
        optimality_proven=True,
        solution_status=2,
        process_gone=True,
    )

    diagnostics = report.diagnostics()

    assert diagnostics["solver_status_canonical"] == "ERROR"
    assert diagnostics["solver_is_exact"] is False
    assert diagnostics["solver_allocation_is_reportable"] is False
    assert diagnostics["solver_solution_verified"] is False
    assert diagnostics["solver_optimality_proven"] is False


def test_raw_cbc_status_is_retained_in_solver_diagnostics():
    raw_status = "Optimal - objective value 10.00000000"
    report = SolverReport(
        "optimal", 10.0, 10.0, 1.0, "cbc", raw_status=raw_status,
        solution_verified=True, optimality_proven=True,
    )
    assert report.diagnostics()["solver_raw_status"] == raw_status


def test_timeout_without_verified_incumbent_is_not_reportable():
    assert ilp.solver_allocation_is_reportable(
        SolverReport("timed_out", None, None, 1.0, "cbc")
    ) is False
    assert ilp.solver_allocation_is_reportable(
        SolverReport(
            "timed_out", 10.0, None, 1.0, "cbc", solution_verified=True,
            process_gone=True,
        )
    ) is True


def test_highs_timeout_is_not_reportable_when_the_child_process_remains():
    assert ilp.solver_allocation_is_reportable(
        SolverReport(
            "timed_out", 10.0, None, 1.0, "highs", solution_verified=True,
            process_gone=False,
        )
    ) is False


def test_highs_supervisor_failure_maps_to_error_not_timeout():
    execution = CbcExecution(
        lp_status="Not Solved",
        raw_status="ProcessSupervisorError",
        hard_timeout=True,
        process_wall_clock_seconds=2.0,
        process_gone=False,
        backend="highs",
    )
    mapped = ilp.map_highs_execution(execution, incumbent_objective=10.0)
    assert mapped.status == "ERROR"
    assert mapped.objective is None


def test_highs_timeout_retains_a_valid_dual_bound_and_gap():
    execution = CbcExecution(
        lp_status="Not Solved",
        raw_status="TimeLimit",
        hard_timeout=False,
        process_wall_clock_seconds=1.5,
        process_gone=True,
        backend="highs",
        solution_verified=True,
        optimality_proven=False,
        solution_status=2,
        best_bound=7.0,
    )

    mapped = ilp.map_highs_execution(execution, incumbent_objective=10.0)
    assert mapped.status == "FEASIBLE_TIMEOUT"
    assert mapped.best_bound == 7.0

    diagnostics = SolverReport(
        "timed_out",
        10.0,
        mapped.best_bound,
        1.5,
        "highs",
        raw_status="TimeLimit",
        solution_verified=True,
        optimality_proven=False,
        process_gone=True,
        solution_status=2,
    ).diagnostics()
    assert diagnostics["solver_best_bound"] == 7.0
    assert diagnostics["solver_gap"] == 0.3
    assert diagnostics["solver_is_exact"] is False


def test_highs_timeout_rejects_a_bound_above_the_incumbent():
    execution = CbcExecution(
        lp_status="Not Solved",
        raw_status="TimeLimit",
        hard_timeout=False,
        process_wall_clock_seconds=1.5,
        process_gone=True,
        backend="highs",
        solution_verified=True,
        optimality_proven=False,
        solution_status=2,
        best_bound=11.0,
    )

    mapped = ilp.map_highs_execution(execution, incumbent_objective=10.0)
    assert mapped.best_bound is None


def test_unverified_timeout_discards_objective_bound_and_gap_claims():
    report = SolverReport(
        "timed_out", 10.0, 9.0, 1.0, "cbc", solution_verified=False
    )
    diagnostics = report.diagnostics()
    assert diagnostics["solver_status_canonical"] == "TIMEOUT_NO_SOLUTION"
    assert diagnostics["solver_allocation_is_reportable"] is False
    assert "solver_objective" not in diagnostics
    assert "solver_best_bound" not in diagnostics
    assert "solver_gap" not in diagnostics


def test_verified_timeout_never_emits_bound_or_gap_without_proof():
    report = SolverReport(
        "timed_out", 10.0, 9.0, 1.0, "cbc", solution_verified=True,
        process_gone=True,
    )
    diagnostics = report.diagnostics()
    assert diagnostics["solver_status_canonical"] == "FEASIBLE_TIMEOUT"
    assert diagnostics["solver_allocation_is_reportable"] is True
    assert diagnostics["solver_objective"] == 10.0
    assert "solver_best_bound" not in diagnostics
    assert "solver_gap" not in diagnostics


def test_cbc_seed_pair_is_stable_separate_and_backend_safe():
    raw = (1 << 64) - 1
    first = cbc_seed_pair(raw, "episode-a", 0)
    assert first == cbc_seed_pair(raw, "episode-a", 0)
    assert first[0] != first[1]
    assert all(1 <= seed <= 2_147_483_647 for seed in first)
    assert first != cbc_seed_pair(0, "episode-a", 0)


def test_protocol_solver_config_is_frozen_and_does_not_materialize_cbc_streams():
    protocol = load_runtime_protocol()
    config = solver_config_from_protocol(
        protocol, episode_id="episode-a", seed_slot=2, repetition_index=4
    )

    assert config["backend"] == "highs"
    assert config["solver_time_limit_seconds"] == 1.0
    assert config["process_time_limit_seconds"] == 2.0
    assert config["threads"] == 1
    assert config["relative_gap"] == 0.0
    assert config["logical_solver_seed"] == protocol.seed_for(
        "episode-a", 2, "solver", repetition_index=4
    )
    assert "clp_seed" not in config
    assert "cbc_seed" not in config
    assert "main.yaml" not in str(config).lower()


def test_primary_runtime_protocol_selects_highs_backend():
    protocol = load_runtime_protocol()
    assert protocol.protocol_version == "runtime-confirmatory-v2"
    assert protocol.ilp["backend"] == "highs"


@__import__("pytest").mark.parametrize(
    "path,expected_total,expected_ilp",
    [
        ("artifact/configs/runtime_protocol.yaml", 1080, 108),
        ("artifact/configs/runtime_protocol_v3.yaml", 973, 1),
        ("artifact/configs/runtime_protocol_v4.yaml", 973, 1),
        ("artifact/configs/runtime_protocol_v5.yaml", 973, 1),
    ],
)
def test_approved_solver_profile_and_registered_cells_share_protocol_controls(
    path, expected_total, expected_ilp
):
    protocol = load_runtime_protocol(path)
    assert dict(approved_solver_profile(protocol)) == dict(protocol.ilp)
    cells = tuple(iter_protocol_cells(protocol, "episode"))
    assert len(cells) == expected_total
    assert sum(cell.method_id == "ilp" for cell in cells) == expected_ilp


def test_highs_identity_is_explicit_and_measured():
    identity = getattr(ilp, "highs_identity", None)
    assert identity is not None, "HiGHS identity probe is not available"
    measured = identity()
    assert measured["highspy_distribution_version"] == "1.15.1"
    assert measured["highs_library_version"] == "1.15.1"
    assert len(measured["highspy_native_sha256"]) == 64


def test_highs_native_module_discovery_accepts_linux_shared_objects(tmp_path):
    native = tmp_path / "_core.cpython-312-x86_64-linux-gnu.so"
    native.write_bytes(b"native")
    assert ilp._highs_native_candidates(tmp_path) == [native]


def test_highs_approved_identity_is_portable_across_native_wheels():
    assert approved_solver_identity("highs") == APPROVED_HIGHS_SOLVER_IDENTITY
    assert "highspy_native_sha256" not in approved_solver_identity("highs")


def test_highs_solver_returns_verified_optimum_on_tiny_problem():
    pulp = __import__("pytest").importorskip("pulp")
    solve = getattr(ilp, "solve_highs_supervised", None)
    assert solve is not None, "HiGHS solver path is not available"
    problem = pulp.LpProblem("highs_runtime_regression", pulp.LpMinimize)
    variable = pulp.LpVariable("x", lowBound=0, upBound=1, cat="Binary")
    problem += variable
    problem += variable >= 1

    execution = solve(
        problem,
        {
            "solver_time_limit_seconds": 1.0,
            "process_time_limit_seconds": 2.0,
            "threads": 1,
            "relative_gap": 0.0,
        },
    )

    assert execution.raw_status == "Optimal"
    assert execution.solution_verified is True
    assert execution.optimality_proven is True
    assert execution.process_gone is True


def test_highs_process_deadline_is_hard_and_reaps_the_child():
    pulp = __import__("pytest").importorskip("pulp")
    solve = getattr(ilp, "solve_highs_supervised", None)
    problem = pulp.LpProblem("highs_process_deadline_regression", pulp.LpMinimize)
    variable = pulp.LpVariable("x", lowBound=0, upBound=1, cat="Binary")
    problem += variable
    problem += variable >= 1

    execution = solve(
        problem,
        {
            "solver_time_limit_seconds": 1.0,
            "process_time_limit_seconds": 0.001,
            "threads": 1,
            "relative_gap": 0.0,
        },
    )

    assert execution.hard_timeout is True
    assert execution.process_gone is True
    assert execution.raw_status == "ProcessHardTimeout"


def test_solver_protocol_rejects_controls_or_version_drift_but_records_native_hash():
    protocol = load_runtime_protocol()
    measured = dict(APPROVED_HIGHS_SOLVER_IDENTITY)
    measured.update(
        highspy_native_path="platform-specific/_core.pyd",
        highspy_native_sha256="0" * 64,
    )
    validate_solver_protocol(protocol, measured)

    bad_identity = dict(measured)
    bad_identity["highs_library_version"] = "1.15.0"
    try:
        validate_solver_protocol(protocol, bad_identity)
    except ValueError as error:
        assert "identity" in str(error).lower()
    else:
        raise AssertionError("accepted an unapproved HiGHS identity")

    bad_protocol = protocol.ilp.copy()
    bad_protocol["threads"] = 2
    with __import__("pytest").raises(ValueError, match="approved checked-in protocol"):
        validate_solver_protocol(
            __import__("dataclasses").replace(protocol, ilp=bad_protocol),
            APPROVED_HIGHS_SOLVER_IDENTITY,
        )


def test_ilp_run_rejects_unapproved_version_before_solver_invocation(monkeypatch):
    protocol = load_runtime_protocol()
    config = solver_config_from_protocol(
        protocol, episode_id="episode-a", seed_slot=0, repetition_index=0
    )
    bad_identity = dict(APPROVED_HIGHS_SOLVER_IDENTITY)
    bad_identity["highs_library_version"] = "1.15.0"
    monkeypatch.setattr(ilp, "highs_identity", lambda: bad_identity)

    with __import__("pytest").raises(ValueError, match="identity mismatch"):
        ilp.IlpMethod(
            backend="highs",
            runtime_protocol=protocol,
            episode_id="episode-a",
            seed_slot=0,
            repetition_index=0,
        ).run(
            _single_bundle_instance(), RunBudget(seed=1, max_decisions=1, solver_config=config)
        )


def test_process_supervisor_failure_is_not_a_timeout():
    execution = CbcExecution(
        lp_status="Not Solved", raw_status="ProcessSupervisorError",
        hard_timeout=True, process_wall_clock_seconds=2.0, process_gone=False,
    )
    assert ilp.classify_cbc_execution(execution) == (
        "error", "process_supervisor"
    )


def test_process_supervisor_failure_is_non_reportable():
    report = SolverReport(
        "error", None, None, 2.0, "cbc",
        raw_status="ProcessSupervisorError",
        termination_source="process_supervisor",
        process_gone=False,
    )
    assert ilp.solver_allocation_is_reportable(report) is False
    assert report.diagnostics()["solver_termination_source"] == "process_supervisor"


def test_solve_with_pulp_fails_closed_when_process_tree_is_not_gone(monkeypatch):
    execution = CbcExecution(
        lp_status="Not Solved",
        raw_status="ProcessSupervisorError",
        hard_timeout=True,
        process_wall_clock_seconds=2.0,
        process_gone=False,
        solution_status=2,
    )
    monkeypatch.setattr(ilp, "solve_cbc_supervised", lambda problem, config: execution)
    config = {
        "backend": "cbc",
        "solver_time_limit_seconds": 1.0,
        "process_time_limit_seconds": 2.0,
        "threads": 1,
        "logical_solver_seed": 17,
        "clp_seed": 19,
        "cbc_seed": 23,
        "relative_gap": 0.0,
    }

    _, report = ilp.IlpMethod()._solve_with_pulp(
        _single_bundle_instance(), config
    )

    assert report.status == "error"
    assert ilp.solver_allocation_is_reportable(report) is False
    assert report.diagnostics()["solver_termination_source"] == "process_supervisor"


def test_production_solver_diagnostics_retain_solution_status_and_proof_evidence(
    monkeypatch,
):
    execution = CbcExecution(
        lp_status="Optimal",
        raw_status="Optimal - objective value 10",
        hard_timeout=False,
        process_wall_clock_seconds=0.2,
        process_gone=True,
        solution_verified=True,
        optimality_proven=False,
        solution_status=2,
    )
    def fake_solve(problem, config):
        for variable in problem.variables():
            if variable.name.startswith(("x_", "y_")):
                variable.varValue = 1
        return execution

    monkeypatch.setattr(ilp, "solve_cbc_supervised", fake_solve)
    config = {
        "backend": "cbc",
        "solver_time_limit_seconds": 1.0,
        "process_time_limit_seconds": 2.0,
        "threads": 1,
        "logical_solver_seed": 17,
        "clp_seed": 19,
        "cbc_seed": 23,
        "relative_gap": 0.0,
    }
    _, report = ilp.IlpMethod()._solve_with_pulp(
        _single_bundle_instance(), config
    )

    diagnostics = report.diagnostics()
    assert report.status == "error"
    assert diagnostics["solver_solution_status"] == 2
    assert diagnostics["solver_optimality_proven"] is False
    assert diagnostics["solver_is_exact"] is False


def test_solver_identity_checksum_is_recorded_in_diagnostics():
    checksum = solver_identity_checksum(APPROVED_SOLVER_IDENTITY)
    report = SolverReport(
        "error", None, None, 1.0, "cbc",
        solver_identity_checksum=checksum,
    )
    assert report.diagnostics()["solver_identity_checksum"] == checksum


def test_solver_identity_failure_is_explicit_in_diagnostics(monkeypatch):
    monkeypatch.setattr(
        ilp, "cbc_identity", lambda: (_ for _ in ()).throw(RuntimeError("probe failure"))
    )
    diagnostics = SolverReport("error", None, None, 1.0, "cbc").diagnostics()
    assert diagnostics["solver_identity_status"] == "error"
    assert "probe failure" in diagnostics["solver_identity_error"]
    assert diagnostics["solver_identity_checksum"] == "ERROR"


def test_solver_identity_failure_preserves_explicit_checksum(monkeypatch):
    checksum = solver_identity_checksum(APPROVED_SOLVER_IDENTITY)
    monkeypatch.setattr(
        ilp, "cbc_identity", lambda: (_ for _ in ()).throw(RuntimeError("probe failure"))
    )

    diagnostics = SolverReport(
        "error", None, None, 1.0, "cbc", solver_identity_checksum=checksum
    ).diagnostics()

    assert diagnostics["solver_identity_status"] == "error"
    assert "probe failure" in diagnostics["solver_identity_error"]
    assert diagnostics["solver_identity_checksum"] == checksum


def test_solver_identity_checksum_is_canonical_but_sensitive_to_identity_changes():
    identity = dict(APPROVED_SOLVER_IDENTITY)
    reordered = dict(reversed(list(identity.items())))
    assert solver_identity_checksum(identity) == solver_identity_checksum(reordered)
    changed = dict(identity)
    changed["cbc_executable_version"] = "different"
    assert solver_identity_checksum(identity) != solver_identity_checksum(changed)


def test_supervisor_terminates_a_child_that_exceeds_deadline():
    class FakeProcess:
        pid = 123
        returncode = None
        def wait(self, timeout=None):
            raise TimeoutError("deadline")
        def terminate(self):
            self.returncode = -15
        def kill(self):
            self.returncode = -9
        def poll(self):
            return self.returncode

    process = FakeProcess()
    result = supervise_process(
        lambda: process,
        deadline_seconds=0.01,
        identity_probe=lambda pid: (),
    )
    assert result.hard_timeout is True
    assert result.process_gone is False
    assert process.returncode == -9


def test_highs_supervisor_uses_fork_when_available(monkeypatch):
    monkeypatch.setattr(
        ilp.multiprocessing,
        "get_all_start_methods",
        lambda: ["fork", "spawn"],
    )
    assert ilp._highs_process_start_method() == "fork"


def test_highs_supervisor_falls_back_to_spawn(monkeypatch):
    monkeypatch.setattr(
        ilp.multiprocessing,
        "get_all_start_methods",
        lambda: ["spawn"],
    )
    assert ilp._highs_process_start_method() == "spawn"


def test_posix_supervisor_does_not_treat_missing_post_wait_pgid_as_gone(monkeypatch):
    class FakeProcess:
        pid = 123
        returncode = 0

        def wait(self, timeout=None):
            return None

        def poll(self):
            return self.returncode

    process = FakeProcess()
    calls = []

    monkeypatch.setattr(ilp.os, "name", "posix")

    def getpgid(pid):
        calls.append(("getpgid", pid))
        if len(calls) == 1:
            return 456
        raise ProcessLookupError(pid)

    monkeypatch.setattr(ilp.os, "getpgid", getpgid, raising=False)
    monkeypatch.setattr(
        ilp.os,
        "getsid",
        lambda pid: (_ for _ in ()).throw(ProcessLookupError(pid)),
        raising=False,
    )
    monkeypatch.setattr(ilp.os, "killpg", lambda pgid, sig: calls.append(("killpg", pgid, sig)), raising=False)

    result = supervise_process(lambda: process, deadline_seconds=1.0)

    assert result.process_gone is False
    assert ("killpg", 456, 0) not in calls


def test_posix_supervisor_uses_captured_process_identity(monkeypatch):
    class FakeProcess:
        pid = 123

        def __init__(self):
            self.returncode = None
            self.wait_calls = 0

        def wait(self, timeout=None):
            self.wait_calls += 1
            if self.wait_calls == 1:
                raise TimeoutError("deadline")

        def terminate(self):
            self.returncode = -15

        def kill(self):
            self.returncode = -9

        def poll(self):
            return self.returncode

    process = FakeProcess()
    calls = []
    monkeypatch.setattr(ilp.os, "name", "posix")

    def getpgid(pid):
        calls.append(("getpgid", pid))
        if len([call for call in calls if call[0] == "getpgid"]) == 1:
            return 456
        raise ProcessLookupError(pid)

    monkeypatch.setattr(ilp.os, "getpgid", getpgid, raising=False)
    monkeypatch.setattr(ilp.os, "getsid", lambda pid: 456, raising=False)

    def killpg(pgid, sig):
        calls.append(("killpg", pgid, sig))
        if sig == signal.SIGTERM:
            process.returncode = -15
        elif sig == 0:
            raise ProcessLookupError(pgid)

    monkeypatch.setattr(ilp.os, "killpg", killpg, raising=False)

    result = supervise_process(lambda: process, deadline_seconds=1.0)

    assert result.hard_timeout is True
    assert result.process_gone is True
    assert calls.count(("getpgid", 123)) == 1
    assert ("killpg", 456, signal.SIGTERM) in calls
    assert ("killpg", 456, 0) in calls


def test_seed_validation_rejects_tampered_protocol_derived_streams():
    import dataclasses

    protocol = load_runtime_protocol()
    cbc_protocol = dataclasses.replace(
        protocol,
        ilp={
            "backend": "cbc",
            "solver_time_limit_seconds": 1.0,
            "process_time_limit_seconds": 2.0,
            "threads": 1,
            "relative_gap": 0.0,
            "logical_solver_seed_policy": "sha256_episode_slot_v1",
        },
    )
    with __import__("pytest").raises(ValueError, match="approved checked-in protocol"):
        solver_config_from_protocol(
            cbc_protocol, episode_id="episode-a", seed_slot=2, repetition_index=4
        )


def test_v5_profile_validates_controls_and_rejects_drift():
    protocol = load_runtime_protocol("artifact/configs/runtime_protocol_v5.yaml")
    ilp._validate_protocol_solver_controls(protocol)
    bad_ilp = dict(protocol.ilp)
    bad_ilp["threads"] = 2
    bad_protocol = __import__("dataclasses").replace(protocol, ilp=bad_ilp)
    with __import__("pytest").raises(ValueError, match="approved checked-in protocol|threads"):
        ilp._validate_protocol_solver_controls(bad_protocol)


def test_posix_identity_and_group_probe_are_injectable(monkeypatch):
    class FakeProcess:
        pid = 4321
        returncode = 0

        def poll(self):
            return self.returncode

    monkeypatch.setattr(ilp.os, "name", "posix")
    process = FakeProcess()
    identity = ilp._capture_posix_process_identity(
        process, identity_probe=lambda pid: (pid, 7001, 8001)
    )
    assert identity == (4321, 7001, 8001)
    assert ilp._process_tree_gone(
        process,
        process_identity=identity,
        parent_reaped=True,
        group_probe=lambda pgid: (_ for _ in ()).throw(ProcessLookupError(pgid)),
    ) is True
    assert ilp._process_tree_gone(
        process, process_identity=None, parent_reaped=True,
    ) is False
