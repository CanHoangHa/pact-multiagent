import json
import unittest
from unittest.mock import patch

from artifact.src.pilot.drivers import ollama as ollama_driver


class FakeResponse:
    def __init__(self, value):
        self.body = json.dumps(value).encode("utf-8")

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def read(self):
        return self.body


class OllamaDriverTests(unittest.TestCase):
    def setUp(self):
        self.input = {
            "protocol_version": 1,
            "request": {
                "run_id": "run-1", "seed": 11, "data_kind": "real",
                "task": {"task_id": "task-1", "repo_id": "repo-1",
                         "base_commit": "a" * 40, "prompt": "Fix add()."},
                "footprint": {"footprint_id": "narrow", "allowed_write_paths": ["calc.py"],
                              "rationale": "small scope"},
                "agent": {"name": "ollama", "model": "qwen2.5-coder:7b",
                          "prompt_version": "p0-v1"},
                "budget": {"timeout_seconds": 60, "max_tokens": 500},
            },
            "files": {"calc.py": "def add(a, b): return a - b\n",
                      "README.md": "Example repository\n"},
            "binary_files": ["logo.png"],
        }
        self.settings = ollama_driver.Settings(
            "http://127.0.0.1:11434/api/generate", 0.2, 32768, 256, 100000, "5m")

    def api_response(self, patches=None, prompt_tokens=100, output_tokens=20):
        return {
            "model": "qwen2.5-coder:7b", "created_at": "2026-01-01T00:00:00Z",
            "response": json.dumps({"patches": patches or []}), "done": True,
            "done_reason": "stop", "context": [], "total_duration": 1, "load_duration": 1,
            "prompt_eval_count": prompt_tokens, "prompt_eval_duration": 1,
            "eval_count": output_tokens, "eval_duration": 1,
        }

    @patch("artifact.src.pilot.drivers.ollama.urlopen")
    def test_translates_request_and_structured_patch(self, mocked_urlopen):
        mocked_urlopen.return_value = FakeResponse(self.api_response([
            {"path": "calc.py", "search": "return a - b", "replace": "return a + b"}]))
        parsed = ollama_driver.parse_input(self.input)
        result = ollama_driver.call_ollama(parsed, self.settings)
        self.assertEqual(result["status"], "completed")
        self.assertEqual(result["tokens_used"], 120)
        self.assertEqual(result["edits"][0]["path"], "calc.py")
        request = mocked_urlopen.call_args.args[0]
        body = json.loads(request.data)
        self.assertEqual(body["model"], "qwen2.5-coder:7b")
        self.assertEqual(body["options"]["seed"], 11)
        self.assertEqual(body["options"]["temperature"], 0.2)
        self.assertIn("README.md", body["prompt"])
        self.assertIn("calc.py", body["prompt"])
        self.assertIsInstance(body["format"], dict)

    @patch("artifact.src.pilot.drivers.ollama.urlopen")
    def test_rejects_patch_when_total_tokens_exceed_budget(self, mocked_urlopen):
        mocked_urlopen.return_value = FakeResponse(self.api_response(
            [{"path": "calc.py", "search": "return a - b", "replace": "return a + b"}],
            prompt_tokens=480, output_tokens=30))
        result = ollama_driver.call_ollama(ollama_driver.parse_input(self.input), self.settings)
        self.assertEqual(result["status"], "budget_exceeded")
        self.assertEqual(result["tokens_used"], 510)
        self.assertEqual(result["edits"], [])

    @patch("artifact.src.pilot.drivers.ollama.urlopen")
    def test_maps_unusable_model_patch_to_completed_noop(self, mocked_urlopen):
        mocked_urlopen.return_value = FakeResponse(self.api_response([
            {"path": "calc.py", "search": "text that is absent", "replace": "replacement"}]))

        result = ollama_driver.call_ollama(ollama_driver.parse_input(self.input), self.settings)

        self.assertEqual(result, {"status": "completed", "edits": [],
                                  "tokens_used": 120, "tool_calls": 0})

    @patch("artifact.src.pilot.drivers.ollama.urlopen", side_effect=TimeoutError())
    def test_maps_http_timeout_to_driver_timeout(self, _):
        result = ollama_driver.call_ollama(ollama_driver.parse_input(self.input), self.settings)
        self.assertEqual(result, {"status": "timeout", "edits": [],
                                  "tokens_used": 0, "tool_calls": 0})

    def test_refuses_silent_prompt_truncation(self):
        settings = ollama_driver.Settings(
            self.settings.url, 0.2, 32768, 256, 10, "5m")
        with self.assertRaisesRegex(ollama_driver.DriverError, "above --max-prompt-bytes"):
            ollama_driver.call_ollama(ollama_driver.parse_input(self.input), settings)

    def test_rejects_ambiguous_search_hunk(self):
        plan = {"patches": [{"path": "calc.py", "search": "a", "replace": "x"}]}
        with self.assertRaisesRegex(ollama_driver.DriverError, "exactly once"):
            ollama_driver.materialize_edits(ollama_driver.validate_plan(plan),
                                            ollama_driver.parse_input(self.input))


if __name__ == "__main__":
    unittest.main()
