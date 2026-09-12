#!/usr/bin/env python3
"""Patch-producing P0 driver backed by Codex CLI with ChatGPT authentication.

The SWE-smith adapter starts this program as a subprocess and sends one
``DriverInput`` JSON object on stdin.  This driver calls ``codex exec`` once,
asks for a schema-constrained exact search/replace plan, validates that plan,
and returns the shared ``DriverResponse`` protocol from ``drivers/protocol.py``.

The driver deliberately requires ``codex login`` with ChatGPT.  It removes
``OPENAI_API_KEY`` from the child environment so a P0 run cannot silently use
usage-based API billing.  Codex usage still consumes the limits or credits of
the signed-in ChatGPT plan.

Codex CLI does not expose a sampling-seed option.  The requested P0 seed is
therefore included as a stable run label in the prompt, but exact replay is not
guaranteed by the provider.  Keep the same seed labels and all other settings
across footprint conditions.
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
from typing import Literal, Sequence, cast

if __package__:
    from . import protocol as patch_protocol
    from ..p0_types import DriverInput, DriverResponse
else:  # Direct execution by absolute script path.
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from pilot.drivers import protocol as patch_protocol
    from pilot.p0_types import DriverInput, DriverResponse


class CodexDriverError(ValueError):
    """A bad request, Codex invocation, auth method, or event stream."""


ReasoningEffort = Literal["minimal", "low", "medium", "high", "xhigh"]


@dataclass(frozen=True)
class Settings:
    """Provider settings fixed across every footprint in one P0 study."""

    codex_command: str
    reasoning_effort: ReasoningEffort
    max_prompt_bytes: int
    auth_check_timeout_seconds: float
    check_only: bool = False
    login_only: bool = False


@dataclass(frozen=True)
class CodexUsage:
    """Token and tool-call totals extracted from Codex JSONL events."""

    tokens_used: int
    tool_calls: int


@dataclass(frozen=True)
class CodexDriver:
    """Codex CLI implementation of the provider-neutral ``Driver`` interface."""

    settings: Settings

    def generate(self, driver_input: DriverInput) -> DriverResponse:
        """Generate one validated edit response through a logged-in Codex CLI."""
        return call_codex(driver_input, self.settings)


def require(condition: object, message: str) -> None:
    """Raise a concise error when an external value violates the contract."""
    if not condition:
        raise CodexDriverError(message)


def child_environment() -> dict[str, str]:
    """Inherit local auth while preventing an API key billing fallback."""
    environment = os.environ.copy()
    environment.pop("OPENAI_API_KEY", None)
    return environment


def discover_codex_command(requested: str | None) -> str:
    """Resolve Codex from PATH or the versioned Codex Desktop installation."""
    if requested:
        direct = Path(requested).expanduser()
        if direct.is_file():
            return str(direct.resolve())
        on_path = shutil.which(requested)
        require(on_path is not None, f"Cannot find Codex executable: {requested}")
        return cast(str, on_path)

    on_path = shutil.which("codex")
    if on_path is not None:
        return on_path
    local_app_data = os.environ.get("LOCALAPPDATA")
    if local_app_data:
        root = Path(local_app_data) / "OpenAI" / "Codex" / "bin"
        candidates = [path for path in root.glob("*/codex.exe") if path.is_file()]
        if candidates:
            return str(max(candidates, key=lambda path: path.stat().st_mtime).resolve())
    raise CodexDriverError(
        "Cannot find Codex CLI in PATH or the Codex Desktop installation")


def login_with_chatgpt(settings: Settings) -> None:
    """Launch Codex's interactive browser login using the discovered executable."""
    try:
        completed = subprocess.run(
            [settings.codex_command, "login"], env=child_environment(), check=False)
    except OSError as exc:
        raise CodexDriverError(f"Cannot launch Codex CLI login: {exc}") from exc
    require(completed.returncode == 0, "Codex CLI login did not complete successfully")


