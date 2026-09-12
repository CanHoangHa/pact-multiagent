import json
import os
from pathlib import Path
import subprocess
import unittest
from unittest.mock import patch

from artifact.src.pilot.drivers import codex as codex_driver


class CodexDriverTests(unittest.TestCase):
    def setUp(self):
        self.input = {
            "protocol_version": 1,
            "request": {
                "run_id": "run-1", "seed": 11, "data_kind": "real",
                "task": {"task_id": "task-1", "repo_id": "repo-1",
                         "base_commit": "a" * 40, "prompt": "Fix add()."},
                "footprint": {"footprint_id": "narrow",
                              "allowed_write_paths": ["calc.py"],
                              "rationale": "small scope"},
                "agent": {"name": "codex-cli", "model": "gpt-5.6-luna",
                          "prompt_version": "p0-codex-cli-json-v1"},
                "budget": {"timeout_seconds": 60, "max_tokens": 500},
            },
            "files": {"calc.py": "def add(a, b): return a - b\n",
                      "README.md": "Example repository\n"},
            "binary_files": ["logo.png"],
        }
        self.settings = codex_driver.Settings("codex", "medium", 100000, 5)

    @staticmethod
    def login_result(text="Logged in using ChatGPT"):
        return subprocess.CompletedProcess(["codex", "login", "status"], 0, text, "")

    @staticmethod
    def exec_result(command, patches, input_tokens=100, output_tokens=20):
        output = Path(command[command.index("--output-last-message") + 1])
        output.write_text(json.dumps({"patches": patches}), encoding="utf-8")
        events = "\n".join([
            json.dumps({"type": "thread.started", "thread_id": "thread-1"}),
            json.dumps({"type": "item.completed", "item": {
                "id": "message-1", "type": "agent_message", "text": "done"}}),
            json.dumps({"type": "turn.completed", "usage": {
                "input_tokens": input_tokens, "cached_input_tokens": 0,
                "output_tokens": output_tokens, "reasoning_output_tokens": 5}}),
        ])
        return subprocess.CompletedProcess(command, 0, events, "")

    @patch("artifact.src.pilot.drivers.codex.subprocess.run")
    def test_translates_structured_patch_and_uses_safe_cli_flags(self, mocked_run):
        commands = []

        def run(command, **kwargs):
            commands.append((command, kwargs))
            if command[1:3] == ["login", "status"]:
                return self.login_result()
            return self.exec_result(command, [
                {"path": "calc.py", "search": "return a - b", "replace": "return a + b"}])

        mocked_run.side_effect = run
        parsed = codex_driver.patch_protocol.parse_input(self.input)
        result = codex_driver.call_codex(parsed, self.settings)

        self.assertEqual(result["status"], "completed")
        self.assertEqual(result["tokens_used"], 120)
        self.assertEqual(result["edits"][0]["path"], "calc.py")
        command, options = commands[1]
        self.assertIn("--ephemeral", command)
        self.assertIn("--ignore-user-config", command)
        self.assertEqual(command[command.index("--sandbox") + 1], "read-only")
        self.assertEqual(command[command.index("--model") + 1], "gpt-5.6-luna")
        self.assertIn("seed label is 11", options["input"])
        self.assertNotIn("OPENAI_API_KEY", options["env"])

    @patch("artifact.src.pilot.drivers.codex.subprocess.run")
    def test_refuses_api_key_login(self, mocked_run):
        mocked_run.return_value = subprocess.CompletedProcess(
            ["codex", "login", "status"], 0, "Logged in using an API key", "")
        parsed = codex_driver.patch_protocol.parse_input(self.input)
        with self.assertRaisesRegex(codex_driver.CodexDriverError, "Sign in with ChatGPT"):
            codex_driver.call_codex(parsed, self.settings)

    @patch("artifact.src.pilot.drivers.codex.subprocess.run")
    def test_rejects_result_above_total_token_budget(self, mocked_run):
        def run(command, **_kwargs):
            if command[1:3] == ["login", "status"]:
                return self.login_result()
            return self.exec_result(command, [], input_tokens=480, output_tokens=30)

        mocked_run.side_effect = run
        parsed = codex_driver.patch_protocol.parse_input(self.input)
        result = codex_driver.call_codex(parsed, self.settings)
        self.assertEqual(result, {"status": "budget_exceeded", "edits": [],
                                  "tokens_used": 510, "tool_calls": 0})

    @patch("artifact.src.pilot.drivers.codex.subprocess.run")
    def test_maps_codex_timeout_to_driver_timeout(self, mocked_run):
        mocked_run.side_effect = [self.login_result(), subprocess.TimeoutExpired("codex", 60)]
        parsed = codex_driver.patch_protocol.parse_input(self.input)
        result = codex_driver.call_codex(parsed, self.settings)
        self.assertEqual(result, {"status": "timeout", "edits": [],
                                  "tokens_used": 0, "tool_calls": 0})

    @patch("artifact.src.pilot.drivers.codex.subprocess.run",
           side_effect=subprocess.TimeoutExpired("codex login status", 5))
    def test_maps_login_timeout_to_driver_timeout(self, _mocked_run):
        parsed = codex_driver.patch_protocol.parse_input(self.input)
        result = codex_driver.call_codex(parsed, self.settings)
        self.assertEqual(result, {"status": "timeout", "edits": [],
                                  "tokens_used": 0, "tool_calls": 0})

    def test_counts_tool_items_once(self):
        events = "\n".join([
            json.dumps({"type": "item.completed", "item": {
                "id": "tool-1", "type": "command_execution"}}),
            json.dumps({"type": "item.completed", "item": {
                "id": "tool-1", "type": "command_execution"}}),
            json.dumps({"type": "turn.completed", "usage": {
                "input_tokens": 30, "output_tokens": 7}}),
        ])
        usage = codex_driver.parse_event_stream(events)
        self.assertEqual(usage, codex_driver.CodexUsage(tokens_used=37, tool_calls=1))

    @patch("artifact.src.pilot.drivers.codex.shutil.which", return_value=None)
    def test_discovers_versioned_codex_desktop_executable(self, _mocked_which):
        with self.subTest("Codex Desktop fallback"):
            from tempfile import TemporaryDirectory
            with TemporaryDirectory() as temporary:
                executable = Path(temporary) / "OpenAI" / "Codex" / "bin" / "version" / "codex.exe"
                executable.parent.mkdir(parents=True)
                executable.write_bytes(b"")
                with patch.dict(os.environ, {"LOCALAPPDATA": temporary}):
                    self.assertEqual(codex_driver.discover_codex_command(None),
                                     str(executable.resolve()))


if __name__ == "__main__":
    unittest.main()
