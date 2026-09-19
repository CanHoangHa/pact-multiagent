"""Real POSIX process-group supervision tests."""

from __future__ import annotations

import os
import signal
import subprocess
import sys
import textwrap

import pytest

from pact_artifact.coordination.methods.ilp import supervise_process


pytestmark = pytest.mark.skipif(os.name == "nt", reason="requires POSIX process groups")


def _spawn(source: str):
    return subprocess.Popen(
        [sys.executable, "-c", textwrap.dedent(source)],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )


def test_normal_child_is_reaped_and_group_is_gone():
    result = supervise_process(
        lambda: _spawn("raise SystemExit(0)"), deadline_seconds=2.0
    )
    assert result.hard_timeout is False
    assert result.process_gone is True


def test_timeout_kills_real_child_group():
    result = supervise_process(
        lambda: _spawn("import time; time.sleep(30)"), deadline_seconds=0.05
    )
    assert result.hard_timeout is True
    assert result.process_gone is True


def test_timeout_kills_grandchild_group():
    result = supervise_process(
        lambda: _spawn(
            "import subprocess, sys, time; "
            "subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(30)']); "
            "time.sleep(30)"
        ),
        deadline_seconds=0.05,
    )
    assert result.hard_timeout is True
    assert result.process_gone is True


def test_sigterm_ignoring_child_requires_sigkill():
    result = supervise_process(
        lambda: _spawn(
            "import signal, time; signal.signal(signal.SIGTERM, signal.SIG_IGN); "
            "time.sleep(30)"
        ),
        deadline_seconds=0.05,
    )
    assert result.hard_timeout is True
    assert result.process_gone is True


def test_parent_exit_with_live_grandchild_fails_closed():
    result = supervise_process(
        lambda: _spawn(
            "import subprocess, sys; "
            "subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(0.2)'])"
        ),
        deadline_seconds=2.0,
    )
    assert result.hard_timeout is False
    assert result.process_gone is False


def test_parent_term_exit_grandchild_ignores_term_then_group_is_killed():
    result = supervise_process(
        lambda: _spawn(
            "import signal, subprocess, sys, time; "
            "subprocess.Popen([sys.executable, '-c', "
            "'import signal, time; signal.signal(signal.SIGTERM, signal.SIG_IGN); time.sleep(30)']); "
            "signal.signal(signal.SIGTERM, lambda *_: __import__('sys').exit(0)); time.sleep(30)"
        ),
        deadline_seconds=0.05,
    )
    assert result.hard_timeout is True
    assert result.process_gone is True


def test_unreadable_identity_and_pid_reuse_fail_closed():
    process = _spawn("import time; time.sleep(30)")
    try:
        result = supervise_process(
            lambda: process,
            deadline_seconds=0.01,
            identity_probe=lambda _pid: None,
        )
        assert result.process_gone is False
    finally:
        if process.poll() is None:
            os.kill(process.pid, signal.SIGKILL)
        process.wait()


@pytest.mark.parametrize("_iteration", range(20))
def test_timeout_supervision_is_repeatable(_iteration):
    result = supervise_process(
        lambda: _spawn("import time; time.sleep(30)"), deadline_seconds=0.02
    )
    assert result.hard_timeout is True
    assert result.process_gone is True
