from __future__ import annotations

from dataclasses import dataclass
from enum import Enum


class FailureClass(str, Enum):
    NETWORK = "network"
    AUTHENTICATION = "authentication"
    RATE_LIMIT = "rate_limit"
    REPOSITORY_UNAVAILABLE = "repository_unavailable"
    MISSING_REFS = "missing_refs"
    STORAGE = "storage"
    LOCAL_IO = "local_io"
    GIT_FAILURE = "git_failure"
    VERIFICATION_FAILURE = "verification_failure"
    UNKNOWN = "unknown"


RETRYABLE = frozenset({FailureClass.NETWORK, FailureClass.RATE_LIMIT,
                       FailureClass.LOCAL_IO})


@dataclass(frozen=True)
class ClassifiedFailure:
    error_class: FailureClass
    retryable: bool


def classify_error(message: str) -> ClassifiedFailure:
    text = str(message).lower()
    if any(x in text for x in ("authentication failed", "could not read username",
                               "terminal prompts disabled", "permission denied")):
        result = FailureClass.AUTHENTICATION
    elif any(x in text for x in ("rate limit", "403", "429", "too many requests")):
        result = FailureClass.RATE_LIMIT
    elif any(x in text for x in ("could not resolve host", "connection reset",
                                 "connection timed out", "timed out", "timeout",
                                 "network is unreachable", "early eof", "502", "503", "504")):
        result = FailureClass.NETWORK
    elif any(x in text for x in ("repository not found", "does not exist", "not found")):
        result = FailureClass.REPOSITORY_UNAVAILABLE
    elif any(x in text for x in ("unknown revision", "bad object", "ambiguous argument",
                                 "reference is not a tree")):
        result = FailureClass.MISSING_REFS
    elif any(x in text for x in ("no space left", "disk", "storage", "free disk")):
        result = FailureClass.STORAGE
    elif any(x in text for x in ("permission denied", "sharing violation", "being used")):
        result = FailureClass.LOCAL_IO
    else:
        result = FailureClass.GIT_FAILURE
    return ClassifiedFailure(result, result in RETRYABLE)
