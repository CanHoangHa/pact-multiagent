"""Exact optimum for small instances, with its status, bound, gap and runtime.

``docs/PLAN.md`` section 6.2 comparator 5 and milestone M8.  Two rules the plan states
and this module enforces in code:

* **a bare float is not a solver output.**  Every run reports a status, and an objective
  value is only ever paired with the status that says what it means.  A timeout's
  incumbent is not an optimum and must never be summarized as one downstream;
* **the objective is the system cost of PLAN 3.2**, including the ``2 gamma`` pair
  convention.  A factor-of-two drift between the ILP and the evaluator would make the
  optimality gap meaningless, so the objective is assembled from the same quantities the
  evaluator recomputes and is checked against exhaustive enumeration in the tests.

The model is an assignment formulation: one binary per (task, candidate), one selection
constraint per task, congestion linearized per resource by counting occupancy levels,
and conflict linearized per co-placed task pair and workspace.  Worker choices do not
affect interaction cost under the frozen lift, so expanding the same workspace pair over
all worker pairs would create millions of duplicate binary variables at N=32.
"""

from __future__ import annotations

import math
import time
from collections.abc import Sequence
from dataclasses import dataclass
from itertools import combinations
from typing import Any

from ...game import AgentId, Allocation, Bundle, system_cost
from ..contracts import (
    CoordinationInstance,
    CoordinationResult,
    RunBudget,
    TerminationReason,
)
from ..workload.demand import (
    is_repo_resource,
    is_worker_resource,
    parse_repo_resource,
    parse_worker_resource,
)

#: Solver statuses this artifact recognizes.  Anything else is an error, not a result.
SOLVER_STATUSES = ("optimal", "timed_out", "infeasible", "unavailable")


class SolverUnavailable(RuntimeError):
    """Raised when no MILP backend is installed and no fallback is permitted."""


@dataclass(frozen=True)
class SolverReport:
    """What a solver run is allowed to claim."""

    status: str
    objective: float | None
    best_bound: float | None
    runtime_seconds: float
    backend: str

    def __post_init__(self) -> None:
        if self.status not in SOLVER_STATUSES:
            raise ValueError(
                f"{self.status!r} is not a recognized solver status {SOLVER_STATUSES}"
            )
        if self.status == "optimal" and self.objective is None:
            raise ValueError("an optimal status must carry its objective value")

    @property
    def gap(self) -> float | None:
        """Relative gap, or ``None`` when one of the two sides does not exist."""

        if self.objective is None or self.best_bound is None:
            return None
        if self.objective == 0:
            return 0.0 if self.best_bound == 0 else None
        return abs(self.objective - self.best_bound) / abs(self.objective)

    def diagnostics(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "solver_status": self.status,
            "solver_backend": self.backend,
            "solver_runtime_seconds": self.runtime_seconds,
            # Present only when meaningful: a missing key is an honest absence, an
            # imputed zero is a false claim.
            "solver_is_exact": self.status == "optimal",
            # When the status is not `optimal`, the allocation carried alongside it is
            # NOT an optimum, and this flag is what stops a downstream table saying it
            # is.  The episode row copies it verbatim.
            "solver_allocation_is_reportable": self.status in {"optimal", "timed_out"},
        }
        if self.objective is not None:
            payload["solver_objective"] = self.objective
        if self.best_bound is not None:
            payload["solver_best_bound"] = self.best_bound
        gap = self.gap
        if gap is not None:
            payload["solver_gap"] = gap
        return payload


def enumerate_optimum(
    instance: CoordinationInstance, limit: int = 20_000
) -> tuple[Allocation, float] | None:
    """Exhaustive optimum over the joint action space, or ``None`` when too large.

    This is the reference the MILP is tested against, and the fallback backend for tiny
    instances when no solver is installed.  It evaluates ``system_cost`` directly, so it
    cannot disagree with the evaluator about the cost model.
    """

    agents = instance.initial_allocation.agents
    sizes = [len(instance.candidates[agent]) for agent in agents]
    total = math.prod(sizes) if sizes else 0
    if total == 0 or total > limit:
        return None

    best: tuple[Allocation, float] | None = None
    choice = [0] * len(agents)
    while True:
        bundles = {
            agent: instance.candidates[agent].bundles[choice[position]]
            for position, agent in enumerate(agents)
        }
        allocation = Allocation(bundles)
        cost = system_cost(
            allocation,
            instance.graph,
            instance.delays,
            instance.game_config.gamma,
        )
        if best is None or cost < best[1] - 1e-12:
            best = (allocation, cost)

        position = len(agents) - 1
        while position >= 0:
            choice[position] += 1
            if choice[position] < sizes[position]:
                break
            choice[position] = 0
            position -= 1
        if position < 0:
            break
    return best


