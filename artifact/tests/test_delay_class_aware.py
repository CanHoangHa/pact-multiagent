import unittest

from pact_artifact.data.delay_calibration.class_aware import fit_delay_models, predict_delay


class ClassAwareDelayTests(unittest.TestCase):
    def test_capacity_aware_convex_model_is_nonnegative_and_class_specific(self):
        rows = [
            {
                "resource_class": "CPU_ANALYSIS",
                "k_requested": 1,
                "capacity_slots": 1,
                "baseline_seconds": 2,
                "median_turnaround_seconds": 2,
            },
            {
                "resource_class": "CPU_ANALYSIS",
                "k_requested": 2,
                "capacity_slots": 1,
                "baseline_seconds": 2,
                "median_turnaround_seconds": 4,
            },
            {
                "resource_class": "CPU_ANALYSIS",
                "k_requested": 4,
                "capacity_slots": 1,
                "baseline_seconds": 2,
                "median_turnaround_seconds": 8,
            },
            {
                "resource_class": "HEAVY_FILESYSTEM",
                "k_requested": 2,
                "capacity_slots": 2,
                "baseline_seconds": 5,
                "median_turnaround_seconds": 5,
            },
        ]
        model = fit_delay_models(rows)
        self.assertEqual(model["status"], "IDENTIFIABLE")
        self.assertIn("CPU_ANALYSIS", model["classes"])
        self.assertGreaterEqual(
            predict_delay(
                model,
                "CPU_ANALYSIS",
                4,
                1,
                baseline_seconds=2,
            ),
            0,
        )

    def test_no_signal_does_not_claim_a_delay_curve(self):
        rows = [
            {
                "resource_class": "TEST_CI",
                "k_requested": k,
                "capacity_slots": 2,
                "baseline_seconds": 2,
                "median_turnaround_seconds": 2,
            }
            for k in (1, 2, 4)
        ]
        self.assertEqual(fit_delay_models(rows)["status"], "NO_IDENTIFIABLE_DELAY_CURVE")


if __name__ == "__main__":
    unittest.main()
