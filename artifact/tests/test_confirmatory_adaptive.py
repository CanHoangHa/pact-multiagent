import pytest

pytest.importorskip("pandas", reason="needs the `data` extra: pip install -e '.[data]'")
pytest.importorskip("pyarrow", reason="needs the `data` extra: pip install -e '.[data]'")

pytestmark = pytest.mark.requires_data

import json
import tempfile
import unittest
from pathlib import Path

from pact_artifact.data.benchmark.concurrent_swe.confirmatory_adaptive import (
    N64_TARGETS, checkpoint_path, discrete_targets, region,
)


class ConfirmatoryAdaptiveTests(unittest.TestCase):
    def test_n64_lattice_targets(self):
        self.assertEqual(N64_TARGETS, discrete_targets(64))
        self.assertEqual(N64_TARGETS[0], 52 / 64)
        self.assertEqual(N64_TARGETS[-1], 60 / 64)

    def test_checkpoint_path_is_deterministic_and_phase_specific(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d)
            self.assertEqual(checkpoint_path(p, "r", 64, 52 / 64), checkpoint_path(p, "r", 64, 52 / 64))
            self.assertNotEqual(checkpoint_path(p, "r", 64, 52 / 64, "screen"), checkpoint_path(p, "r", 64, 52 / 64, "strong"))

    def test_regions_are_diagnostic_only(self):
        self.assertEqual(region(0.8125), "[0.80,0.85)")
        self.assertIsNone(region(0.95))

    def test_checkpoint_resume_marker(self):
        with tempfile.TemporaryDirectory() as d:
            p = checkpoint_path(Path(d), "r", 64, 52 / 64)
            p.parent.mkdir(parents=True)
            p.write_text(json.dumps({"status": "COMPLETE"}), encoding="utf-8")
            self.assertEqual(json.loads(p.read_text(encoding="utf-8"))["status"], "COMPLETE")


if __name__ == "__main__":
    unittest.main()
