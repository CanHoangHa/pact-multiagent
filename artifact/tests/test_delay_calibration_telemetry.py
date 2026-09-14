from __future__ import annotations

import unittest

from pact_artifact.data.delay_calibration.telemetry import derive_timings


class DelayPilotTelemetryTests(unittest.TestCase):
    def test_derive_timings_keeps_queue_service_and_turnaround_separate(self):
        result = derive_timings(10.0, 12.5, 17.0)
        self.assertEqual(result, {
            "queue_seconds": 2.5,
            "service_seconds": 4.5,
            "turnaround_seconds": 7.0,
        })

    def test_derive_timings_rejects_invalid_event_order(self):
        with self.assertRaises(ValueError):
            derive_timings(12.0, 10.0, 17.0)
        with self.assertRaises(ValueError):
            derive_timings(10.0, 12.0, 11.0)


if __name__ == "__main__":
    unittest.main()
