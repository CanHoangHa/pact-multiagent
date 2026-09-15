from __future__ import annotations

import types
import unittest
from pathlib import Path

from pact_artifact.data.delay_calibration.resource_probe import probe_resources


class ResourceProbeTests(unittest.TestCase):
    def test_psutil_is_declared_in_data_tooling_dependencies(self):
        requirements = Path(__file__).parents[1].joinpath("requirements-data.txt").read_text(encoding="utf-8")
        self.assertRegex(requirements, r"(?m)^psutil==")

    def test_missing_psutil_is_explicit_preflight_failure_but_thermal_is_optional(self):
        result = probe_resources(Path("."), psutil_module=None)
        self.assertEqual(result["resource_probe_status"], "FAIL")
        self.assertFalse(result["measured_execution_allowed"])
        self.assertFalse(result["optional_host_telemetry"]["psutil_available"])
        self.assertFalse(result["optional_host_telemetry"]["thermal_required"])
        self.assertIn("psutil", result["reason"].lower())

    def test_available_psutil_passes_required_resource_checks_without_thermal(self):
        class Memory:
            available = 2 * 1024**3
            used = 10

        class FakePsutil:
            AccessDenied = PermissionError
            NoSuchProcess = ProcessLookupError

            @staticmethod
            def virtual_memory():
                return Memory()

            @staticmethod
            def process_iter(_fields):
                return iter([])

        result = probe_resources(Path("."), psutil_module=FakePsutil, disk_usage_fn=lambda _: types.SimpleNamespace(free=6 * 1024**3))
        self.assertEqual(result["resource_probe_status"], "PASS")
        self.assertTrue(result["measured_execution_allowed"])
        self.assertFalse(result["optional_host_telemetry"]["thermal_required"])


if __name__ == "__main__":
    unittest.main()
