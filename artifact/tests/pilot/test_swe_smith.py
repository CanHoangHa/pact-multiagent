import json
from pathlib import Path
import unittest

from artifact.src.pilot import p0, swe_smith
from artifact.src.pilot.adapters import local_git as p0_adapter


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

    def test_builds_valid_source_aware_p0_config_without_bug_patch(self):
        config = swe_smith.config_from_rows([self.row], self.template, self.footprints,
                                            "SWE-bench/SWE-smith", "revision-123", "train")
        task = config["tasks"][0]
        self.assertEqual(task["source"]["kind"], "swe_smith")
        self.assertEqual(task["source"]["bug_patch_paths"], ["src/calc.py"])
        self.assertEqual(len(p0.run_plan(config)), 4)
        serialized = json.dumps(config)
        self.assertNotIn("index 111..222", serialized)
        self.assertNotIn("--- a/src/calc.py", serialized)

    def test_local_git_adapter_rejects_swe_smith_before_materialization(self):
        config = swe_smith.config_from_rows([self.row], self.template, self.footprints,
                                            "SWE-bench/SWE-smith", "revision-123", "train")
        request = p0.run_plan(config)[0]
        adapter_config = p0_adapter.validate_adapter_config(p0_adapter.sample_config(), Path.cwd())
        with self.assertRaisesRegex(p0_adapter.AdapterError, "adapters/swe_smith.py"):
            p0_adapter.execute(request, adapter_config)

    def test_requires_a_footprint_plan_for_every_selected_instance(self):
        with self.assertRaisesRegex(p0.P0Error, "Missing footprint plan"):
            swe_smith.config_from_rows([self.row], self.template, {},
                                       "SWE-bench/SWE-smith", "revision-123", "train")

    def test_inspect_counts_rows_without_problem_statements_as_ineligible(self):
        incomplete = dict(self.row, instance_id="demo_repo.combine_file__missing", problem_statement="")

        summary = swe_smith.inspect_rows(
            [incomplete, self.row], "SWE-bench/SWE-smith-py", "revision-123", "train")

        self.assertEqual(summary["rows"], 2)
        self.assertEqual(summary["eligible_rows"], 1)
        self.assertEqual(summary["excluded_rows"], 1)
        self.assertEqual(summary["excluded_by_reason"], {"missing_problem_statement": 1})
        self.assertEqual(summary["excluded_sample_instance_ids"], [incomplete["instance_id"]])
        self.assertEqual(summary["sample"][0]["instance_id"], self.row["instance_id"])

    def test_build_config_still_rejects_rows_without_problem_statements(self):
        incomplete = dict(self.row, problem_statement="")

        with self.assertRaisesRegex(p0.P0Error, "problem_statement must be a nonempty string"):
            swe_smith.config_from_rows([incomplete], self.template, self.footprints,
                                       "SWE-bench/SWE-smith-py", "revision-123", "train")


if __name__ == "__main__":
    unittest.main()
