import pytest

from pact_artifact.data.benchmark.concurrent_swe.build_episode_manifests import (
    _topologies_by_episode_capacity,
)


def _row(episode_id, level, n, *, worker_id=None):
    worker_id = n - 1 if worker_id is None else worker_id
    return {
        "episode_id": episode_id,
        "capacity_level": level,
        "workspace_replicas": 2,
        "validation_workers": n,
        "candidate_generation": {
            "generator": "uniform_workspace_worker_product",
            "generator_version": 1,
            "topology": {"workspace_replicas": 2, "validation_workers": n},
        },
        "placements": [{"workspace_id": 0, "worker_id": worker_id}],
        "task_id": f"{episode_id}-task",
    }


def test_topology_is_keyed_by_episode_and_capacity_level():
    rows = [
        _row("episode-4", "primary", 4),
        _row("episode-8", "primary", 8),
        _row("episode-16", "primary", 16),
        _row("episode-32", "primary", 32),
    ]

    topologies = _topologies_by_episode_capacity(rows)

    assert [topologies[(f"episode-{n}", "primary")].validation_workers for n in (4, 8, 16, 32)] == [4, 8, 16, 32]


def test_topology_cannot_be_overwritten_by_another_episode():
    rows = [_row("episode-4", "primary", 4), _row("episode-4", "primary", 8)]

    with pytest.raises(ValueError, match="disagree on topology"):
        _topologies_by_episode_capacity(rows)


@pytest.mark.parametrize("level", [
    "sensitivity_w1_v0.5x",
    "sensitivity_w1_v1x",
    "sensitivity_w2_v2x",
    "sensitivity_w4_v1x",
])
def test_sensitivity_topologies_are_also_episode_specific(level):
    rows = [_row("episode-4", level, 4), _row("episode-16", level, 16)]

    topologies = _topologies_by_episode_capacity(rows)

    assert topologies[("episode-4", level)].validation_workers == 4
    assert topologies[("episode-16", level)].validation_workers == 16


def test_out_of_range_candidate_is_rejected_against_authoritative_topology():
    with pytest.raises(ValueError, match="outside authoritative topology"):
        _topologies_by_episode_capacity([_row("episode-4", "primary", 4, worker_id=4)])
