#!/usr/bin/env python3
"""Patch-producing P0 driver for a local Ollama server (Python 3.10+).

The adapter starts this file as a subprocess. The driver reads one DriverInput
JSON object from stdin, asks Ollama for small exact search/replace hunks, expands
them to the full-file DriverResponse expected by the adapter, and writes that
JSON object to stdout. Diagnostics go to stderr so stdout remains machine-readable.

Example adapter ``driver_command``::

    ["python", "artifact/src/pilot/drivers/ollama.py",
     "--temperature", "0.2", "--num-ctx", "32768"]

The model name, seed and total token budget come from each P0 request. The driver
sends every UTF-8 file supplied by the adapter; the adapter must keep that read
context constant across footprints. It never receives a checkout path and cannot
directly modify an evaluation workspace.
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass
import json
import socket
import sys
from typing import Sequence, TypedDict, cast
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

if __package__:
    from .protocol import (
        EDIT_SCHEMA, SYSTEM_PROMPT, DriverError, build_prompt, fields,
        materialize_edits, parse_input, parse_json, require, validate_plan,
    )
    from ..p0_types import DriverInput, DriverResponse
else:  # Direct execution by absolute script path.
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from pilot.drivers.protocol import (
        EDIT_SCHEMA, SYSTEM_PROMPT, DriverError, build_prompt, fields,
        materialize_edits, parse_input, parse_json, require, validate_plan,
    )
    from pilot.p0_types import DriverInput, DriverResponse


class OllamaResponse(TypedDict, total=False):
    response: str
    done: bool
    done_reason: str
    prompt_eval_count: int
    eval_count: int
    error: str


@dataclass(frozen=True)
class Settings:
    """Ollama transport and sampling settings fixed across P0 footprints."""

    url: str
    temperature: float
    num_ctx: int
    max_output_tokens: int
    max_prompt_bytes: int
    keep_alive: str


@dataclass(frozen=True)
class OllamaDriver:
    """Ollama implementation of the provider-neutral ``Driver`` interface."""

    settings: Settings

    def generate(self, driver_input: DriverInput) -> DriverResponse:
        """Generate one validated edit response through the local Ollama API."""
        return call_ollama(driver_input, self.settings)


def call_ollama(driver_input: DriverInput, settings: Settings) -> DriverResponse:
    """Call Ollama once and translate its structured response to DriverResponse."""
    request_data = driver_input["request"]
    agent = request_data["agent"]
    budget = request_data["budget"]
    model = agent["model"]
    seed = request_data["seed"]
    max_tokens = budget["max_tokens"]
    timeout_seconds = budget["timeout_seconds"]
    prompt = build_prompt(driver_input)
    prompt_size = len(SYSTEM_PROMPT.encode("utf-8")) + len(prompt.encode("utf-8"))
    require(prompt_size <= settings.max_prompt_bytes,
            f"Prompt is {prompt_size} bytes, above --max-prompt-bytes={settings.max_prompt_bytes}; "
            "curate a smaller repository/task instead of silently truncating context")
    payload = {
        "model": model,
        "system": SYSTEM_PROMPT,
        "prompt": prompt,
        "stream": False,
        "format": EDIT_SCHEMA,
        "keep_alive": settings.keep_alive,
        "options": {
            "temperature": settings.temperature,
            "seed": seed,
            "num_ctx": settings.num_ctx,
            "num_predict": min(settings.max_output_tokens, max_tokens),
        },
    }
    http_request = Request(settings.url, data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                           headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urlopen(http_request, timeout=timeout_seconds) as response:
            body = response.read().decode("utf-8")
    except (TimeoutError, socket.timeout):
        return {"status": "timeout", "edits": [], "tokens_used": 0, "tool_calls": 0}
    except HTTPError as exc:
        detail = exc.read(1024).decode("utf-8", errors="replace")
        raise DriverError(f"Ollama HTTP {exc.code}: {detail}") from exc
    except URLError as exc:
        if isinstance(exc.reason, (TimeoutError, socket.timeout)):
            return {"status": "timeout", "edits": [], "tokens_used": 0, "tool_calls": 0}
        raise DriverError(f"Cannot reach Ollama at {settings.url}: {exc.reason}") from exc
    api = fields(parse_json(body, "Ollama response"),
                 {"model", "created_at", "response", "done", "done_reason", "context",
                  "total_duration", "load_duration", "prompt_eval_count", "prompt_eval_duration",
                  "eval_count", "eval_duration"}, "Ollama response")
    require(api["done"] is True, "Ollama response is not complete")
    for key in ("prompt_eval_count", "eval_count"):
        require(type(api[key]) is int and cast(int, api[key]) >= 0,
                f"Ollama response.{key} must be a nonnegative integer")
    tokens_used = cast(int, api["prompt_eval_count"]) + cast(int, api["eval_count"])
    if tokens_used > max_tokens:
        return {"status": "budget_exceeded", "edits": [],
                "tokens_used": tokens_used, "tool_calls": 0}
    try:
        require(api["done_reason"] != "length", "Ollama stopped at the output-token limit")
        require(isinstance(api["response"], str), "Ollama response.response must be a string")
        plan = validate_plan(parse_json(cast(str, api["response"]), "model response"))
        edits = materialize_edits(plan, driver_input)
    except DriverError as exc:
        # A complete Ollama response with an unusable edit plan is an observed
        # agent outcome. Evaluate it as a no-op instead of dropping the run.
        print(f"ollama_driver: unusable model edit plan; applying no edits: {exc}", file=sys.stderr)
        return {"status": "completed", "edits": [],
                "tokens_used": tokens_used, "tool_calls": 0}
    return {"status": "completed", "edits": edits,
            "tokens_used": tokens_used, "tool_calls": 0}


def parse_settings(argv: Sequence[str] | None) -> Settings:
    """Parse provider settings that must remain fixed for the complete P0 study."""
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--url", default="http://127.0.0.1:11434/api/generate")
    parser.add_argument("--temperature", type=float, default=0.2)
    parser.add_argument("--num-ctx", type=int, default=32768)
    parser.add_argument("--max-output-tokens", type=int, default=4096)
    parser.add_argument("--max-prompt-bytes", type=int, default=100000)
    parser.add_argument("--keep-alive", default="5m")
    args = parser.parse_args(argv)
    require(args.url.startswith(("http://127.0.0.1:", "http://localhost:")),
            "--url must target a local Ollama HTTP endpoint")
    require(0 <= args.temperature <= 2, "--temperature must be between 0 and 2")
    require(args.num_ctx > 0 and args.max_output_tokens > 0 and args.max_prompt_bytes > 0,
            "context, output-token and prompt-byte limits must be positive")
    return Settings(args.url, args.temperature, args.num_ctx, args.max_output_tokens,
                    args.max_prompt_bytes, args.keep_alive)


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entry point: stdin DriverInput to stdout DriverResponse."""
    try:
        settings = parse_settings(argv)
        driver_input = parse_input(parse_json(sys.stdin.read(), "driver stdin"))
        result = OllamaDriver(settings).generate(driver_input)
        print(json.dumps(result, ensure_ascii=False, allow_nan=False))
        return 0
    except (DriverError, UnicodeError, OSError) as exc:
        print(f"ollama_driver: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    if hasattr(sys.stdin, "reconfigure"):
        sys.stdin.reconfigure(encoding="utf-8", errors="strict")
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="strict")
    raise SystemExit(main())
