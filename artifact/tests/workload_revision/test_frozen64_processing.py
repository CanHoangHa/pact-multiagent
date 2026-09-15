import unittest

from pact_artifact.data.benchmark.concurrent_swe.workload_revision.frozen64_processing import (
    build_harness_contract,
    validate_frozen_population,
)


class Frozen64ProcessingTests(unittest.TestCase):
    def test_population_contract_requires_exact_frozen64_and_no_duplicates(self):
        rows = [{"repository_id": f"o/r{i}", "base_commit_full": "a" * 40} for i in range(64)]
        self.assertEqual(validate_frozen_population(rows, "unused"), 64)
        with self.assertRaises(ValueError):
            validate_frozen_population(rows[:-1], "unused")
        with self.assertRaises(ValueError):
            validate_frozen_population(rows[:-1] + [rows[0]], "unused")

    def test_harness_contract_closes_heldout_outcomes_and_does_not_execute(self):
        rows = [{"repository_id": f"o/r{i}", "base_commit_full": "a" * 40} for i in range(64)]
        contract = build_harness_contract(rows, workload_rows=288)
        self.assertEqual(contract["status"], "PREPARED_NOT_EXECUTED")
        self.assertTrue(contract["heldout_outcomes_closed"])
        self.assertFalse(contract["execution_started"])
        self.assertEqual(contract["frozen_repositories"], 64)


if __name__ == "__main__":
    unittest.main()
