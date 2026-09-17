"""Isolated HiGHS worker used by the project-owned process supervisor."""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path


def _status_name(model) -> str:
    status = model.getModelStatus()
    return getattr(status, "name", str(status)).removeprefix("k")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", type=Path, required=True)
    parser.add_argument("--result", type=Path, required=True)
    parser.add_argument("--solver-time-limit", type=float, required=True)
    parser.add_argument("--threads", type=int, required=True)
    parser.add_argument("--relative-gap", type=float, required=True)
    parser.add_argument("--seed", type=int, required=True)
    args = parser.parse_args(argv)

    import pulp

    variables, problem = pulp.LpProblem.fromJson(str(args.model))
    seed = args.seed % 2_147_483_647 or 1
    solver = pulp.HiGHS(
        msg=False,
        mip=True,
        gapRel=args.relative_gap,
        threads=args.threads,
        timeLimit=args.solver_time_limit,
        random_seed=seed,
    )
    problem.solve(solver)
    status_name = _status_name(problem.solverModel)
    timeout_statuses = {
        "TimeLimit", "IterationLimit", "Interrupt", "ObjectiveBound", "ObjectiveTarget"
    }
    raw_status = {
        "Optimal": "Optimal",
        "Infeasible": "Infeasible",
        "Unbounded": "Unbounded",
        "UnboundedOrInfeasible": "Infeasible",
    }.get(status_name, "TimeLimit" if status_name in timeout_statuses else status_name)

    values = {
        name: float(variable.varValue)
        for name, variable in variables.items()
        if variable.varValue is not None and math.isfinite(float(variable.varValue))
    }
    has_incumbent = bool(values) and all(
        variable.varValue is not None for variable in variables.values()
    )
    optimal = status_name == "Optimal" and has_incumbent
    solution_status = 1 if optimal else 2 if has_incumbent else 0
    lp_status_code = (
        pulp.LpStatusOptimal if optimal else
        pulp.LpStatusInfeasible if raw_status == "Infeasible" else
        pulp.LpStatusUnbounded if raw_status == "Unbounded" else
        pulp.LpStatusNotSolved
    )
    bound = None
    try:
        measured = float(problem.solverModel.getInfo().mip_dual_bound)
        if math.isfinite(measured):
            bound = measured
    except (AttributeError, TypeError, ValueError):
        pass
    payload = {
        "schema": "pact.highs-worker-result/v1",
        "lp_status": pulp.LpStatus.get(lp_status_code, "Undefined"),
        "lp_status_code": lp_status_code,
        "raw_status": raw_status,
        "solution_status": solution_status,
        "solution_verified": has_incumbent,
        "optimality_proven": optimal,
        "best_bound": bound,
        "values": values,
    }
    args.result.write_text(
        json.dumps(payload, sort_keys=True, separators=(",", ":")) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