class IlpMethod:
    """Exact reference allocator.  Not a competing scheduler: the PoA denominator."""

    def __init__(
        self,
        *,
        timeout_seconds: float = 300.0,
        enumeration_limit: int = 20_000,
        allow_enumeration_fallback: bool = True,
    ) -> None:
        self.timeout_seconds = float(timeout_seconds)
        self.enumeration_limit = int(enumeration_limit)
        self.allow_enumeration_fallback = bool(allow_enumeration_fallback)

    @property
    def name(self) -> str:
        return "ilp"

    def run(
        self, instance: CoordinationInstance, budget: RunBudget
    ) -> CoordinationResult:
        started = time.perf_counter()
        solved = self._solve_with_pulp(instance)
        if solved is None:
            solved = self._solve_by_enumeration(instance, started)

        allocation, report = solved
        termination = {
            "optimal": TerminationReason.COMPLETED,
            "timed_out": TerminationReason.TIMED_OUT,
            "infeasible": TerminationReason.UNAVAILABLE,
            "unavailable": TerminationReason.UNAVAILABLE,
        }[report.status]
        return CoordinationResult(
            final_allocation=allocation,
            decisions=len(instance.initial_allocation.agents),
            termination=termination,
            diagnostics=report.diagnostics(),
        )

    # -- backends --------------------------------------------------------------

    def _solve_by_enumeration(
        self, instance: CoordinationInstance, started: float
    ) -> tuple[Allocation, SolverReport]:
        if not self.allow_enumeration_fallback:
            raise SolverUnavailable(
                "no MILP backend is installed and the enumeration fallback is disabled; "
                "install the `solver` extra before running the ILP arm"
            )
        found = enumerate_optimum(instance, self.enumeration_limit)
        runtime = time.perf_counter() - started
        if found is None:
            # Too large to enumerate and no solver present.  Report the frozen starting
            # allocation with an explicit `unavailable` status: no objective claim, no
            # bound, nothing a downstream table could mistake for an optimum.
            return (
                instance.initial_allocation,
                SolverReport(
                    status="unavailable",
                    objective=None,
                    best_bound=None,
                    runtime_seconds=runtime,
                    backend="none",
                ),
            )
        allocation, cost = found
        return (
            allocation,
            SolverReport(
                status="optimal",
                objective=cost,
                best_bound=cost,
                runtime_seconds=runtime,
                backend="enumeration",
            ),
        )

    def _solve_with_pulp(
        self, instance: CoordinationInstance
    ) -> tuple[Allocation, SolverReport] | None:
        try:
            import pulp
        except ImportError:
            return None

        started = time.perf_counter()
        agents = instance.initial_allocation.agents
        problem = pulp.LpProblem("pact_allocation", pulp.LpMinimize)

        # Worker assignment is separable from workspace assignment: workers have no
        # interaction edges, every task can use every worker, and every worker shares
        # the same non-negative affine delay class. A balanced worker allocation is
        # therefore globally optimal independently of workspace choices. Fixing one
        # deterministic balanced allocation removes factorial worker symmetry without
        # changing the optimum.
        selectable_positions = _balanced_worker_positions(instance)

        select = {
            (agent, position): pulp.LpVariable(
                f"x_{agent.value}_{position}", cat="Binary"
            )
            for agent in agents
            for position in selectable_positions[agent]
        }
        for agent in agents:
            problem += (
                pulp.lpSum(
                    select[(agent, position)]
                    for position in selectable_positions[agent]
                )
                == 1
            )

        objective = []

        # Congestion: one indicator per (resource, level), with d_hat the marginal
        # per-use cost of the level.  Sum over levels reproduces n_r * d_r(n_r).
        resources = sorted(
            {
                resource.value
                for agent in agents
                for position in selectable_positions[agent]
                for resource in instance.candidates[agent].bundles[position]
            }
        )
        holders = {
            value: [
                (agent, position)
                for agent in agents
                for position in selectable_positions[agent]
                if any(
                    resource.value == value
                    for resource in instance.candidates[agent].bundles[position]
                )
            ]
            for value in resources
        }
        for value, keys in holders.items():
            from ...game import ResourceId

            resource = ResourceId(value)
            levels = len(keys)
            level_vars = [
                pulp.LpVariable(f"y_{value}_{level}", cat="Binary")
                for level in range(1, levels + 1)
            ]
            problem += pulp.lpSum(level_vars) == pulp.lpSum(
                select[key] for key in keys
            )
            for earlier, later in zip(level_vars, level_vars[1:]):
                problem += later <= earlier
            for level, variable in enumerate(level_vars, start=1):
                marginal = level * instance.delays.delay(resource, level) - (
                    level - 1
                ) * instance.delays.delay(resource, level - 1)
                objective.append(marginal * variable)

        # Conflict: one indicator per co-selected task pair and workspace, at the
        # 2*gamma system rate. Under the frozen lift, workers have zero h-weight and
        # repository interactions depend only on workspace equality. Collapsing all
        # worker-pair duplicates is therefore exact, not a relaxation.
        gamma = instance.game_config.gamma
        workspace_positions = {
            agent: _positions_by_workspace(
                instance.candidates[agent].bundles,
                selectable_positions[agent],
            )
            for agent in agents
        }
        for left, right in combinations(agents, 2):
            weight = instance.task_interactions.get(
                (left, right), instance.task_interactions.get((right, left), 0.0)
            )
            if weight <= 0:
                continue
            shared_workspaces = sorted(
                set(workspace_positions[left]) & set(workspace_positions[right])
            )
            for workspace in shared_workspaces:
                left_selected = pulp.lpSum(
                    select[(left, position)]
                    for position in workspace_positions[left][workspace]
                )
                right_selected = pulp.lpSum(
                    select[(right, position)]
                    for position in workspace_positions[right][workspace]
                )
                together = pulp.LpVariable(
                    f"z_{left.value}_{right.value}_w{workspace}", cat="Binary"
                )
                problem += together >= left_selected + right_selected - 1
                objective.append(2.0 * gamma * weight * together)

        problem += pulp.lpSum(objective)
        solver = pulp.PULP_CBC_CMD(msg=False, timeLimit=self.timeout_seconds)
        problem.solve(solver)
        runtime = time.perf_counter() - started
        status = pulp.LpStatus[problem.status]

        if status == "Infeasible":
            return (
                instance.initial_allocation,
                SolverReport(
                    status="infeasible",
                    objective=None,
                    best_bound=None,
                    runtime_seconds=runtime,
                    backend="cbc",
                ),
            )

        chosen = {}
        for agent in agents:
            position = next(
                (
                    index
                    for index in selectable_positions[agent]
                    if select[(agent, index)].value()
                    and select[(agent, index)].value() > 0.5
                ),
                None,
            )
            if position is None:
                return (
                    instance.initial_allocation,
                    SolverReport(
                        status="timed_out",
                        objective=None,
                        best_bound=None,
                        runtime_seconds=runtime,
                        backend="cbc",
                    ),
                )
            chosen[agent] = instance.candidates[agent].bundles[position]

        allocation = Allocation(chosen)
        # Score the incumbent with the common cost function rather than trusting the
        # solver's own objective readout.
        cost = system_cost(
            allocation, instance.graph, instance.delays, instance.game_config.gamma
        )
        return (
            allocation,
            SolverReport(
                status="optimal" if status == "Optimal" else "timed_out",
                objective=cost,
                best_bound=cost if status == "Optimal" else None,
                runtime_seconds=runtime,
                backend="cbc",
            ),
        )


