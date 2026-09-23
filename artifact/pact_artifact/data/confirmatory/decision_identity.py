"""Canonical identities for the static-allocation decision record.

Approval state is governance metadata.  Every scientific and technical decision,
including Candidate-G40 membership, Git-history semantics, and post-gate behavior,
remains part of the semantic identity.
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
