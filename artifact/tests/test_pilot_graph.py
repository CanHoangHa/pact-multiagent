import unittest

from pact_artifact.data.mergebench_v2.pilot_graph import (
    FEATURE_NAMES,
    build_pair_features,
    fit_discovery_formula,
    score_pair,
    simplex_weights,
)


class PilotGraphTests(unittest.TestCase):
    def test_pair_features_keep_support_for_each_evidence_family(self):
        features = build_pair_features(
            {"a.py", "b.py"}, {"b.py", "c.py"},
            import_edges=2, call_edges=None, cochange_count=3,
            tests_left={"t1"}, tests_right={"t1", "t2"},
        )
        self.assertAlmostEqual(features["direct_overlap_jaccard"], 1 / 3)
        self.assertIsNone(features["import_call_density"])
        self.assertEqual(features["shared_test_coverage_jaccard"], 0.5)

    def test_missing_features_are_masked_not_treated_as_zero(self):
        features = {"direct_overlap_jaccard": 1.0, "import_call_density": None, "cochange_log1p": 0.5, "shared_test_coverage_jaccard": None}
        scored = score_pair(features, {name: 0.25 for name in FEATURE_NAMES})
        self.assertAlmostEqual(scored["score"], 0.75)
        self.assertEqual(scored["support_mask"], {"direct_overlap_jaccard": True, "import_call_density": False, "cochange_log1p": True, "shared_test_coverage_jaccard": False})

    def test_simplex_weights_are_deterministic_and_normalized(self):
        weights = list(simplex_weights(step=0.5))
        self.assertTrue(weights)
        self.assertTrue(all(abs(sum(item.values()) - 1.0) < 1e-9 for item in weights))
        self.assertEqual(weights, list(simplex_weights(step=0.5)))

    def test_discovery_formula_uses_repository_grouping(self):
        rows = []
        for repo, direct, label in (("r1", 1.0, 1), ("r2", 0.0, 0), ("r3", 1.0, 1)):
            rows.append({"repository_uid": repo, "label": label, "features": {name: (direct if name == "direct_overlap_jaccard" else 0.0) for name in FEATURE_NAMES}})
        result = fit_discovery_formula(rows, simplex_step=1.0)
        self.assertEqual(result["evaluation_unit"], "repository_grouped")
        self.assertEqual(sum(result["weights"].values()), 1.0)
        self.assertIn("auprc", result)


if __name__ == "__main__":
    unittest.main()
