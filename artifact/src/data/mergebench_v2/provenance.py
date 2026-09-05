from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

class MappingClass(str, Enum):
    CANDIDATE = "CANDIDATE"
    VERIFIED = "VERIFIED"
    AMBIGUOUS = "AMBIGUOUS"
    REJECTED = "REJECTED"

@dataclass(frozen=True)
class ProvenanceCandidate:
    case_id: str
    repository: str | None
    merge_commit: str | None
    parent_1: str | None
    parent_2: str | None
    conflicted_file: str | None
    evidence_kind: str
    classification: MappingClass
    evidence_sha256: str | None = None

def verify_candidate(candidate: ProvenanceCandidate) -> ProvenanceCandidate:
    required = (candidate.repository, candidate.merge_commit, candidate.parent_1,
                candidate.parent_2, candidate.conflicted_file)
    if candidate.classification == MappingClass.VERIFIED and not all(required):
        raise ValueError("VERIFIED provenance requires all mandatory fields")
    if candidate.classification == MappingClass.VERIFIED and candidate.evidence_kind not in {
        "exact_conflict_resolution", "exact_commit_file", "exact_fingerprint"
    }:
        raise ValueError("unsupported verification evidence")
    return candidate

def choose_verified(candidates: list[ProvenanceCandidate]) -> ProvenanceCandidate:
    verified = [verify_candidate(c) for c in candidates if c.classification == MappingClass.VERIFIED]
    if len(verified) != 1:
        raise ValueError("provenance is ambiguous or not verified")
    return verified[0]

