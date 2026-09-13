from __future__ import annotations

import random
from dataclasses import dataclass
from enum import Enum
from types import MappingProxyType
from typing import Mapping

from ._validation import _validate_nonnegative_finite
from .config import GameConfig
from .contracts import DelayProvider, InteractionGraph
from .dynamics import (
    BestResponseDecision,
    LogLinearDecision,
    best_response_from_snapshot,
    log_linear_response_from_snapshot,
)
from .ledger import LedgerSnapshot, OccupancyLedger
from .instrumentation import ActivationEvent, ActivationSink, CasAbort, CommitMode
from .types import AgentId, Allocation, Bundle, CandidateSet


class ActivationPolicy(Enum):
    ROUND_ROBIN = "round_robin"
    UNIFORM_RANDOM = "uniform_random"


@dataclass(frozen=True)
class PactRunConfig:
    max_activations: int
    epsilon: float = 0.0
    temperature: float = 0.0
    max_cas_attempts: int = 3
    activation_policy: ActivationPolicy = ActivationPolicy.ROUND_ROBIN
    congestion_price_enabled: bool = True
    conflict_price_enabled: bool = True

    def __post_init__(self) -> None:
        if not isinstance(self.max_activations, int) or isinstance(
            self.max_activations, bool
        ):
            raise TypeError("max_activations must be an integer")
        if self.max_activations < 0:
            raise ValueError("max_activations must be non-negative")
        if not isinstance(self.max_cas_attempts, int) or isinstance(
            self.max_cas_attempts, bool
        ):
            raise TypeError("max_cas_attempts must be an integer")
        if self.max_cas_attempts < 1:
            raise ValueError("max_cas_attempts must be positive")
        for value, label in (
            (self.epsilon, "epsilon"),
            (self.temperature, "temperature"),
        ):
            _validate_nonnegative_finite(value, label)
        if not isinstance(self.activation_policy, ActivationPolicy):
            raise TypeError("activation_policy must be an ActivationPolicy")
        for value, label in (
            (self.congestion_price_enabled, "congestion_price_enabled"),
            (self.conflict_price_enabled, "conflict_price_enabled"),
        ):
            if not isinstance(value, bool):
                raise TypeError(f"{label} must be a boolean")


Decision = BestResponseDecision | LogLinearDecision


@dataclass(frozen=True)
class ActivationResult:
    agent: AgentId
    decision: Decision
    previous_bundle: Bundle
    commit_mode: CommitMode
    cas_failures: int
    cas_aborts: tuple[CasAbort, ...]

    @property
    def committed(self) -> bool:
        return self.commit_mode is not CommitMode.NONE

    @property
    def selected_bundle(self) -> Bundle:
        if isinstance(self.decision, BestResponseDecision):
            return self.decision.best_bundle
        return self.decision.selected_bundle

    @property
    def moved(self) -> bool:
        return self.committed and self.previous_bundle != self.selected_bundle


@dataclass(frozen=True)
class PactRunResult:
    allocation: Allocation
    activations: int
    moves: int
    cas_failures: int
    fallback_commits: int
    converged: bool


