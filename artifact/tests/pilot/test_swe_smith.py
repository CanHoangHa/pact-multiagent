import json
from pathlib import Path
import unittest

from artifact.src.pilot import p0, p0_adapter, swe_smith


class SWEsmithManifestTests(unittest.TestCase):
    def setUp(self):
        self.row = {
            "instance_id": "demo_repo.combine_file__abc123",
            "patch": "diff --git a/src/calc.py b/src/calc.py\n"
                     "index 111..222 100644\n"
                     "--- a/src/calc.py\n+++ b/src/calc.py\n",
            "FAIL_TO_PASS": ["tests/test_calc.py::test_add"],
            "PASS_TO_PASS": ["tests/test_calc.py::test_subtract"],
            "image_name": "swesmith/demo_repo:latest",
            "repo": "demo_repo",
            "problem_statement": "The add function returns the wrong value.",
        }
        self.template = {
            "schema_version": 1,
            "study_id": "swe-smith-p0",
            "data_kind": "real",
            "agent": {"name": "fixture", "model": "fixture", "prompt_version": "v1"},
            "budget": {"timeout_seconds": 60, "max_tokens": 1000},
            "seeds": [11, 22],
        }
        self.footprints = {
            self.row["instance_id"]: ("narrow", [
                {"footprint_id": "narrow", "allowed_write_paths": ["src/calc.py"],
                 "rationale": "Gold-patch path, kept out of the agent prompt."},
                {"footprint_id": "wide", "allowed_write_paths": ["src/calc.py", "src/helpers.py"],
                 "rationale": "Candidate broader write scope."},
            ]),
        }

    def test_builds_valid_source_aware_p0_config_without_gold_patch(self):
        config = swe_smith.config_from_rows([self.row], self.template, self.footprints,
                                            "SWE-bench/SWE-smith", "revision-123", "train")
        task = config["tasks"][0]
        self.assertEqual(task["source"]["kind"], "swe_smith")
        self.assertEqual(task["source"]["gold_patch_paths"], ["src/calc.py"])
        self.assertEqual(len(p0.run_plan(config)), 4)
        serialized = json.dumps(config)
        self.assertNotIn("index 111..222", serialized)
        self.assertNotIn("--- a/src/calc.py", serialized)

    def test_local_git_adapter_rejects_swe_smith_before_materialization(self):
        config = swe_smith.config_from_rows([self.row], self.template, self.footprints,
                                            "SWE-bench/SWE-smith", "revision-123", "train")
        request = p0.run_plan(config)[0]
        adapter_config = p0_adapter.validate_adapter_config(p0_adapter.sample_config(), Path.cwd())
        with self.assertRaisesRegex(p0_adapter.AdapterError, "native SWE-smith adapter"):
            p0_adapter.execute(request, adapter_config)

    def test_requires_a_footprint_plan_for_every_selected_instance(self):
        with self.assertRaisesRegex(p0.P0Error, "Missing footprint plan"):
            swe_smith.config_from_rows([self.row], self.template, {},
                                       "SWE-bench/SWE-smith", "revision-123", "train")


if __name__ == "__main__":
    unittest.main()