def _positions_by_workspace(
    bundles: Sequence[Bundle], positions: Sequence[int] | None = None
) -> dict[int, list[int]]:
    """Group candidate indices by their single repository workspace."""

    grouped: dict[int, list[int]] = {}
    for position in range(len(bundles)) if positions is None else positions:
        bundle = bundles[position]
        workspaces = {
            parse_repo_resource(resource.value)[1]
            for resource in bundle
            if is_repo_resource(resource.value)
        }
        if len(workspaces) != 1:
            raise ValueError(
                "every ILP candidate must place all repository resources in exactly "
                "one workspace"
            )
        workspace = next(iter(workspaces))
        grouped.setdefault(workspace, []).append(position)
    return grouped


def _worker_of(bundle: Bundle) -> int:
    workers = {
        parse_worker_resource(resource.value)
        for resource in bundle
        if is_worker_resource(resource.value)
    }
    if len(workers) != 1:
        raise ValueError(
            "every ILP candidate must contain exactly one validation worker"
        )
    return next(iter(workers))


def _balanced_worker_positions(
    instance: CoordinationInstance,
) -> dict[AgentId, tuple[int, ...]]:
    """Keep all workspaces but fix one balanced worker choice per task."""

    agents = tuple(sorted(instance.initial_allocation.agents, key=lambda item: item.value))
    first = agents[0]
    worker_ids = sorted({_worker_of(bundle) for bundle in instance.candidates[first]})
    if not worker_ids:
        raise ValueError("ILP candidates expose no validation workers")

    selected: dict[AgentId, tuple[int, ...]] = {}
    expected_workspaces: set[int] | None = None
    for agent_index, agent in enumerate(agents):
        bundles = instance.candidates[agent].bundles
        available_workers = {_worker_of(bundle) for bundle in bundles}
        if available_workers != set(worker_ids):
            raise ValueError("every task must expose the same validation-worker set")
        assigned_worker = worker_ids[agent_index % len(worker_ids)]
        positions = tuple(
            position
            for position, bundle in enumerate(bundles)
            if _worker_of(bundle) == assigned_worker
        )
        by_workspace = _positions_by_workspace(bundles, positions)
        if any(len(values) != 1 for values in by_workspace.values()):
            raise ValueError(
                "candidate topology must contain one placement per workspace/worker pair"
            )
        if expected_workspaces is None:
            expected_workspaces = set(by_workspace)
        elif set(by_workspace) != expected_workspaces:
            raise ValueError("every task must expose the same workspace set")
        selected[agent] = positions
    return selected
