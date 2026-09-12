"""Synthetic integration tests; these do not measure an LLM or establish P0."""

import copy
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

from artifact.src.pilot import p0
from artifact.src.pilot.adapters import local_git as p0_adapter


@unittest.skipUnless(shutil.which("git"), "Git is needed for adapter integration tests")
class AdapterIntegration(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="p0-adapter-test-")
        self.root = Path(self.temporary.name).resolve()
        self.assertTrue(self.root.is_relative_to(Path(tempfile.gettempdir()).resolve()))
        self.addCleanup(self.temporary.cleanup)
        self.repo = self.root / "repo"
        self.repo.mkdir()
        self.git("init", "--quiet")
        self.git("config", "user.email", "synthetic-test@example.invalid")
        self.git("config", "user.name", "P0 Synthetic Test")
        (self.repo / "calc.py").write_text("def add(a, b): return a - b\n", encoding="utf-8")
        (self.repo / "helper.py").write_text("VALUE = 1\n", encoding="utf-8")
        (self.repo / "tests").mkdir()
        (self.repo / "tests" / "oracle.txt").write_text("immutable evaluation helper", encoding="utf-8")
        self.git("add", ".")
        self.git("-c", "core.hooksPath=" + str(self.root / "empty-hooks"),
                 "commit", "--quiet", "-m", "Synthetic failing task")
        self.commit = self.git("rev-parse", "HEAD").strip()
        # A dirty source checkout is deliberately different from the requested commit.
        (self.repo / "calc.py").write_text("LOCAL_DIRTY_SOURCE = True\n", encoding="utf-8")
        (self.repo / "untracked.txt").write_text("do not touch", encoding="utf-8")
        self.source_status = self.git("status", "--porcelain")
        self.driver = self.root / "driver.py"
        self.config = p0_adapter.sample_config()
        self.config.update(artifacts_root=str(self.root / "artifacts"),
                           driver_command=[sys.executable, str(self.driver)])
        self.config["environments"]["python-local-v1"]["test_timeout_seconds"] = 5
        self.request = p0.run_plan(p0.demo_config())[0]
        self.request["run_id"] = "synthetic-integration"
        self.request["task"].update(
            repo_path=str(self.repo), base_commit=self.commit, environment_id="python-local-v1",
            task_test_command=[sys.executable, "-c",
                               "from pathlib import Path; import calc; "
                               "Path('task_marker').write_text('x'); assert calc.add(2, 3) == 5"],
            full_test_command=[sys.executable, "-c",
                               "from pathlib import Path; import calc; "
                               "assert not Path('task_marker').exists(); assert calc.add(-2, 3) == 1"],
            footprints=[{"footprint_id": "narrow", "allowed_write_paths": ["calc.py"], "rationale": "Synthetic"},
                        {"footprint_id": "wide", "allowed_write_paths": ["calc.py", "helper.py"],
                         "rationale": "Synthetic"}],
        )
        self.request["footprint"] = self.request["task"]["footprints"][0]
        self.request["budget"] = {"timeout_seconds": 5, "max_tokens": 2000}
        self.write_driver([{"path": "calc.py", "content": "def add(a, b): return a + b\n"}])

    def git(self, *arguments):
        return subprocess.check_output(["git", "-C", str(self.repo), *arguments],
                                       text=True, encoding="utf-8", stderr=subprocess.STDOUT)

    def write_driver(self, edits, tokens=123, status="completed"):
        response = {"status": status, "edits": edits, "tokens_used": tokens, "tool_calls": 1}
        self.driver.write_text(
            "import json, sys\n"
            "request = json.load(sys.stdin)\n"
            "assert request['request']['data_kind'] == 'synthetic'\n"
            "assert 'repo_path' not in request['request']['task']\n"
            "assert request['files']['calc.py'] == 'def add(a, b): return a - b\\n'\n"
            "assert 'untracked.txt' not in request['files']\n"
            f"print({json.dumps(response)!r})\n", encoding="utf-8")

    def run_adapter(self, request=None):
        configuration = p0_adapter.validate_adapter_config(copy.deepcopy(self.config), self.root)
        observation = p0_adapter.execute(request or self.request, configuration)
        p0.validate_observation(observation)
        return observation

    def test_exact_commit_independent_evaluations_and_artifacts(self):
        obs = self.run_adapter()
        self.assertEqual(obs["status"], "completed", obs)
        self.assertTrue(obs["task_test_passed"])
        self.assertTrue(obs["full_suite_passed"])
        self.assertEqual(obs["actual_write_paths"], ["calc.py"])
        self.assertIn("+def add(a, b): return a + b", Path(obs["artifacts"]["patch_path"]).read_text())
        report = json.loads(Path(obs["artifacts"]["test_report_path"]).read_text())
        self.assertNotEqual(report["baseline"]["exit_code"], 0)
        self.assertEqual(report["task"]["exit_code"], 0)
        self.assertEqual(report["full_suite"]["exit_code"], 0)
        self.assertEqual(self.git("status", "--porcelain"), self.source_status)
        self.assertEqual((self.repo / "calc.py").read_text(), "LOCAL_DIRTY_SOURCE = True\n")

    def test_invalid_proposal_is_atomic_and_not_a_task_failure(self):
        for bad_path in ("helper.py", "../outside.py", ".git/config"):
            with self.subTest(path=bad_path):
                self.write_driver([{"path": "calc.py", "content": "valid proposal"},
                                   {"path": bad_path, "content": "forbidden"}])
                obs = self.run_adapter()
                self.assertEqual(obs["status"], "footprint_violation", obs)
                self.assertEqual(obs["actual_write_paths"], [])
                self.assertFalse(p0.assess(obs, ["calc.py"], 2000)["valid_for_analysis"])

    def test_tests_cannot_be_edited_even_when_allowlisted(self):
        self.request["footprint"]["allowed_write_paths"].append("tests/oracle.txt")
        self.write_driver([{"path": "tests/oracle.txt", "content": "weakened oracle"}])
        obs = self.run_adapter()
        self.assertEqual(obs["status"], "footprint_violation", obs)
        self.assertEqual(obs["actual_write_paths"], [])

    def test_full_suite_runs_even_after_task_failure(self):
        self.write_driver([])
        obs = self.run_adapter()
        self.assertEqual(obs["status"], "completed", obs)
        self.assertFalse(obs["task_test_passed"])
        self.assertFalse(obs["full_suite_passed"])
        report = json.loads(Path(obs["artifacts"]["test_report_path"]).read_text())
        self.assertIsNotNone(report["full_suite"])

    def test_token_overage_does_not_apply_patch(self):
        self.write_driver([{"path": "calc.py", "content": "def add(a, b): return a + b\n"}], tokens=2001)
        obs = self.run_adapter()
        self.assertEqual(obs["status"], "budget_exceeded", obs)
        self.assertEqual(obs["actual_write_paths"], [])

    def test_setup_error_is_invalid(self):
        self.config["environments"]["python-local-v1"]["setup_commands"] = [
            [sys.executable, "-c", "raise SystemExit(4)"]]
        obs = self.run_adapter()
        self.assertEqual(obs["status"], "environment_error", obs)
        self.assertIsNone(obs["task_test_passed"])
        self.assertFalse(p0.assess(obs, ["calc.py"], 2000)["valid_for_analysis"])

    def test_artifact_directory_cannot_modify_source_checkout(self):
        self.config["artifacts_root"] = str(self.repo / "generated-artifacts")
        with self.assertRaisesRegex(p0_adapter.AdapterError, "outside the source repository"):
            self.run_adapter()
        self.assertFalse((self.repo / "generated-artifacts").exists())

    def test_allowed_creation_and_deletion_are_recorded(self):
        self.request["footprint"]["allowed_write_paths"].extend(["helper.py", "new_module.py"])
        self.write_driver([{"path": "calc.py", "content": "def add(a, b): return a + b\n"},
                           {"path": "helper.py", "content": None},
                           {"path": "new_module.py", "content": "VALUE = 2\n"}])
        obs = self.run_adapter()
        self.assertEqual(obs["status"], "completed", obs)
        self.assertEqual(obs["actual_write_paths"], ["calc.py", "helper.py", "new_module.py"])
        workspace = Path(obs["artifacts"]["log_path"]).parent / "task"
        self.assertFalse((workspace / "helper.py").exists())
        self.assertTrue((workspace / "new_module.py").is_file())
        self.assertTrue((self.repo / "helper.py").exists())

    def test_case_alias_of_existing_source_is_rejected(self):
        self.request["footprint"]["allowed_write_paths"] = ["Calc.py"]
        self.write_driver([{"path": "Calc.py", "content": "def add(a, b): return a + b\n"}])
        obs = self.run_adapter()
        self.assertEqual(obs["status"], "footprint_violation", obs)

    def test_source_symlinks_are_rejected_without_following_them(self):
        link_blob = subprocess.check_output(["git", "-C", str(self.repo), "hash-object", "-w", "--stdin"],
                                            input=b"../outside.py\n").decode("ascii").strip()
        self.git("update-index", "--add", "--cacheinfo", "120000," + link_blob + ",link.py")
        self.git("-c", "core.hooksPath=" + str(self.root / "empty-hooks"),
                 "commit", "--quiet", "-m", "Synthetic symlink entry")
        self.request["task"]["base_commit"] = self.git("rev-parse", "HEAD").strip()
        obs = self.run_adapter()
        self.assertEqual(obs["status"], "environment_error", obs)
        self.assertIn("symlinks/submodules", obs["error"])

    def test_timeout_kills_descendants(self):
        sentinel = self.root / "orphan_wrote.txt"
        child = "import time; from pathlib import Path; time.sleep(2); Path(" + repr(str(sentinel)) + ").write_text('orphan')"
        self.driver.write_text("import subprocess, sys, time\n"
                               f"subprocess.Popen([sys.executable, '-c', {child!r}])\n"
                               "time.sleep(10)\n", encoding="utf-8")
        self.request["budget"]["timeout_seconds"] = 1
        obs = self.run_adapter()
        self.assertEqual(obs["status"], "timeout", obs)
        self.assertEqual(obs["actual_write_paths"], [])
        time.sleep(2.2)
        self.assertFalse(sentinel.exists(), "Driver descendant survived its parent's timeout")

    def test_stdio_contract(self):
        path = self.root / "config.json"
        path.write_text(json.dumps(self.config), encoding="utf-8")
        env = dict(os.environ, P0_ADAPTER_CONFIG=str(path))
        response = subprocess.run([sys.executable, str(Path(p0_adapter.__file__).resolve())],
                                  input=json.dumps(self.request), text=True, encoding="utf-8",
                                  capture_output=True, env=env, timeout=30, check=True)
        obs = p0.validate_observation(json.loads(response.stdout))
        self.assertEqual(obs["status"], "completed", obs)
        self.assertEqual(response.stderr, "")


if __name__ == "__main__":
    unittest.main()
