import pytest

pytest.importorskip("pandas", reason="needs the `data` extra: pip install -e '.[data]'")
pytest.importorskip("pyarrow", reason="needs the `data` extra: pip install -e '.[data]'")

pytestmark = pytest.mark.requires_data

import unittest

from pact_artifact.data.benchmark.concurrent_swe.population_sensitivity import (
    N_LEVELS, REGIONS, lattice_targets, _resample,
)


class PopulationSensitivityTests(unittest.TestCase):
    def test_population_lattices_are_attainable(self):
        self.assertEqual(lattice_targets(4, 0.45, 0.55), (0.5,))
        self.assertEqual(lattice_targets(64, 0.95, 1.0, True)[-1], 1.0)

    def test_resampling_is_deterministic_and_stratified(self):
        strata = {s: [f"{s}-{i}" for i in range(43)] for s in ("SMALL", "MEDIUM", "LARGE")}
        support = {(r, reg, n): True for r in sum(strata.values(), []) for reg in REGIONS for n in N_LEVELS}
        a = _resample(support, strata, reps=3)
        b = _resample(support, strata, reps=3)
        self.assertEqual(a, b)
        self.assertTrue(all((r["small_count"], r["medium_count"], r["large_count"]) == (21, 21, 22) for r in a))

    def test_resampling_uses_boolean_support(self):
        strata = {s: [f"{s}-{i}" for i in range(43)] for s in ("SMALL", "MEDIUM", "LARGE")}
        support = {(r, reg, n): False for r in sum(strata.values(), []) for reg in REGIONS for n in N_LEVELS}
        rows = _resample(support, strata, reps=2)
        self.assertTrue(all(r[f"{reg}_N{n}_support"] == 0 for r in rows for reg in REGIONS for n in N_LEVELS))


if __name__ == "__main__":
    unittest.main()