def check_chatgpt_login(settings: Settings, environment: dict[str, str], timeout: float) -> None:
    """Require an active ChatGPT login rather than API-key authentication."""
    try:
        completed = subprocess.run(
            [settings.codex_command, "login", "status"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=environment,
            timeout=timeout,
            check=False,
        )
    except subprocess.TimeoutExpired:
        raise
    except (OSError, subprocess.SubprocessError) as exc:
        raise CodexDriverError(f"Cannot check Codex CLI login: {exc}") from exc
    status = (completed.stdout + "\n" + completed.stderr).strip()
    require(completed.returncode == 0,
            f"Codex CLI is not logged in with ChatGPT: {status or 'no status output'}")
    normalized = status.casefold()
    require("logged in" in normalized and "chatgpt" in normalized,
            "Codex CLI must use 'Sign in with ChatGPT'; API-key login is refused")


def build_codex_prompt(driver_input: DriverInput) -> str:
    """Build a stable repair prompt containing seed label and curated files."""
    seed = driver_input["request"]["seed"]
    return (
        patch_protocol.SYSTEM_PROMPT
        + "\n\nDo not execute commands or use tools. Analyze only the repository text below."
        + "\nThe P0 run seed label is " + str(seed) + ". Use it only as a stable run label;"
        + " Codex CLI does not provide deterministic sampling seeds.\n\n"
        + patch_protocol.build_prompt(driver_input)
    )


def parse_event_stream(output: str) -> CodexUsage:
    """Validate Codex JSONL and total tokens/tool calls for the completed turn."""
    token_total = 0
    completed_turns = 0
    tool_item_ids: set[str] = set()
    tool_types = {"command_execution", "file_change", "mcp_tool_call", "web_search"}
    for line_number, line in enumerate(output.splitlines(), start=1):
        if not line.strip():
            continue
        value = patch_protocol.parse_json(line, f"Codex event line {line_number}")
        require(isinstance(value, dict), f"Codex event line {line_number} must be an object")
        event = cast(dict[str, object], value)
        event_type = event.get("type")
        require(isinstance(event_type, str),
                f"Codex event line {line_number} has no string type")
        if event_type == "turn.completed":
            usage = event.get("usage")
            require(isinstance(usage, dict), "Codex turn.completed has no usage object")
            usage = cast(dict[str, object], usage)
            input_tokens = usage.get("input_tokens")
            output_tokens = usage.get("output_tokens")
            require(type(input_tokens) is int and cast(int, input_tokens) >= 0,
                    "Codex input_tokens must be a nonnegative integer")
            require(type(output_tokens) is int and cast(int, output_tokens) >= 0,
                    "Codex output_tokens must be a nonnegative integer")
            token_total += cast(int, input_tokens) + cast(int, output_tokens)
            completed_turns += 1
        elif event_type == "turn.failed" or event_type == "error":
            raise CodexDriverError(f"Codex reported {event_type}: {event}")
        elif event_type == "item.completed":
            item = event.get("item")
            if isinstance(item, dict) and item.get("type") in tool_types:
                item_id = item.get("id")
                if isinstance(item_id, str):
                    tool_item_ids.add(item_id)
    require(completed_turns > 0, "Codex event stream has no completed turn usage")
    return CodexUsage(tokens_used=token_total, tool_calls=len(tool_item_ids))


def codex_command(settings: Settings, model: str, schema_path: Path,
                  response_path: Path) -> list[str]:
    """Construct a noninteractive, read-only, ephemeral Codex CLI invocation."""
    return [
        settings.codex_command,
        "-a", "never",
        "exec",
        "--model", model,
        "--sandbox", "read-only",
        "--ephemeral",
        "--ignore-user-config",
        "--ignore-rules",
        "--skip-git-repo-check",
        "--output-schema", str(schema_path),
        "--output-last-message", str(response_path),
        "--json",
        "--color", "never",
        "-c", f'model_reasoning_effort="{settings.reasoning_effort}"',
        "-",
    ]


def call_codex(driver_input: DriverInput, settings: Settings) -> DriverResponse:
    """Call Codex once and translate its structured result to DriverResponse."""
    request = driver_input["request"]
    agent = request["agent"]
    budget = request["budget"]
    model = agent["model"]
    max_tokens = budget["max_tokens"]
    timeout_seconds = budget["timeout_seconds"]
    prompt = build_codex_prompt(driver_input)
    require(len(prompt.encode("utf-8")) <= settings.max_prompt_bytes,
            f"Prompt is above --max-prompt-bytes={settings.max_prompt_bytes}; "
            "curate a smaller read context instead of silently truncating it")

    environment = child_environment()
    deadline = time.monotonic() + timeout_seconds
    try:
        check_chatgpt_login(settings, environment,
                            min(settings.auth_check_timeout_seconds, timeout_seconds))
    except subprocess.TimeoutExpired:
        return {"status": "timeout", "edits": [], "tokens_used": 0, "tool_calls": 0}

    remaining = deadline - time.monotonic()
    if remaining <= 0:
        return {"status": "timeout", "edits": [], "tokens_used": 0, "tool_calls": 0}

    with tempfile.TemporaryDirectory(prefix="p0-codex-") as temporary:
        root = Path(temporary)
        schema_path = root / "edit-schema.json"
        response_path = root / "last-message.json"
        schema_path.write_text(
            json.dumps(patch_protocol.EDIT_SCHEMA, ensure_ascii=False), encoding="utf-8")
        command = codex_command(settings, model, schema_path, response_path)
        try:
            completed = subprocess.run(
                command,
                input=prompt,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                env=environment,
                cwd=root,
                timeout=remaining,
                check=False,
            )
        except subprocess.TimeoutExpired:
            return {"status": "timeout", "edits": [], "tokens_used": 0, "tool_calls": 0}
        except OSError as exc:
            raise CodexDriverError(f"Cannot launch Codex CLI: {exc}") from exc

        require(completed.returncode == 0,
                "Codex CLI failed: " + (completed.stderr.strip() or completed.stdout[-2000:]))
        usage = parse_event_stream(completed.stdout)
        if usage.tokens_used > max_tokens:
            return {"status": "budget_exceeded", "edits": [],
                    "tokens_used": usage.tokens_used, "tool_calls": usage.tool_calls}
        require(response_path.is_file(), "Codex CLI did not write its final response")
        response_text = response_path.read_text(encoding="utf-8")

    try:
        plan = patch_protocol.validate_plan(
            patch_protocol.parse_json(response_text, "Codex final response"))
        edits = patch_protocol.materialize_edits(plan, driver_input)
    except patch_protocol.DriverError as exc:
        print(f"codex_driver: unusable model edit plan; applying no edits: {exc}",
              file=sys.stderr)
        return {"status": "completed", "edits": [],
                "tokens_used": usage.tokens_used, "tool_calls": usage.tool_calls}
    return {"status": "completed", "edits": edits,
            "tokens_used": usage.tokens_used, "tool_calls": usage.tool_calls}


def parse_settings(argv: Sequence[str] | None) -> Settings:
    """Parse Codex settings that must stay fixed throughout the P0 study."""
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--codex-command",
                        help="Executable path/name; auto-detected when omitted")
    parser.add_argument("--reasoning-effort", choices=("minimal", "low", "medium", "high", "xhigh"),
                        default="medium")
    parser.add_argument("--max-prompt-bytes", type=int, default=100000)
    parser.add_argument("--auth-check-timeout-seconds", type=float, default=15)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true",
                      help="Check ChatGPT authentication and exit without reading stdin")
    mode.add_argument("--login", action="store_true",
                      help="Open the interactive ChatGPT login and exit")
    args = parser.parse_args(argv)
    require(args.max_prompt_bytes > 0 and args.auth_check_timeout_seconds > 0,
            "Prompt limit and auth timeout must be positive")
    command = discover_codex_command(args.codex_command)
    return Settings(command, cast(ReasoningEffort, args.reasoning_effort),
                    args.max_prompt_bytes, args.auth_check_timeout_seconds,
                    args.check, args.login)


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entry point: check auth or translate DriverInput to DriverResponse."""
    try:
        settings = parse_settings(argv)
        if settings.login_only:
            login_with_chatgpt(settings)
            return 0
        if settings.check_only:
            check_chatgpt_login(settings, child_environment(),
                                settings.auth_check_timeout_seconds)
            print(json.dumps({"valid": True, "authentication": "ChatGPT"}))
            return 0
        driver_input = patch_protocol.parse_input(
            patch_protocol.parse_json(sys.stdin.read(), "driver stdin"))
        result = CodexDriver(settings).generate(driver_input)
        print(json.dumps(result, ensure_ascii=False, allow_nan=False))
        return 0
    except (CodexDriverError, patch_protocol.DriverError, UnicodeError, OSError) as exc:
        print(f"codex_driver: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    if hasattr(sys.stdin, "reconfigure"):
        sys.stdin.reconfigure(encoding="utf-8", errors="strict")
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="strict")
    raise SystemExit(main())
