"""Mutation tests for the read-only H/D_i/A_i closure auditor."""

import copy
import importlib


def _module():
    return importlib.import_module(
        "pact_artifact.data.benchmark.concurrent_swe.audit_workload_inputs"
    )


def _fixture():
    nodes = [
        {"instance_id": "a", "repository_id": "r/x", "base_commit_full": "c" * 40,
         "target_files": ["src/a.py"], "fail_to_pass": ["tests/test_a.py::test_a"],
         "pass_to_pass": ["tests/test_a.py::test_b"]},
        {"instance_id": "b", "repository_id": "r/x", "base_commit_full": "c" * 40,
         "target_files": ["src/a.py", "src/b.py"], "fail_to_pass": [], "pass_to_pass": []},
    ]
    episodes = [{"episode_id": "e", "repository_id": "r/x", "base_commit_full": "c" * 40,
                 "task_ids": ["a", "b"], "N": 2, "m": 2, "q": 1, "actual_delta": 1.0,
                 "rho": 1.0, "average_degree": 1.0, "degree_min": 1, "degree_median": 1.0,
                 "degree_max": 1, "max_degree_fraction": 1.0, "degrees": [1, 1],
                 "component_sizes": [2], "connected_component_count": 1,
                 "lcc_fraction": 1.0, "isolated_tasks": 0,
                 "h_edges": [["a", "b"]]}]
    edges = _module().reconstruct_h_edges(nodes)
    demands = _module().reconstruct_demands(nodes, {"a", "b"})
    candidates = _module().reconstruct_candidates(episodes, demands)
    return nodes, edges, episodes, demands, candidates


def test_clean_inputs_pass_all_domains():
    nodes, edges, episodes, demands, candidates = _fixture()
    result = _module().audit_inputs(nodes, edges, episodes, demands, candidates)
    assert result["status"] == "PASS"
    assert result["H"]["status"] == "PASS"
    assert result["D_i"]["status"] == "PASS"
    assert result["A_i"]["status"] == "PASS"


def test_h_mutation_is_detected():
    nodes, edges, episodes, demands, candidates = _fixture()
    broken = copy.deepcopy(edges)
    broken[0]["jaccard_overlap"] = 0.0
    result = _module().audit_inputs(nodes, broken, episodes, demands, candidates)
    assert result["status"] == "FAIL"
    assert result["H"]["status"] == "FAIL"


def test_demand_and_candidate_mutations_are_detected():
    nodes, edges, episodes, demands, candidates = _fixture()
    broken_demands = copy.deepcopy(demands)
    broken_demands["a"]["required_tests"] = ["wrong::test"]
    broken_candidates = copy.deepcopy(candidates)
    broken_candidates[0]["placements"] = []
    result = _module().audit_inputs(nodes, edges, episodes, broken_demands, broken_candidates)
    assert result["status"] == "FAIL"
    assert result["D_i"]["status"] == "FAIL"
    assert result["A_i"]["status"] == "FAIL"
