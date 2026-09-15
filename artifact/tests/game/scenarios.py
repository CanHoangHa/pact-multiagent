from __future__ import annotations

from pact_artifact.game import AgentId, Bundle, CandidateSet, DelayProvider, ResourceId

from .fakes import InMemoryInteractionGraph, LinearDelayProvider


GameFixture = tuple[
    tuple[AgentId, ...],
    dict[AgentId, CandidateSet],
    InMemoryInteractionGraph,
    DelayProvider,
    float,
]


def interacting_game() -> GameFixture:
    a, b, c = ResourceId("a"), ResourceId("b"), ResourceId("c")
    agents = AgentId("1"), AgentId("2"), AgentId("3")
    candidates = {
        agents[0]: CandidateSet([Bundle([a]), Bundle([b]), Bundle([a, c])]),
        agents[1]: CandidateSet([Bundle([a]), Bundle([c])]),
        agents[2]: CandidateSet([Bundle([b]), Bundle([b, c])]),
    }
    graph = InMemoryInteractionGraph(
        edges={
            (a, b): 1.25,
            (b, a): 1.25,
            (b, c): 0.75,
            (c, b): 0.75,
        },
        collisions={a: 2.0, b: 1.5, c: 0.5},
    )
    return agents, candidates, graph, LinearDelayProvider(2.0, 1.0), 0.4
