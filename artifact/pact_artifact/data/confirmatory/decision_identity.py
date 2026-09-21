"""Canonical identities for the static-allocation decision record.

Candidate artifacts are built while governance fields are still proposed.  The
team later changes only those approval fields to ``FROZEN``.  The semantic
identity below deliberately excludes approval state while retaining every
scientific and technical choice, so promotion can prove that no policy changed
between candidate construction and team sign-off.
"""

from __future__ import annotations

import copy
from typing import Any

from pact_artifact.coordination.provenance import canonical_json_sha256


def decision_semantic_payload(decision: dict[str, Any]) -> dict[str, Any]:
    payload = copy.deepcopy(decision)
    payload.pop("status", None)
    graph = payload.get("interaction_graph_v1")
    if isinstance(graph, dict):
        graph.pop("status", None)
        graph.pop("history_window_status", None)
    return payload


def decision_semantic_sha256(decision: dict[str, Any]) -> str:
    return canonical_json_sha256(decision_semantic_payload(decision))


__all__ = ["decision_semantic_payload", "decision_semantic_sha256"]
