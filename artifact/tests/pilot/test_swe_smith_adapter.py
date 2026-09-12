import hashlib
from pathlib import Path
import tempfile
import unittest

from artifact.src.pilot import p0, swe_smith
from artifact.src.pilot.adapters import local_git as p0_adapter
from artifact.src.pilot.adapters import swe_smith as swe_smith_adapter


class SWEsmithAdapterTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.dataset = self.root / "tasks.parquet"
        self.dataset.write_bytes(b"fixture dataset")
        self.digest = hashlib.sha256(self.dataset.read_bytes()).hexdigest()
        self.config = swe_smith_adapter.sample_config()
        self.config.update({
            "artifacts_root": str(self.root / "artifacts"),
            "dataset_path": str(self.dataset),
            "dataset_sha256": self.digest,
            "driver_command": ["python", "driver.py"],
        })
        self.row = {
            "instance_id": "demo__repo.abcdef12.func_basic__task1234",
            "patch": "diff --git a/src/calc.py b/src/calc.py\n"
                     "index 111..222 100644\n--- a/src/calc.py\n+++ b/src/calc.py\n",
            "FAIL_TO_PASS": ["tests/test_calc.py::test_add"],
            "PASS_TO_PASS": ["tests/test_calc.py::test_subtract"],
            "image_name": "swebench/swesmith.x86_64.demo_1776_repo.abcdef12",
            "repo": "swesmith/demo__repo.abcdef12",
            "problem_statement": "The add function returns the wrong value.",
        }

    def tearDown(self):
        self.temporary.cleanup()

    def test_validates_typed_config_and_resolves_paths(self):
        validated = swe_smith_adapter.validate_config(self.config, self.root)

        self.assertEqual(validated["dataset_path"], str(self.dataset.resolve()))
        self.assertEqual(validated["dataset_sha256"], self.digest)
        self.assertEqual(validated["max_repair_attempts"], 1)
        self.assertEqual(validated["driver_command"],
                         ["python", str((self.root / "driver.py").resolve())])

    def test_rejects_placeholder_dataset_digest(self):
        config = dict(self.config, dataset_sha256="local-download")

        with self.assertRaisesRegex(p0_adapter.AdapterError, "lowercase SHA-256"):
            swe_smith_adapter.validate_config(config, self.root)

    def test_rejects_unsafe_context_path(self):
        config = dict(self.config, context_paths={"task": ["../outside.py"]})

        with self.assertRaisesRegex(p0_adapter.AdapterError, "Invalid file path"):
            swe_smith_adapter.validate_config(config, self.root)

    def test_rejects_invalid_repair_attempt_count(self):
        config = dict(self.config, max_repair_attempts=0)

        with self.assertRaisesRegex(p0_adapter.AdapterError, "max_repair_attempts"):
            swe_smith_adapter.validate_config(config, self.root)

    def test_instance_ref_targets_parent_of_hidden_test_branch_tip(self):
        self.assertEqual(
            swe_smith_adapter.instance_ref(self.row["instance_id"]),
            "refs/remotes/origin/demo__repo.abcdef12.func_basic__task1234^",
        )

    def test_container_names_are_deterministic_and_stage_specific(self):
        first = swe_smith_adapter.container_name("run-1", "task")

        self.assertEqual(first, swe_smith_adapter.container_name("run-1", "task"))
        self.assertNotEqual(first, swe_smith_adapter.container_name("run-1", "regression"))
        self.assertRegex(first, r"^p0-swesmith-[0-9a-f]{20}$")

    def test_swe_task_edits_use_common_footprint_validation(self):
        source, prompt = swe_smith.source_from_row(
            self.row, "SWE-bench/SWE-smith-py", self.digest, "train")
        task = {
            "task_id": source["instance_id"], "repo_id": source["repo"], "prompt": prompt,
            "reference_footprint_id": "narrow",
            "footprints": [
                {"footprint_id": "narrow", "allowed_write_paths": ["src/calc.py"],
                 "rationale": "one file"},
                {"footprint_id": "wide", "allowed_write_paths": ["src/calc.py", "src/helper.py"],
                 "rationale": "two files"},
            ],
            "source": source,
        }
        config = {"schema_version": 1, "study_id": "adapter-test", "data_kind": "real",
                  "agent": {"name": "fixture", "model": "fixture", "prompt_version": "v1"},
                  "budget": {"timeout_seconds": 30, "max_tokens": 100}, "seeds": [11],
                  "tasks": [task]}
        request = p0.run_plan(p0.validate_config(config))[0]
        snapshot = self.root / "source"
        (snapshot / "src").mkdir(parents=True)
        (snapshot / "src" / "calc.py").write_text("value = 1\n", encoding="utf-8")
        environment = {"setup_commands": [], "setup_timeout_seconds": 1,
                       "test_timeout_seconds": 1, "env": {}, "protected_paths": ["tests"]}

        edits = p0_adapter.validate_edits(
            {"status": "completed", "edits": [{"path": "src/calc.py", "content": "value = 2\n"}],
             "tokens_used": 5, "tool_calls": 0},
            request, snapshot, environment)

        self.assertEqual(edits, [{"path": "src/calc.py", "content": "value = 2\n"}])

    def test_snapshot_and_test_scripts_are_plain_json_protocols(self):
        # Guard against accidentally interpolating task or edit text into a shell command.
        self.assertIn("json.load(sys.stdin)", swe_smith_adapter.TEST_SCRIPT)
        self.assertNotIn("shell=True", swe_smith_adapter.TEST_SCRIPT)
        self.assertIn("json.dump", swe_smith_adapter.SNAPSHOT_SCRIPT)
        self.assertIn("ref[:-1]", swe_smith_adapter.SNAPSHOT_SCRIPT)

    def test_pytest_collection_error_is_a_completed_test_failure(self):
        repository = {"test_command": ["python", "-m", "pytest"],
                      "test_failure_exit_codes": [1, 2, 3, 4, 5]}
        result = {"command": ["python", "-m", "pytest"], "timeout_seconds": 10,
                  "exit_code": 4, "timed_out": False, "launch_error": None,
                  "stdout_path": "stdout", "stderr_path": "stderr", "duration_seconds": 0.1}

        self.assertFalse(swe_smith_adapter.completed_test(result, repository, "FAIL_TO_PASS"))

    def test_repair_prompt_exposes_targets_and_marks_retry(self):
        source, prompt = swe_smith.source_from_row(
            self.row, "SWE-bench/SWE-smith-py", self.digest, "train")
        task = {
            "task_id": source["instance_id"], "repo_id": source["repo"], "prompt": prompt,
            "reference_footprint_id": "narrow",
            "footprints": [{"footprint_id": "narrow",
                            "allowed_write_paths": ["src/calc.py"], "rationale": "one file"}],
            "source": source,
        }

        first = swe_smith_adapter.repair_prompt(task, 1)
        second = swe_smith_adapter.repair_prompt(task, 2, "STDOUT\nassert 2 == 3")

        self.assertIn("tests/test_calc.py::test_add", first)
        self.assertIn("tests/test_calc.py::test_subtract", first)
        self.assertNotIn("REPAIR FEEDBACK", first)
        self.assertIn("REPAIR FEEDBACK", second)
        self.assertIn("assert 2 == 3", second)

    def test_retry_feedback_keeps_the_bounded_output_tail(self):
        stdout = self.root / "task.stdout"
        stderr = self.root / "task.stderr"
        stdout.write_text("old-prefix\n" + "x" * 20 + "\nFAILED final assertion\n",
                          encoding="utf-8")
        stderr.write_text("container diagnostic\n", encoding="utf-8")
        result = {"command": ["pytest"], "timeout_seconds": 10,
                  "exit_code": 1, "timed_out": False, "launch_error": None,
                  "stdout_path": str(stdout), "stderr_path": str(stderr),
                  "duration_seconds": 0.1}

        feedback = swe_smith_adapter.test_feedback(result, limit=45)

        self.assertIn("earlier output truncated", feedback)
        self.assertIn("container diagnostic", feedback)
        self.assertNotIn("old-prefix", feedback)

    def test_cumulative_edits_are_relative_to_original_snapshot(self):
        edits = swe_smith_adapter.cumulative_edits(
            {"src/a.py": "old\n", "src/b.py": "keep\n"},
            {"src/a.py": "new\n"},
            ["src/a.py", "src/b.py"],
        )

        self.assertEqual(edits, [
            {"path": "src/a.py", "content": "new\n"},
            {"path": "src/b.py", "content": None},
        ])

    def test_docker_or_process_exit_remains_an_infrastructure_error(self):
        repository = {"test_command": ["python", "-m", "pytest"],
                      "test_failure_exit_codes": [1, 2, 3, 4, 5]}
        result = {"command": ["python", "-m", "pytest"], "timeout_seconds": 10,
                  "exit_code": 70, "timed_out": False, "launch_error": None,
                  "stdout_path": "stdout", "stderr_path": "stderr", "duration_seconds": 0.1}

        with self.assertRaisesRegex(p0_adapter.AdapterError, "unsupported exit code 70"):
            swe_smith_adapter.completed_test(result, repository, "FAIL_TO_PASS")


if __name__ == "__main__":
    unittest.main()
