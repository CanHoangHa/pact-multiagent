"""Clean-room, deterministic DGLS solver for the PACT coordination contract."""

from __future__ import annotations

import hashlib
import json
import random
import time

from ....game import AgentId, Allocation, system_cost
from ...contracts import (
    CoordinationInstance,
    CoordinationResult,
    DecisionKind,
    DecisionRecord,
    RunBudget,
    TerminationReason,
)
from ...workload.demand import action_id_for_resources
from .config import DGLSConfig
from .factorization import static_factors


class DGLSSolver:
    def __init__(self, config: DGLSConfig | None = None) -> None:
        self.config = config or DGLSConfig()

    def run(self, instance: CoordinationInstance, budget: RunBudget) -> CoordinationResult:
        started = time.perf_counter()
        try:
            import numpy as np
        except ImportError:
            return CoordinationResult(
                final_allocation=instance.initial_allocation,
                decisions=0,
                termination=TerminationReason.UNAVAILABLE,
                diagnostics={
                    "method_config_hash": self.config.config_hash,
                    "algorithm": "dgls",
                    "decision_unit": "synchronous_rounds",
                    "unavailable_reason": "DGLS requires the optional baselines extra (numpy)",
                },
            )
        config = self.config
        static = static_factors(instance)
        rng = random.Random(budget.seed)
        agents = static.agents
        current = {
            agent: static.candidates[agent][rng.randrange(len(static.candidates[agent]))]
            for agent in agents
        }
        penalties = {
            key: np.zeros(edge.left_size * edge.right_size, dtype=np.float64)
            for key, edge in static.edges.items()
        }
        unary_penalties = {
            agent: np.zeros(len(static.candidates[agent]), dtype=np.float64)
            for agent in agents
        }
        ledger = {"candidate_evaluations": 0, "violation_checks": 0, "modifier_updates": 0}
        messages = {"value": 0, "gain": 0, "sync": 0}
        transcript: list[DecisionRecord] = []
        initial_allocation = Allocation(current)
        initial_cost = static.factorization.factorized_system_cost(initial_allocation)
        best_cost = initial_cost
        best_assignment = dict(current)
        best_round = 0
        rounds = min(config.max_rounds, budget.max_decisions)

        for round_index in range(1, rounds + 1):
            edge_count = len(static.edges)
            messages["value"] += 2 * edge_count
            messages["gain"] += 2 * edge_count
            state_before = dict(current)
            proposals: dict[AgentId, int] = {}
            gains: dict[AgentId, float] = {}
            for agent in agents:
                transcript.append(self._indexed(self._activation(agent, round_index, best_cost), transcript))
                values = self._all_local_effective_costs(
                    static, penalties, unary_penalties, current, agent
                )
                ledger["candidate_evaluations"] += len(values)
                chosen = min(range(len(values)), key=lambda index: (values[index], index))
                proposals[agent] = chosen
                old_index = _candidate_index(static, agent, current[agent])
                gains[agent] = max(0.0, values[old_index] - values[chosen])
                transcript.append(self._indexed(self._candidate(agent, static.candidates[agent][chosen], gains[agent], round_index), transcript))

            local_max = {
                agent: max((gains[agent],) + tuple(gains[neighbor] for neighbor in static.neighbors[agent]))
                for agent in agents
            }
            winners = {
                agent
                for agent in agents
                if gains[agent] > config.qlm_epsilon
                and gains[agent] >= local_max[agent] - config.qlm_epsilon
                and _wins_tie(agent, gains, static.neighbors[agent])
            }
            qlm_agents = {agent for agent in agents if local_max[agent] < config.qlm_epsilon}
            next_current = dict(current)
            for agent in sorted(winners):
                candidate = static.candidates[agent][proposals[agent]]
                if candidate != current[agent]:
                    next_current[agent] = candidate
                    transcript.append(self._indexed(self._commit(agent, candidate, gains[agent], round_index), transcript))
            selections = self._select_violations(static, state_before, qlm_agents, rng, ledger)
            self._update_modifiers(static, penalties, unary_penalties, state_before, selections, config, ledger)
            # Unary selections update local modifier state and do not send an
            # INCREMENT message.  Only binary selections represent a
            # point-to-point synchronization delivery.
            messages["sync"] += sum(left != right for left, right in selections)
            current = next_current
            current_cost = static.factorization.factorized_system_cost(Allocation(current))
            if current_cost < best_cost - 1e-12:
                best_cost = current_cost
                best_assignment = dict(current)
                best_round = round_index

        # The contract's committed trajectory must end at the reported allocation.
        # An anytime incumbent can predate the final search state, so emit an
        # explicit, auditable incumbent settlement rather than pretending that a
        # later guided move produced it.
        for agent in agents:
            bundle = best_assignment[agent]
            transcript.append(self._indexed(self._commit(agent, bundle, 0.0, rounds, phase="best_so_far"), transcript))

        final = Allocation(best_assignment)
        factorized_best_cost = static.factorization.factorized_system_cost(final)
        canonical_best_cost = system_cost(
            final, instance.graph, instance.delays, instance.game_config.gamma
        )
        if abs(factorized_best_cost - canonical_best_cost) > 1e-9:
            raise AssertionError(
                "DGLS factorized best cost disagrees with the canonical evaluator"
            )
        termination = TerminationReason.BUDGET_EXHAUSTED if budget.max_decisions < config.max_rounds else TerminationReason.COMPLETED
        trace_hash = _trace_hash(transcript)
        diagnostics = {
            "method_config_hash": config.config_hash,
            "algorithm": "dgls",
            "initial_cost": initial_cost,
            "final_cost": factorized_best_cost,
            "best_cost": best_cost,
            "canonical_best_cost": canonical_best_cost,
            "evaluator_consistency_status": "PASS",
            "best_round": best_round,
            "rounds": rounds,
            "rounds_executed": rounds,
            "termination_reason": "ROUND_LIMIT" if rounds == config.max_rounds else "BUDGET_EXHAUSTED",
            "candidate_evaluations": ledger["candidate_evaluations"],
            "logical_messages": messages["value"] + messages["gain"] + messages["sync"],
            "value_messages": messages["value"],
            "gain_messages": messages["gain"],
            "sync_messages": messages["sync"],
            "violation_checks": ledger["violation_checks"],
            "modifier_updates": ledger["modifier_updates"],
            "graph_edges": len(static.edges),
            "static_cache_key": static.cache_key,
            "trace_hash": trace_hash,
            "decision_unit": "synchronous_rounds",
            "message_accounting": config.message_accounting,
            "runtime_ms": (time.perf_counter() - started) * 1000.0,
        }
        return CoordinationResult(final, rounds, termination, diagnostics, tuple(transcript))

    @staticmethod
    def _all_local_effective_costs(static, penalties, unary_penalties, current, agent):
        """Evaluate all unilateral values without any joint candidate search.

        The vector operation is elementwise (not a reduction), and neighbors are
        folded in frozen order, preserving the scalar arithmetic order while
        avoiding a Python loop over every candidate/table cell.
        """

        import numpy as np

        values = np.asarray(static.unary[agent], dtype=np.float64) * (
            1.0 + unary_penalties[agent]
        )
        values = values.copy()
        for neighbor in static.neighbors[agent]:
            neighbor_index = _candidate_index(static, neighbor, current[neighbor])
            edge = static.edge(agent, neighbor)
            table = np.frombuffer(edge.table, dtype=np.float64).reshape(edge.left_size, edge.right_size)
            modifier = penalties[(edge.left, edge.right)].reshape(edge.left_size, edge.right_size)
            if edge.left == agent:
                values += table[:, neighbor_index] * (1.0 + modifier[:, neighbor_index])
            else:
                values += table[neighbor_index, :] * (1.0 + modifier[neighbor_index, :])
        return values.tolist()

    @staticmethod
    def _indexed(record, transcript):
        from dataclasses import replace
        return replace(record, index=len(transcript))

    @staticmethod
    def _activation(agent, round_index, best_cost):
        return DecisionRecord(0, DecisionKind.ACTIVATION, agent.value, detail={"algorithm": "dgls", "phase": "value", "round": round_index, "best_cost": best_cost})

    @staticmethod
    def _candidate(agent, bundle, gain, round_index):
        resources = tuple(resource.value for resource in bundle)
        return DecisionRecord(0, DecisionKind.CANDIDATE_SCORED, agent.value, action_id_for_resources(resources), resources, gain, detail={"algorithm": "dgls", "phase": "gain", "round": round_index, "gain": gain})

    @staticmethod
    def _commit(agent, bundle, gain, round_index, phase="commit"):
        resources = tuple(resource.value for resource in bundle)
        return DecisionRecord(0, DecisionKind.COMMITTED, agent.value, action_id_for_resources(resources), resources, gain, detail={"algorithm": "dgls", "phase": phase, "round": round_index, "gain": gain})

    @staticmethod
    def _local_effective_cost(static, penalties, unary_penalties, current, agent, candidate_index):
        value = static.unary[agent][candidate_index]
        modifier = unary_penalties[agent][candidate_index]
        value = value * (1.0 + modifier)
        for neighbor in static.neighbors[agent]:
            neighbor_index = _candidate_index(static, neighbor, current[neighbor])
            edge = static.edge(agent, neighbor)
            if edge.left == agent:
                offset = candidate_index * edge.right_size + neighbor_index
            else:
                offset = neighbor_index * edge.right_size + candidate_index
            base = edge.table[offset]
            value += base * (1.0 + penalties[(edge.left, edge.right)][offset])
        return value

    @staticmethod
    def _select_violations(static, current, qlm_agents, rng, ledger):
        selections: set[tuple[AgentId, AgentId]] = set()
        for agent in sorted(qlm_agents):
            ai = _candidate_index(static, agent, current[agent])
            for neighbor in static.neighbors[agent]:
                edge = static.edge(agent, neighbor)
                ni = _candidate_index(static, neighbor, current[neighbor])
                offset = ai * edge.right_size + ni if edge.left == agent else ni * edge.right_size + ai
                base = edge.table[offset]
                probability = 0.0 if edge.maximum <= edge.minimum else (base - edge.minimum) / (edge.maximum - edge.minimum)
                ledger["violation_checks"] += 1
                if rng.random() < probability:
                    selections.add((agent, neighbor))
            unary = static.unary[agent][ai]
            # Explicit unary support follows the public implementation extension.
            values = static.unary[agent]
            minimum, maximum = min(values), max(values)
            ledger["violation_checks"] += 1
            if maximum > minimum and rng.random() < (unary - minimum) / (maximum - minimum):
                selections.add((agent, agent))
        return selections

    @staticmethod
    def _update_modifiers(static, penalties, unary_penalties, current, selections, config, ledger):
        for key, values in penalties.items():
            _evaporate(values, config.evaporate)
            ledger["modifier_updates"] += len(values)
        for agent, values in unary_penalties.items():
            _evaporate(values, config.evaporate)
            ledger["modifier_updates"] += len(values)
        for edge_key, edge in static.edges.items():
            left, right = edge_key
            left_selected = (left, right) in selections
            right_selected = (right, left) in selections
            left_index = _candidate_index(static, left, current[left])
            right_index = _candidate_index(static, right, current[right])
            values = penalties[edge_key]
            if config.scope == "cell":
                if left_selected or right_selected:
                    values[left_index * edge.right_size + right_index] += 1.0
            elif config.scope == "table":
                if left_selected or right_selected:
                    for index in range(len(values)):
                        values[index] += 1.0
            elif config.scope == "row":
                if left_selected:
                    for column in range(edge.right_size):
                        values[left_index * edge.right_size + column] += 1.0
                if right_selected:
                    for row in range(edge.left_size):
                        values[row * edge.right_size + right_index] += 1.0
                if left_selected and right_selected:
                    values[left_index * edge.right_size + right_index] -= 1.0
            else:  # column: the frozen production scope
                if left_selected:
                    for row in range(edge.left_size):
                        values[row * edge.right_size + right_index] += 1.0
                if right_selected:
                    for column in range(edge.right_size):
                        values[left_index * edge.right_size + column] += 1.0
                if left_selected and right_selected:
                    values[left_index * edge.right_size + right_index] -= 1.0
        for agent, _ in selections:
            if agent == _:
                index = _candidate_index(static, agent, current[agent])
                if config.scope in {"cell", "row"}:
                    unary_penalties[agent][index] += 1.0
                else:
                    for value_index in range(len(unary_penalties[agent])):
                        unary_penalties[agent][value_index] += 1.0
        ledger["modifier_updates"] += sum(1 for _ in selections)


def _candidate_index(static, agent, bundle):
    return static.candidate_indices[agent][bundle]


def _evaporate(values, factor):
    """Apply exact float64 evaporation to NumPy or array-backed test stores."""

    try:
        values *= factor
    except TypeError:
        for index in range(len(values)):
            values[index] *= factor


def _wins_tie(agent, gains, neighbors):
    return all(gains[agent] > gains[other] + 1e-12 or (abs(gains[agent] - gains[other]) <= 1e-12 and agent < other) for other in neighbors)


def _trace_hash(transcript):
    payload = [(record.kind.value, record.task_id, record.action_id, record.cost, sorted(record.detail.items())) for record in transcript]
    return hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
