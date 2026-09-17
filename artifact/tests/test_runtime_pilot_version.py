from __future__ import annotations

import sys
from pathlib import Path

import pytest


SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
import run_runtime_protocol_pilot as runtime_pilot  # noqa: E402
import run_ilp_runtime_pilot as ilp_pilot  # noqa: E402


class _Manifest:
    episode_id = "pilot-version-episode"

    def demands(self):
        return {"task-a": object()}


def test_runtime_protocol_pilot_uses_supported_legacy_runtime_version():
    spec = runtime_pilot._spec(_Manifest(), "independent_choice", 0)

    assert spec.protocol_version == "runtime-v1"


def test_ilp_runtime_pilot_uses_checked_in_runtime_protocol():
    from pact_artifact.coordination.protocol import load_runtime_protocol

    assert load_runtime_protocol(ilp_pilot.PROTOCOL).protocol_version == (
        "runtime-confirmatory-v2"
    )
