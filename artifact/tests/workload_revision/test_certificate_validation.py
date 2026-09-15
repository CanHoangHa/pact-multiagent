import unittest

from pact_artifact.data.benchmark.concurrent_swe.workload_revision.certificate_validation import (
    validate_cover_certificate,
)


class CertificateValidationTests(unittest.TestCase):
    def test_valid_cover_proves_only_when_cover_smaller_than_required_independence(self):
        targets = {"a": {"f"}, "b": {"f"}, "c": {"g"}, "d": {"h"}}
        cover = [{"shared_file": "f", "task_ids": ["a", "b"]},
                 {"shared_file": "g", "task_ids": ["c"]},
                 {"shared_file": "h", "task_ids": ["d"]}]
        result = validate_cover_certificate(targets, cover, n=4, tier="LOW")
        self.assertEqual(result["cover_size"], 3)
        self.assertTrue(result["cover_valid"])
        self.assertTrue(result["proven"])

    def test_invalid_cover_is_rejected_for_duplicate_or_non_clique_tasks(self):
        targets = {"a": {"f"}, "b": {"g"}}
        with self.assertRaises(ValueError):
            validate_cover_certificate(targets, [{"shared_file": "f", "task_ids": ["a", "a"]}], 2, "LOW")
        with self.assertRaises(ValueError):
            validate_cover_certificate(targets, [{"shared_file": "f", "task_ids": ["a", "b"]}], 2, "LOW")


if __name__ == "__main__":
    unittest.main()
