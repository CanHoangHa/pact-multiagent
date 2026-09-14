import unittest

from pact_artifact.data.mergebench_v2.pilot_cohort import build_pilot_cohort


class PilotCohortTests(unittest.TestCase):
    def test_cohort_is_deterministic_nested_by_ecosystem_and_bounded(self):
        rows = []
        for ecosystem, partition in (("python", "python/test"), ("java", "java/test"),
                                     ("js_ts", "javascript/test"), ("c_cpp", "cpp/test")):
            for index in range(12):
                rows.append({
                    "repository_uid": f"{ecosystem}-{index}",
                    "repository": f"owner/{ecosystem}-{index}",
                    "partition": partition,
                    "raw_case_count": index,
                    "official_exact_count": index % 3,
                    "artifact_valid": True,
                })

        first = build_pilot_cohort(rows, per_ecosystem=8, discovery_per_ecosystem=6,
                                   heldout_per_ecosystem=2, max_cases_per_repo=8)
        second = build_pilot_cohort(rows, per_ecosystem=8, discovery_per_ecosystem=6,
                                    heldout_per_ecosystem=2, max_cases_per_repo=8)

        self.assertEqual(first, second)
        self.assertEqual(len(first["repositories"]), 32)
        self.assertEqual(len({r["repository_uid"] for r in first["repositories"]}), 32)
        self.assertEqual(sum(r["split"] == "discovery" for r in first["repositories"]), 24)
        self.assertEqual(sum(r["split"] == "held_out" for r in first["repositories"]), 8)
        self.assertTrue(all(r["max_cases"] == 8 for r in first["repositories"]))
        for ecosystem in ("python", "java", "js_ts", "c_cpp"):
            selected = [r for r in first["repositories"] if r["ecosystem"] == ecosystem]
            self.assertEqual(len(selected), 8)
            self.assertEqual(sum(r["split"] == "discovery" for r in selected), 6)


if __name__ == "__main__":
    unittest.main()
