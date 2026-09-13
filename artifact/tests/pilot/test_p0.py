import argparse
import contextlib
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from pact_artifact.pilot import p0


class P0RunnerTests(unittest.TestCase):
    def arguments(self, **changes):
        values = {"demo": True, "config": None, "mock": True, "adapter": None,
                  "adapter_timeout": 10, "output": None, "resume": False,
                  "continue_on_invalid": False}
        values.update(changes)
        return argparse.Namespace(**values)

    def test_mock_journal_is_synthetic_and_resumes_without_replaying(self):
        with tempfile.TemporaryDirectory(prefix="p0-runner-test-") as temporary:
            output = Path(temporary) / "nested" / "p0.jsonl"
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                p0.run_study(self.arguments(output=output))
            rows = p0.read_records(output)
            self.assertEqual(len(rows), 6)
            self.assertTrue(all(row["data_kind"] == "synthetic" and row["backend"] == "mock" for row in rows))
            original = output.read_bytes()
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                p0.run_study(self.arguments(output=output, resume=True))
            self.assertEqual(output.read_bytes(), original)
            summary = p0.summarize(output)
            self.assertIn("SYNTHETIC", summary["interpretation"])
            self.assertTrue(all("realized_file_count_mean" in group for group in summary["groups"]))
            self.assertTrue(all("larger_scope_success_gain_count" in pair
                                for pair in summary["paired_by_task"]))

    def test_rejects_footprints_that_do_not_vary_a_single_size_ladder(self):
        config = p0.demo_config()
        config["tasks"][0]["footprints"][1]["allowed_write_paths"] = ["src/other.py"]
        with self.assertRaisesRegex(p0.P0Error, "strictly nested size ladder"):
            p0.validate_config(config)

    def test_adapter_config_bytes_are_part_of_resume_fingerprint(self):
        with tempfile.TemporaryDirectory(prefix="p0-adapter-hash-test-") as temporary:
            root = Path(temporary)
            adapter = root / "adapter.py"
            adapter.write_text(
                "import json\nprint(json.dumps({'status':'completed','actual_write_paths':['src/calc.py',],"
                "'task_test_passed':True,'full_suite_passed':True,'tokens_used':1,'tool_calls':1,"
                "'artifacts':{'patch_path':None,'log_path':None,'test_report_path':None},'error':None}))\n",
                encoding="utf-8",
            )
            adapter_config = root / "adapter-config.json"
            adapter_config.write_text('{"driver_version":"one"}', encoding="utf-8")
            config = p0.demo_config()
            config.update(data_kind="real", study_id="real-fixture")
            config["agent"] = {"name": "fixture", "model": "fixture", "prompt_version": "v1"}
            config["seeds"] = [11]
            task = config["tasks"][0]
            task.update(repo_path=str(root), base_commit="0" * 40, environment_id="fixture")
            config_path = root / "real.json"
            config_path.write_text(json.dumps(config), encoding="utf-8")
            output = root / "results.jsonl"
            args = self.arguments(demo=False, config=str(config_path), mock=False, adapter=str(adapter),
                                  adapter_timeout=120, output=output)
            with patch.dict(os.environ, {"P0_ADAPTER_CONFIG": str(adapter_config)}, clear=False), \
                    contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                p0.run_study(args)
            self.assertTrue(all(row["data_kind"] == "real" for row in p0.read_records(output)))
            adapter_config.write_text('{"driver_version":"two"}', encoding="utf-8")
            args.resume = True
            with patch.dict(os.environ, {"P0_ADAPTER_CONFIG": str(adapter_config)}, clear=False), \
                    contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                with self.assertRaisesRegex(p0.P0Error, "changed"):
                    p0.run_study(args)

    def test_stops_after_first_invalid_adapter_run(self):
        with tempfile.TemporaryDirectory(prefix="p0-fail-fast-test-") as temporary:
            root = Path(temporary)
            adapter = root / "adapter.py"
            adapter.write_text(
                "import json\nprint(json.dumps({'status':'environment_error',"
                "'actual_write_paths':None,'task_test_passed':None,'full_suite_passed':None,"
                "'tokens_used':None,'tool_calls':None,'artifacts':{'patch_path':None,"
                "'log_path':None,'test_report_path':None},'error':'docker unavailable'}))\n",
                encoding="utf-8",
            )
            adapter_config = root / "adapter-config.json"
            adapter_config.write_text('{"driver":"fixture"}', encoding="utf-8")
            config = p0.demo_config()
            config.update(data_kind="real", study_id="invalid-fixture")
            config["agent"] = {"name": "fixture", "model": "fixture", "prompt_version": "v1"}
            task = config["tasks"][0]
            task.update(repo_path=str(root), base_commit="0" * 40, environment_id="fixture")
            config_path = root / "real.json"
            config_path.write_text(json.dumps(config), encoding="utf-8")
            output = root / "results.jsonl"
            args = self.arguments(demo=False, config=str(config_path), mock=False,
                                  adapter=str(adapter), adapter_timeout=120, output=output)
            with patch.dict(os.environ, {"P0_ADAPTER_CONFIG": str(adapter_config)}, clear=False), \
                    contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                with self.assertRaisesRegex(p0.P0Error, "Stopped after invalid run"):
                    p0.run_study(args)
            rows = p0.read_records(output)
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["assessment"]["status"], "environment_error")


if __name__ == "__main__":
    unittest.main()
