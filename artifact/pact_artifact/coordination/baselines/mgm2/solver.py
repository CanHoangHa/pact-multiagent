"""Reference-path synchronous MGM-2 implementation."""

from __future__ import annotations

import random
import time
from dataclasses import dataclass
from dataclasses import replace

# The vector reducer is intentionally disabled: complete-cycle differential
# traces still expose floating-point tie divergences on registered pilot cases.
_np = None

from ....game import AgentId, Allocation, Bundle, occupancy, private_cost
from ...contracts import (
    CoordinationInstance,
    CoordinationResult,
    DecisionKind,
    DecisionRecord,
    RunBudget,
    TerminationReason,
)
from ...workload.demand import action_id_for_resources
from ..common import EvaluationLedger, evaluate
from .config import MGM2Config
from .factorization import PairwiseFactorization


@dataclass(frozen=True)
class _Group:
    participants: frozenset[AgentId]
    gain: float
    kind: str
    moves: tuple[tuple[AgentId, Bundle], ...]


@dataclass(frozen=True)
class _OfferMove:
    """One coordinated alternative carried by an MGM-2 offer."""

    offerer_value: Bundle
    receiver_value: Bundle
    offerer_gain: float
    joint_gain: float | None = None


@dataclass(frozen=True)
class _Offer:
    """An in-process representation of the logical offer message.

    The payload is deliberately more than a ``pair with me`` flag: it contains
    the coordinated alternatives that passed the offerer's local-improvement
    test and the corresponding local gains.  The receiver evaluates those
    alternatives by joint gain before accepting an offer.
    """

    offerer: AgentId
    receiver: AgentId
    moves: tuple[_OfferMove, ...]


