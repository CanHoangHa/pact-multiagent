
from __future__ import annotations

import pytest

pytest.importorskip("pandas", reason="needs the `data` extra: pip install -e '.[data]'")
pytest.importorskip("pyarrow", reason="needs the `data` extra: pip install -e '.[data]'")

pytestmark = pytest.mark.requires_data


import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from pact_artifact.interaction_graph.cache.failure_policy import RetryPolicy
from pact_artifact.interaction_graph.cache.repository_cache import load_population
from pact_artifact.interaction_graph.common.failure_types import FailureClass, classify_error
from pact_artifact.interaction_graph.common.io_utils import population_hash
from pact_artifact.interaction_graph.common.repository_identity import cache_path, canonical_repository


class InteractionGraphCacheTests(unittest.TestCase):
    def test_canonical_identity_and_path(self) -> None:
        self.assertEqual(canonical_repository("https://github.com/Owner/Repo.git"), "Owner/Repo")
        self.assertEqual(cache_path(Path("repos"), "Owner/Repo"), Path("repos/Owner__Repo.git"))

    def test_population_hash_is_deterministic(self) -> None:
        self.assertEqual(population_hash(["b/y", "a/x"]), population_hash(["a/x", "b/y"]))

    def test_failure_classification(self) -> None:
        self.assertEqual(classify_error("fatal: could not resolve host github.com").error_class,
                         FailureClass.NETWORK)
        self.assertTrue(classify_error("connection timed out").retryable)
        self.assertFalse(classify_error("repository not found").retryable)

    def test_retry_policy_retries_transient_failure(self) -> None:
        calls = []
        def operation():
            calls.append(1)
            if len(calls) < 2:
                raise RuntimeError("connection reset by peer")
            return "ok"
        with patch("pact_artifact.interaction_graph.cache.failure_policy.time.sleep"):
            value, retries = RetryPolicy(max_attempts=3).run(operation)
        self.assertEqual((value, retries), ("ok", 1))

    def test_load_population_rejects_non_64(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            import pyarrow as pa
            import pyarrow.parquet as pq
            path = Path(directory) / "selected.parquet"
            pq.write_table(pa.table({"repository_id": ["a/b"]}), path)
            with self.assertRaises(ValueError):
                load_population(path)


if __name__ == "__main__":
    unittest.main()
