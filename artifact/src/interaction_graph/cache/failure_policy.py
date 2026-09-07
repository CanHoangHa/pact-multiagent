from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Callable, TypeVar

from ..common.failure_types import ClassifiedFailure, classify_error

T = TypeVar("T")


@dataclass(frozen=True)
class RetryPolicy:
    max_attempts: int = 3
    backoff_seconds: tuple[float, ...] = (1.0, 3.0, 9.0)

    def run(self, operation: Callable[[], T]) -> tuple[T, int]:
        last: Exception | None = None
        for attempt in range(1, self.max_attempts + 1):
            try:
                return operation(), attempt - 1
            except Exception as exc:  # classification is deliberately centralized
                last = exc
                failure: ClassifiedFailure = classify_error(str(exc))
                if not failure.retryable or attempt >= self.max_attempts:
                    raise
                time.sleep(self.backoff_seconds[min(attempt - 1, len(self.backoff_seconds) - 1)])
        raise last or RuntimeError("retry policy exhausted")