class MGM2Solver:
    """In-process logical-message port of the five-cycle MGM-2 protocol.

    The implementation follows the published value/offer/accept-gain-confirm
    sequence.  It is synchronous and deterministic for a supplied ``random.Random``
    stream; no sockets or asynchronous runtime are involved.
    """

    def __init__(self, config: MGM2Config | None = None) -> None:
        self.config = config or MGM2Config()

    def run(
        self, instance: CoordinationInstance, budget: RunBudget
    ) -> CoordinationResult:
        started = time.perf_counter()
        rng = random.Random(budget.seed)
        factor = PairwiseFactorization(instance)
        current = dict(instance.initial_allocation.items())
        ledger = EvaluationLedger()
        records: list[DecisionRecord] = []
        current_allocation = Allocation(current)
        initial_cost = evaluate(instance, current_allocation, ledger)
        best_cost = initial_cost
        cycles = 0
        no_change = 0
        offers = accepted_pairs = unilateral_commits = bilateral_commits = 0
        offer_payload_units = 0
        message_counts = {
            "value": 0,
            "offer": 0,
            "accept_reject": 0,
            "gain": 0,
            "confirm_deconfirm": 0,
        }
        termination = TerminationReason.COMPLETED

        # MGM-2's natural budget is synchronous cycles.  Candidate/joint
        # evaluations are retained as an effort diagnostic; truncating a pair
        # enumeration halfway through would change the protocol semantics.  The
        # common decision field therefore reports completed cycles for this
        # baseline (and is explicitly labelled in diagnostics).
        cycle_limit = min(self.config.max_cycles, budget.max_decisions)
        if cycle_limit == 0:
            termination = TerminationReason.BUDGET_EXHAUSTED
        while cycles < cycle_limit:
            cycles += 1
            cycle = cycles
            agents = tuple(sorted(current))
            neighbors = {agent: factor.neighbors(agent) for agent in agents}
            edge_count = sum(len(value) for value in neighbors.values()) // 2
            message_counts["value"] += 2 * edge_count

            for agent in agents:
                records.append(
                    DecisionRecord(
                        index=len(records),
                        kind=DecisionKind.ACTIVATION,
                        task_id=agent.value,
                        detail={
                            "algorithm": "mgm2",
                            "phase": "value_broadcast",
                            "cycle": cycle,
                            "best_cost": best_cost,
                            "objective_evaluations": ledger.objective_evaluations,
                            "candidate_evaluations": ledger.candidate_evaluations,
                            "elapsed_ms": (time.perf_counter() - started) * 1000.0,
                        },
                    )
                )

            offerers = {
                agent for agent in agents if rng.random() < self.config.offer_probability
            }
            allocation = Allocation(current)
            loads = occupancy(allocation)
            unilateral_cache: dict[tuple[AgentId, Bundle], float] = {}
            unilateral_values: dict[AgentId, list[float | None]] = {}

            def cached_unilateral(agent: AgentId, candidate: Bundle) -> float:
                key = (agent, candidate)
                if key not in unilateral_cache:
                    ledger.record_unilateral_candidate()
                    unilateral_cache[key] = factor.unilateral_gain(
                        allocation, agent, candidate
                    )
                return unilateral_cache[key]

            def ensure_unilateral(
                agent: AgentId, candidates: tuple[Bundle, ...]
            ) -> list[float | None]:
                values = unilateral_values.setdefault(
                    agent, [None] * len(instance.candidates[agent])
                )
                for candidate in candidates:
                    index = factor.candidate_index(agent, candidate)
                    if values[index] is None:
                        values[index] = cached_unilateral(agent, candidate)
                return values

            offers_for: dict[AgentId, list[_Offer]] = {}
            for offerer in sorted(offerers):
                choices = tuple(neighbor for neighbor in neighbors[offerer] if neighbor not in offerers)
                if not choices:
                    continue
                receiver = choices[rng.randrange(len(choices))]
                payload: list[_OfferMove] = []
                local_gains = {
                    left: self._local_gain(instance, allocation, offerer, left)
                    for left in instance.candidates[offerer]
                }
                for left in instance.candidates[offerer]:
                    for right in instance.candidates[receiver]:
                        # The offerer must have a local incentive to propose the
                        # coordinated change.  The receiver will later compare
                        # the resulting alternatives by joint gain.
                        local_gain = local_gains[left]
                        if local_gain <= self.config.tie_tolerance:
                            continue
                        payload.append(
                            _OfferMove(left, right, local_gain)
                        )
                if payload:
                    offers_for.setdefault(receiver, []).append(
                        _Offer(offerer, receiver, tuple(payload))
                    )
                    offers += 1
                    # One unit is one explicit (offerer value, receiver value)
                    # alternative in an offer payload.  This is deliberately
                    # separate from logical message count and is not a byte
                    # serialization estimate.
                    offer_payload_units += len(payload)
                    message_counts["offer"] += 1

            # A receiver compares the achievable positive joint gains of every
            # incoming offer.  IDs are used only after gain equality, never as a
            # proxy for gain.
            pair_groups: list[_Group] = []
            for receiver, incoming in sorted(offers_for.items()):
                chosen: tuple[_Offer, _OfferMove] | None = None
                evaluated_by_offerer: dict[AgentId, _OfferMove] = {}
                for offer in incoming:
                    if _np is None:
                        evaluated_moves = tuple(
                            replace(
                                move,
                                # Keep the production/reference path on the
                                # canonical factor sum.  The algebraically
                                # equivalent cached-unilateral reducer is
                                # useful as an offline optimization oracle,
                                # but its different floating-point reduction
                                # order can change exact MGM-2 tie outcomes.
                                joint_gain=factor.joint_gain(
                                    allocation,
                                    offer.offerer,
                                    move.offerer_value,
                                    receiver,
                                    move.receiver_value,
                                ),
                            )
                            for move in offer.moves
                        )
                        ledger.record_joint_candidate(len(evaluated_moves))
                        evaluated_offer = replace(offer, moves=evaluated_moves)
                        best_move = max(
                            evaluated_moves,
                            key=lambda move: (
                                move.joint_gain or 0.0,
                                move.offerer_value.sort_key,
                                move.receiver_value.sort_key,
                            ),
                        )
                        evaluated_by_offerer[offer.offerer] = best_move
                        if best_move.joint_gain <= self.config.tie_tolerance:
                            continue
                        if chosen is None or self._offer_is_better(
                            evaluated_offer, best_move, chosen[0], chosen[1]
                        ):
                            chosen = (evaluated_offer, best_move)
                        continue
                    pair_table, left_size, right_size = factor.pair_table(
                        offer.offerer, receiver
                    )
                    first_task = offer.offerer < receiver
                    old_offerer_index = factor.candidate_index(
                        offer.offerer, allocation.bundle_of(offer.offerer)
                    )
                    old_receiver_index = factor.candidate_index(
                        receiver, allocation.bundle_of(receiver)
                    )
                    if first_task:
                        direct_old_index = old_offerer_index * right_size + old_receiver_index
                    else:
                        direct_old_index = old_receiver_index * right_size + old_offerer_index
                    direct_old = pair_table[direct_old_index]
                    ordered_offerer = tuple(
                        dict.fromkeys(move.offerer_value for move in offer.moves)
                    )
                    ordered_receiver = tuple(
                        dict.fromkeys(move.receiver_value for move in offer.moves)
                    )
                    offerer_gains = ensure_unilateral(offer.offerer, ordered_offerer)
                    receiver_gains = ensure_unilateral(receiver, ordered_receiver)
                    move_by_index = {
                        (
                            factor.candidate_index(offer.offerer, move.offerer_value),
                            factor.candidate_index(receiver, move.receiver_value),
                        ): move
                        for move in offer.moves
                    }
                    if (
                        _np is not None
                        and len(instance.candidates) >= 32
                        and len(offer.moves) >= 64
                    ):
                        # The matrix is an exact view of the same pair factors
                        # used by the scalar oracle. Candidate order is frozen,
                        # so reversing both axes makes argmax choose the same
                        # last-in-order value on exact ties as Python max.
                        matrix = _np.asarray(pair_table).reshape((left_size, right_size))
                        if first_task:
                            row_indices = [
                                factor.candidate_index(offer.offerer, value)
                                for value in ordered_offerer
                            ]
                            col_indices = [
                                factor.candidate_index(receiver, value)
                                for value in ordered_receiver
                            ]
                            row_gains = _np.asarray(
                                [offerer_gains[index] for index in row_indices],
                                dtype=float,
                            )
                            col_gains = _np.asarray(
                                [receiver_gains[index] for index in col_indices],
                                dtype=float,
                            )
                        else:
                            row_indices = [
                                factor.candidate_index(receiver, value)
                                for value in ordered_receiver
                            ]
                            col_indices = [
                                factor.candidate_index(offer.offerer, value)
                                for value in ordered_offerer
                            ]
                            row_gains = _np.asarray(
                                [receiver_gains[index] for index in row_indices],
                                dtype=float,
                            )
                            col_gains = _np.asarray(
                                [offerer_gains[index] for index in col_indices],
                                dtype=float,
                            )
                        selected_factors = matrix[_np.ix_(row_indices, col_indices)]
                        row_old = matrix[
                            _np.asarray(row_indices),
                            old_offerer_index if first_task else old_receiver_index,
                        ]
                        col_old = matrix[
                            old_receiver_index if first_task else old_offerer_index,
                            _np.asarray(col_indices),
                        ]
                        gains = (
                            row_gains[:, None]
                            + col_gains[None, :]
                            - direct_old
                            + row_old[:, None]
                            + col_old[None, :]
                            - selected_factors
                        )
                        reverse_index = int(_np.argmax(gains[::-1, ::-1]))
                        row_position, col_position = divmod(
                            gains.size - 1 - reverse_index, gains.shape[1]
                        )
                        selected_key = (
                            (
                                row_indices[row_position],
                                col_indices[col_position],
                            )
                            if first_task
                            else (
                                col_indices[col_position],
                                row_indices[row_position],
                            )
                        )
                        # BLAS/array reduction order can perturb an exact tie
                        # by a few ulps. Re-evaluate only near-maximal entries
                        # with the scalar expression and apply the reference
                        # sort-key ordering.
                        near_max = _np.argwhere(gains >= float(gains.max()) - 1e-6)
                        if len(near_max) <= 256:
                            exact_best: tuple[float, tuple[str, ...], tuple[str, ...], tuple[int, int]] | None = None
                            for near_row, near_col in near_max:
                                near_row = int(near_row)
                                near_col = int(near_col)
                                near_key = (
                                    (
                                        row_indices[near_row],
                                        col_indices[near_col],
                                    )
                                    if first_task
                                    else (
                                        col_indices[near_col],
                                        row_indices[near_row],
                                    )
                                )
                                near_gain = (
                                    offerer_gains[near_key[0]]
                                    + receiver_gains[near_key[1]]
                                    - direct_old
                                    + pair_table[
                                        (
                                            near_key[0] * right_size + old_receiver_index
                                            if first_task
                                            else old_receiver_index * right_size + near_key[0]
                                        )
                                    ]
                                    + pair_table[
                                        (
                                            old_offerer_index * right_size + near_key[1]
                                            if first_task
                                            else near_key[1] * right_size + old_offerer_index
                                        )
                                    ]
                                    - pair_table[
                                        (
                                            near_key[0] * right_size + near_key[1]
                                            if first_task
                                            else near_key[1] * right_size + near_key[0]
                                        )
                                    ]
                                )
                                near_move = move_by_index[near_key]
                                exact_key = (
                                    near_gain,
                                    near_move.offerer_value.sort_key,
                                    near_move.receiver_value.sort_key,
                                    near_key,
                                )
                                if exact_best is None or exact_key > exact_best:
                                    exact_best = exact_key
                            if exact_best is not None:
                                selected_key = exact_best[3]
                        elif float(
                            _np.ptp(gains[near_max[:, 0], near_max[:, 1]])
                        ) <= 1e-6:
                            # Large flat plateaus are common for symmetric
                            # validation-worker alternatives. The reference
                            # max chooses the largest frozen sort key.
                            selected_key = max(
                                (
                                    (
                                        row_indices[int(row)],
                                        col_indices[int(col)],
                                    )
                                    if first_task
                                    else (
                                        col_indices[int(col)],
                                        row_indices[int(row)],
                                    )
                                )
                                for row, col in near_max
                            )
                        selected = move_by_index[selected_key]
                        selected_gain = (
                            offerer_gains[selected_key[0]]
                            + receiver_gains[selected_key[1]]
                            - direct_old
                            + pair_table[
                                (
                                    selected_key[0] * right_size + old_receiver_index
                                    if first_task
                                    else old_receiver_index * right_size + selected_key[0]
                                )
                            ]
                            + pair_table[
                                (
                                    old_offerer_index * right_size + selected_key[1]
                                    if first_task
                                    else selected_key[1] * right_size + old_offerer_index
                                )
                            ]
                            - pair_table[
                                (
                                    selected_key[0] * right_size + selected_key[1]
                                    if first_task
                                    else selected_key[1] * right_size + selected_key[0]
                                )
                            ]
                        )
                        best_move = replace(selected, joint_gain=selected_gain)
                        best_key = (
                            selected_gain,
                            selected.offerer_value.sort_key,
                            selected.receiver_value.sort_key,
                        )
                        ledger.record_joint_candidate(len(offer.moves))
                    else:
                        best_move = None
                        best_key = None
                        for move in offer.moves:
                            offerer_index = factor.candidate_index(
                                offer.offerer, move.offerer_value
                            )
                            receiver_index = factor.candidate_index(
                                receiver, move.receiver_value
                            )
                            joint_gain = factor.joint_gain(
                                allocation,
                                offer.offerer,
                                move.offerer_value,
                                receiver,
                                move.receiver_value,
                            )
                            ledger.record_joint_candidate()
                            evaluated = replace(move, joint_gain=joint_gain)
                            key = (
                                joint_gain,
                                move.offerer_value.sort_key,
                                move.receiver_value.sort_key,
                            )
                            if best_move is None or key > best_key:
                                best_move, best_key = evaluated, key
                    assert best_move is not None
                    evaluated_by_offerer[offer.offerer] = best_move
                    evaluated_offer = replace(offer, moves=(best_move,))
                    if best_move.joint_gain <= self.config.tie_tolerance:
                        continue
                    if chosen is None or self._offer_is_better(
                        evaluated_offer, best_move, chosen[0], chosen[1]
                    ):
                        chosen = (evaluated_offer, best_move)
                message_counts["accept_reject"] += len(incoming)
                for offer in incoming:
                    if chosen is not None and offer.offerer == chosen[0].offerer:
                        continue
                    # Keep logical rejection observable even though messages are
                    # simulated in-process.  This is not a commit event.
                    representative = evaluated_by_offerer[offer.offerer]
                    records.append(
                        DecisionRecord(
                            index=len(records),
                            kind=DecisionKind.REJECTED,
                            task_id=offer.offerer.value,
                            action_id=_action_id(representative.offerer_value),
                            resources=tuple(resource.value for resource in representative.offerer_value),
                            cost=representative.joint_gain,
                            detail={
                                "algorithm": "mgm2",
                                "phase": "reject",
                                "cycle": cycle,
                                "receiver": receiver.value,
                            },
                        )
                    )
                if chosen is None:
                    continue
                offer, move = chosen
                pair_groups.append(
                    _Group(
                        participants=frozenset((offer.offerer, receiver)),
                        gain=move.joint_gain,
                        kind="bilateral",
                        moves=((offer.offerer, move.offerer_value), (receiver, move.receiver_value)),
                    )
                )
                records.append(
                    DecisionRecord(
                        index=len(records),
                        kind=DecisionKind.CANDIDATE_SCORED,
                        task_id=offer.offerer.value,
                        action_id=_action_id(move.offerer_value),
                        resources=tuple(resource.value for resource in move.offerer_value),
                        cost=move.joint_gain,
                        detail={
                            "algorithm": "mgm2",
                            "phase": "offer_selected",
                            "cycle": cycle,
                            "partner": receiver.value,
                            "offerer_gain": move.offerer_gain,
                            "joint_gain": move.joint_gain,
                            "offer_payload_size": len(offer.moves),
                        },
                    )
                )
            accepted_pairs += len(pair_groups)

            paired_agents = set().union(*(group.participants for group in pair_groups)) if pair_groups else set()
            unilateral_groups: list[_Group] = []
            for agent in agents:
                if agent in paired_agents:
                    continue
                best_unilateral: tuple[float, Bundle] | None = None
                for candidate in instance.candidates[agent]:
                    gain = cached_unilateral(agent, candidate)
                    records.append(
                        DecisionRecord(
                            index=len(records),
                            kind=DecisionKind.CANDIDATE_SCORED,
                            task_id=agent.value,
                            action_id=_action_id(candidate),
                            resources=tuple(resource.value for resource in candidate),
                            cost=gain,
                            detail={
                                "algorithm": "mgm2",
                                "phase": "gain",
                                "cycle": cycle,
                                "unilateral_gain": gain,
                            },
                        )
                    )
                    key = (gain, tuple(resource.value for resource in candidate))
                    if best_unilateral is None or key > (
                        best_unilateral[0], tuple(resource.value for resource in best_unilateral[1])
                    ):
                        best_unilateral = (gain, candidate)
                if best_unilateral is not None and best_unilateral[0] > self.config.tie_tolerance:
                    unilateral_groups.append(
                        _Group(
                            participants=frozenset((agent,)),
                            gain=best_unilateral[0],
                            kind="unilateral",
                            moves=((agent, best_unilateral[1]),),
                        )
                    )
            groups = pair_groups + unilateral_groups
            # Every variable broadcasts its gain to each factor neighbour,
            # including zero-gain variables.  Pair participants then exchange
            # explicit confirm/deconfirm decisions; unilateral groups have no
            # fictitious partner traffic.
            message_counts["gain"] += sum(len(neighbors[agent]) for agent in agents)
            to_commit = [
                group
                for group in groups
                if all(
                    self._participant_permits(group, participant, groups, neighbors)
                    for participant in group.participants
                )
            ]
            message_counts["confirm_deconfirm"] += 2 * sum(
                1 for group in groups if group.kind == "bilateral"
            )

            old_cost = evaluate(instance, Allocation(current), ledger)
            next_state = dict(current)
            proposed_unilateral = sum(
                1 for group in to_commit if group.kind == "unilateral"
            )
            proposed_bilateral = sum(
                1 for group in to_commit if group.kind == "bilateral"
            )
            for group in to_commit:
                for agent, candidate in group.moves:
                    next_state[agent] = candidate
            new_allocation = Allocation(next_state)
            new_cost = evaluate(instance, new_allocation, ledger)
            if new_cost > old_cost + 1e-8:
                # This is an oracle guard against a bug in group conflict handling.
                to_commit = []
                next_state = current
                new_cost = old_cost
            changed = bool(to_commit)
            if changed:
                # Increment diagnostics only after the canonical post-commit
                # guard accepts the complete synchronous state.
                unilateral_commits += proposed_unilateral
                bilateral_commits += proposed_bilateral
                for group in to_commit:
                    for agent, candidate in group.moves:
                        records.append(
                            DecisionRecord(
                                index=len(records),
                                kind=DecisionKind.COMMITTED,
                                task_id=agent.value,
                                action_id=_action_id(candidate),
                                resources=tuple(resource.value for resource in candidate),
                                cost=new_cost,
                                detail={
                                    "algorithm": "mgm2",
                                    "phase": "commit",
                                    "cycle": cycle,
                                    "group": group.kind,
                                    "gain": group.gain,
                                },
                            )
                        )
                current = dict(next_state)
                no_change = 0
            else:
                no_change += 1
            current_cost = evaluate(instance, Allocation(current), ledger)
            best_cost = min(best_cost, current_cost)
            if self.config.no_change_cycles is not None and no_change >= self.config.no_change_cycles:
                termination = TerminationReason.NO_CHANGE_LIMIT
                break
        else:
            if cycle_limit > 0:
                termination = (
                    TerminationReason.BUDGET_EXHAUSTED
                    if budget.max_decisions < self.config.max_cycles
                    else TerminationReason.COMPLETED
                )

        final = Allocation(current)
        final_cost = evaluate(instance, final, ledger)
        diagnostics = {
            "method_config_hash": self.config.config_hash,
            "initial_cost": initial_cost,
            "final_cost": final_cost,
            "best_cost": best_cost,
            "objective_evaluations": ledger.objective_evaluations,
            "candidate_evaluations": ledger.candidate_evaluations,
            "unilateral_candidate_evaluations": ledger.unilateral_candidate_evaluations,
            "joint_candidate_evaluations": ledger.joint_candidate_evaluations,
            "cycles": cycles,
            "rounds": cycles,
            "graph_edges": sum(len(factor.neighbors(agent)) for agent in factor.agents) // 2,
            "offer_count": offers,
            "accepted_pair_formations": accepted_pairs,
            "committed_unilateral_moves": unilateral_commits,
            "committed_bilateral_moves": bilateral_commits,
            "logical_messages": sum(message_counts.values()),
            "offer_payload_units": offer_payload_units,
            "payload_accounting": "offer_value_pair_alternatives_v1",
            "value_messages": message_counts["value"],
            "offer_messages": message_counts["offer"],
            "accept_reject_messages": message_counts["accept_reject"],
            "gain_messages": message_counts["gain"],
            "confirm_deconfirm_messages": message_counts["confirm_deconfirm"],
            "offer_probability": self.config.offer_probability,
            "decision_unit": "synchronous_cycles",
            "evaluation_budget_policy": "cycle_limit; candidate evaluations are diagnostic",
            "message_accounting": "point_to_point_logical_messages_v1",
            "runtime_ms": (time.perf_counter() - started) * 1000.0,
        }
        return CoordinationResult(
            final_allocation=final,
            decisions=cycles,
            termination=termination,
            diagnostics=diagnostics,
            transcript=tuple(records),
        )

    @staticmethod
    def _groups_conflict(
        left: _Group,
        right: _Group,
        neighbors: dict[AgentId, tuple[AgentId, ...]],
    ) -> bool:
        if left.participants & right.participants:
            return True
        return any(
            other in neighbors[agent]
            for agent in left.participants
            for other in right.participants
        )

    @staticmethod
    def _local_gain(
        instance: CoordinationInstance,
        allocation: Allocation,
        agent: AgentId,
        candidate: Bundle,
    ) -> float:
        old = private_cost(
            agent,
            allocation,
            instance.graph,
            instance.delays,
            instance.game_config.gamma,
        )
        updated = allocation.with_bundle(agent, candidate)
        new = private_cost(
            agent,
            updated,
            instance.graph,
            instance.delays,
            instance.game_config.gamma,
        )
        return old - new

    @staticmethod
    def _offer_is_better(
        offer: _Offer,
        move: _OfferMove,
        other_offer: _Offer,
        other_move: _OfferMove,
    ) -> bool:
        if move.joint_gain != other_move.joint_gain:
            return move.joint_gain > other_move.joint_gain
        return (offer.offerer.value, move.receiver_value.sort_key) < (
            other_offer.offerer.value,
            other_move.receiver_value.sort_key,
        )

    @classmethod
    def _participant_permits(
        cls,
        group: _Group,
        participant: AgentId,
        groups: list[_Group],
        neighbors: dict[AgentId, tuple[AgentId, ...]],
    ) -> bool:
        competitors = [
            other
            for other in groups
            if other is not group and cls._participant_groups_conflict(
                participant, other, neighbors
            )
        ]
        if not competitors:
            return True
        winner = max(
            [group, *competitors],
            key=cls._group_priority,
        )
        return winner is group

    @staticmethod
    def _participant_groups_conflict(
        participant: AgentId,
        group: _Group,
        neighbors: dict[AgentId, tuple[AgentId, ...]],
    ) -> bool:
        return any(
            other == participant or other in neighbors[participant]
            for other in group.participants
        )

    @staticmethod
    def _group_priority(group: _Group) -> tuple[float, tuple[tuple[int, ...], ...], int]:
        # Highest gain wins; deterministic participant ordering breaks ties.
        return (
            group.gain,
            tuple(
                tuple(-ord(char) for char in agent.value)
                for agent in sorted(group.participants)
            ),
            1 if group.kind == "bilateral" else 0,
        )


def _action_id(bundle: Bundle) -> str:
    return action_id_for_resources(resource.value for resource in bundle)
