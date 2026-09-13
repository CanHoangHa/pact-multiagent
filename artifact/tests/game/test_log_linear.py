from __future__ import annotations

import math
import random
import unittest

from .fakes import InMemoryInteractionGraph, LinearDelayProvider, TableDelayProvider
from pact_artifact.game import (
    AgentId,
    Allocation,
    Bundle,
    CandidateSet,
    LogLinearDecision,
    ResourceId,
    log_linear_distribution,
    log_linear_response,
)


class FixedRandom(random.Random):
    def __init__(self, draw: float) -> None:
        super().__init__()
        self.draw = draw

    def random(self) -> float:
        return self.draw


class LogLinearDistributionTests(unittest.TestCase):
    def test_probabilities_match_gibbs_ratio(self) -> None:
        shared, private = ResourceId("shared"), ResourceId("private")
        agent, other = AgentId("agent"), AgentId("other")
        shared_bundle, private_bundle = Bundle([shared]), Bundle([private])
        allocation = Allocation({agent: shared_bundle, other: shared_bundle})
        candidates = CandidateSet([private_bundle, shared_bundle])
        delays = TableDelayProvider({
            shared: (0.0, 1.0, 2.0),
            private: (0.0, 2.5),
        })

        distribution = log_linear_distribution(
            agent,
            allocation,
            candidates,
            InMemoryInteractionGraph(),
            delays,
            gamma=0.0,
            temperature=2.0,
        )
        by_bundle = {candidate.bundle: candidate for candidate in distribution}

        self.assertAlmostEqual(
            math.fsum(item.probability for item in distribution),
            1.0,
        )
        self.assertEqual(by_bundle[private_bundle].cost, 2.5)
        self.assertEqual(by_bundle[shared_bundle].cost, 3.0)
        self.assertGreater(
            by_bundle[private_bundle].probability,
            by_bundle[shared_bundle].probability,
        )
        self.assertAlmostEqual(
            by_bundle[private_bundle].probability
            / by_bundle[shared_bundle].probability,
            math.exp(-(2.5 - 3.0) / 2.0),
        )

    def test_equal_costs_produce_uniform_distribution(self) -> None:
        resources = tuple(ResourceId(value) for value in ("a", "b", "c"))
        bundles = tuple(Bundle([resource]) for resource in resources)
        agent = AgentId("agent")
        allocation = Allocation({agent: bundles[1]})

        distribution = log_linear_distribution(
            agent,
            allocation,
            CandidateSet(reversed(bundles)),
            InMemoryInteractionGraph(),
            LinearDelayProvider(0.0, intercept=4.0),
            gamma=0.0,
            temperature=3.0,
        )

        self.assertEqual(tuple(item.bundle for item in distribution), bundles)
        for item in distribution:
            self.assertAlmostEqual(item.probability, 1.0 / 3.0)

    def test_shifted_exponents_remain_stable_for_large_costs(self) -> None:
        cheap, expensive = ResourceId("cheap"), ResourceId("expensive")
        cheap_bundle, expensive_bundle = Bundle([cheap]), Bundle([expensive])
        agent = AgentId("agent")
        allocation = Allocation({agent: expensive_bundle})
        delays = TableDelayProvider({
            cheap: (0.0, 1e200),
            expensive: (0.0, 2e200),
        })

        distribution = log_linear_distribution(
            agent,
            allocation,
            CandidateSet([expensive_bundle, cheap_bundle]),
            InMemoryInteractionGraph(),
            delays,
            gamma=0.0,
            temperature=1e-9,
        )
        by_bundle = {candidate.bundle: candidate.probability for candidate in distribution}

        self.assertEqual(by_bundle[cheap_bundle], 1.0)
        self.assertEqual(by_bundle[expensive_bundle], 0.0)
        self.assertTrue(all(math.isfinite(probability) for probability in by_bundle.values()))

    def test_lower_temperature_concentrates_more_mass_on_the_minimum(self) -> None:
        cheap, expensive = ResourceId("cheap"), ResourceId("expensive")
        cheap_bundle, expensive_bundle = Bundle([cheap]), Bundle([expensive])
        agent = AgentId("agent")
        allocation = Allocation({agent: expensive_bundle})
        candidates = CandidateSet([expensive_bundle, cheap_bundle])
        delays = TableDelayProvider({cheap: (0.0, 1.0), expensive: (0.0, 2.0)})
        graph = InMemoryInteractionGraph()

        cold = log_linear_distribution(
            agent, allocation, candidates, graph, delays, 0.0, temperature=0.1
        )
        warm = log_linear_distribution(
            agent, allocation, candidates, graph, delays, 0.0, temperature=10.0
        )
        cold_probability = next(item.probability for item in cold if item.bundle == cheap_bundle)
        warm_probability = next(item.probability for item in warm if item.bundle == cheap_bundle)

        self.assertGreater(cold_probability, warm_probability)

    def test_rejects_nonpositive_or_nonfinite_temperature(self) -> None:
        resource = ResourceId("r")
        bundle = Bundle([resource])
        agent = AgentId("agent")
        allocation = Allocation({agent: bundle})

        for temperature in (True, "1.0"):
            with self.subTest(temperature=temperature), self.assertRaises(TypeError):
                log_linear_distribution(
                    agent,
                    allocation,
                    CandidateSet([bundle]),
                    InMemoryInteractionGraph(),
                    LinearDelayProvider(1.0),
                    gamma=0.0,
                    temperature=temperature,  # type: ignore[arg-type]
                )
        for temperature in (0.0, -1.0, math.inf, math.nan):
            with self.subTest(temperature=temperature), self.assertRaises(ValueError):
                log_linear_distribution(
                    agent,
                    allocation,
                    CandidateSet([bundle]),
                    InMemoryInteractionGraph(),
                    LinearDelayProvider(1.0),
                    gamma=0.0,
                    temperature=temperature,
                )


class LogLinearSamplingTests(unittest.TestCase):
    def setUp(self) -> None:
        cheap, expensive = ResourceId("a-cheap"), ResourceId("z-expensive")
        self.cheap_bundle, self.expensive_bundle = Bundle([cheap]), Bundle([expensive])
        self.agent = AgentId("agent")
        self.allocation = Allocation({self.agent: self.cheap_bundle})
        self.candidates = CandidateSet([self.expensive_bundle, self.cheap_bundle])
        self.graph = InMemoryInteractionGraph()
        self.delays = TableDelayProvider({cheap: (0.0, 1.0), expensive: (0.0, 2.0)})

    def response(self, rng: random.Random) -> LogLinearDecision:
        return log_linear_response(
            self.agent,
            self.allocation,
            self.candidates,
            self.graph,
            self.delays,
            gamma=0.0,
            temperature=100.0,
            rng=rng,
        )

    def test_seeded_sampling_is_reproducible_and_does_not_mutate_allocation(self) -> None:
        before = tuple(self.allocation.items())

        first = self.response(random.Random(17))
        second = self.response(random.Random(17))

        self.assertEqual(first, second)
        self.assertEqual(tuple(self.allocation.items()), before)

    def test_unfiltered_sampling_can_select_a_more_expensive_candidate(self) -> None:
        decision = self.response(FixedRandom(0.99))

        self.assertEqual(decision.current_bundle, self.cheap_bundle)
        self.assertEqual(decision.selected_bundle, self.expensive_bundle)
        self.assertGreater(decision.selected_cost, decision.current_cost)


if __name__ == "__main__":
    unittest.main()