class PactEngine:
    """Owns the shared ledger; ``run`` is serial and ``activate`` is concurrent-safe.

    Concurrent callers must use graph, delay, and RNG implementations that are
    safe for their chosen execution model.
    """

    def __init__(
        self,
        candidates: Mapping[AgentId, CandidateSet],
        graph: InteractionGraph,
        delays: DelayProvider,
        game_config: GameConfig,
        initial_allocation: Allocation | None = None,
        *,
        activation_order: tuple[AgentId, ...] | None = None,
    ) -> None:
        copied_candidates = dict(candidates)
        if not copied_candidates:
            raise ValueError("candidates must contain at least one agent")
        if not all(isinstance(agent, AgentId) for agent in copied_candidates):
            raise TypeError("candidate keys must be AgentId values")
        if not all(
            isinstance(candidate_set, CandidateSet)
            for candidate_set in copied_candidates.values()
        ):
            raise TypeError("candidate values must be CandidateSet values")
        if not isinstance(game_config, GameConfig):
            raise TypeError("game_config must be a GameConfig")

        if initial_allocation is None:
            initial_allocation = Allocation(
                {
                    agent: min(
                        candidate_set,
                        key=lambda bundle: (len(bundle), bundle.sort_key),
                    )
                    for agent, candidate_set in copied_candidates.items()
                }
            )
        elif not isinstance(initial_allocation, Allocation):
            raise TypeError("initial_allocation must be an Allocation")
        if set(initial_allocation.agents) != set(copied_candidates):
            raise ValueError("allocation and candidate agents must match")
        if any(
            initial_allocation.bundle_of(agent) not in copied_candidates[agent]
            for agent in initial_allocation.agents
        ):
            raise ValueError("every initial bundle must belong to its CandidateSet")

        normalized_order = (
            tuple(sorted(copied_candidates))
            if activation_order is None
            else tuple(activation_order)
        )
        if not all(isinstance(agent, AgentId) for agent in normalized_order):
            raise TypeError("activation_order entries must be AgentId values")
        if len(normalized_order) != len(set(normalized_order)):
            raise ValueError("activation_order must not contain duplicate agents")
        if set(normalized_order) != set(copied_candidates):
            raise ValueError("activation_order must be a permutation of candidate agents")

        self._candidates = MappingProxyType(copied_candidates)
        self._graph = graph
        self._delays = delays
        self._game_config = game_config
        self._activation_order = normalized_order
        self._ledger = OccupancyLedger(initial_allocation)

    @property
    def allocation(self) -> Allocation:
        return self._ledger.allocation()

    def activate(
        self,
        agent: AgentId,
        config: PactRunConfig,
        rng: random.Random | None = None,
    ) -> ActivationResult:
        if not isinstance(config, PactRunConfig):
            raise TypeError("config must be a PactRunConfig")
        candidates = self._candidates[agent]
        last_snapshot = None
        last_decision: Decision | None = None
        cas_aborts: list[CasAbort] = []

        for attempt in range(config.max_cas_attempts):
            snapshot = self._ledger.snapshot_for_candidates(
                agent, candidates, self._graph
            )
            decision = self._decide(snapshot, candidates, config, rng)
            last_snapshot = snapshot
            last_decision = decision
            selected = self._selected_bundle(decision)

            if isinstance(decision, BestResponseDecision) and not decision.should_move:
                return ActivationResult(
                    agent=agent,
                    decision=decision,
                    previous_bundle=snapshot.current_bundle,
                    commit_mode=CommitMode.NONE,
                    cas_failures=attempt,
                    cas_aborts=tuple(cas_aborts),
                )
            if self._ledger.try_commit(snapshot, selected):
                return ActivationResult(
                    agent=agent,
                    decision=decision,
                    previous_bundle=snapshot.current_bundle,
                    commit_mode=CommitMode.CAS,
                    cas_failures=attempt,
                    cas_aborts=tuple(cas_aborts),
                )
            cas_aborts.append(
                CasAbort(
                    attempt=attempt + 1,
                    selected_bundle=selected,
                    selected_cost=self._selected_cost(decision),
                )
            )

        assert last_snapshot is not None and last_decision is not None
        selected = self._selected_bundle(last_decision)
        previous = self._ledger.commit_with_ticket(last_snapshot, selected)
        return ActivationResult(
            agent=agent,
            decision=last_decision,
            previous_bundle=previous,
            commit_mode=CommitMode.TICKET,
            cas_failures=config.max_cas_attempts,
            cas_aborts=tuple(cas_aborts),
        )

    def run(
        self,
        config: PactRunConfig,
        rng: random.Random | None = None,
        event_sink: ActivationSink | None = None,
    ) -> PactRunResult:
        if not isinstance(config, PactRunConfig):
            raise TypeError("config must be a PactRunConfig")
        agents = self._activation_order
        needs_rng = (
            config.temperature > 0
            or config.activation_policy is ActivationPolicy.UNIFORM_RANDOM
        )
        if needs_rng and rng is None:
            raise ValueError("rng is required for stochastic dynamics")

        activations = 0
        moves = 0
        cas_failures = 0
        fallback_commits = 0
        consecutive_settled = 0
        converged = False

        for index in range(config.max_activations):
            if config.activation_policy is ActivationPolicy.ROUND_ROBIN:
                agent = agents[index % len(agents)]
            else:
                assert rng is not None
                agent = rng.choice(agents)
            result = self.activate(agent, config, rng)
            activations += 1
            moves += int(result.moved)
            cas_failures += result.cas_failures
            fallback_commits += int(result.commit_mode is CommitMode.TICKET)
            if event_sink is not None:
                event_sink.record(
                    self._activation_event(activations, result, config)
                )

            if (
                config.temperature == 0
                and config.activation_policy is ActivationPolicy.ROUND_ROBIN
            ):
                consecutive_settled = 0 if result.committed else consecutive_settled + 1
                if consecutive_settled == len(agents):
                    converged = True
                    break

        return PactRunResult(
            allocation=self.allocation,
            activations=activations,
            moves=moves,
            cas_failures=cas_failures,
            fallback_commits=fallback_commits,
            converged=converged,
        )

    def _decide(
        self,
        snapshot: LedgerSnapshot,
        candidates: CandidateSet,
        config: PactRunConfig,
        rng: random.Random | None,
    ) -> Decision:
        if config.temperature == 0:
            return best_response_from_snapshot(
                snapshot,
                candidates,
                self._graph,
                self._delays,
                self._game_config.gamma,
                config.epsilon,
                congestion_price_enabled=config.congestion_price_enabled,
                conflict_price_enabled=config.conflict_price_enabled,
            )
        if rng is None:
            raise ValueError("rng is required for log-linear dynamics")
        return log_linear_response_from_snapshot(
            snapshot,
            candidates,
            self._graph,
            self._delays,
            self._game_config.gamma,
            config.temperature,
            rng,
            congestion_price_enabled=config.congestion_price_enabled,
            conflict_price_enabled=config.conflict_price_enabled,
        )

    @staticmethod
    def _selected_bundle(decision: Decision) -> Bundle:
        if isinstance(decision, BestResponseDecision):
            return decision.best_bundle
        return decision.selected_bundle

    @staticmethod
    def _selected_cost(decision: Decision) -> float:
        if isinstance(decision, BestResponseDecision):
            return decision.best_cost
        return decision.selected_cost

    @staticmethod
    def _activation_event(
        activation: int,
        result: ActivationResult,
        config: PactRunConfig,
    ) -> ActivationEvent:
        decision = result.decision
        if isinstance(decision, BestResponseDecision):
            selected_cost = decision.best_cost
        else:
            selected_cost = decision.selected_cost
        scored_delta = selected_cost - decision.current_cost
        # Exact-potential identity: aligned CAS has Δc_i^π = ΔΦπ = ΔCost.
        if result.commit_mode is CommitMode.TICKET:
            potential_delta = None
        elif result.commit_mode is CommitMode.NONE:
            potential_delta = 0.0
        else:
            potential_delta = scored_delta
        return ActivationEvent(
            activation=activation,
            agent=result.agent,
            temperature=config.temperature,
            epsilon=config.epsilon,
            scored_current_bundle=decision.current_bundle,
            committed_from_bundle=result.previous_bundle,
            selected_bundle=result.selected_bundle,
            commit_mode=result.commit_mode,
            cas_failures=result.cas_failures,
            cas_aborts=result.cas_aborts,
            scored_current_cost=decision.current_cost,
            scored_selected_cost=selected_cost,
            potential_delta=potential_delta,
            system_cost_delta=potential_delta,
        )
