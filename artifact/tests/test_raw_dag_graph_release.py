"""Regression tests for the explicit original-DAG G extraction mode."""

import importlib
import subprocess
from types import SimpleNamespace
from pathlib import Path

import pytest


MODULE = "pact_artifact.data.benchmark.concurrent_swe.reextract_cochange_temporal"


def _module():
    return importlib.import_module(MODULE)


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(repo), *args], check=True, capture_output=True, text=True
    ).stdout.strip()


@pytest.fixture
def repository(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q")
    _git(repo, "config", "user.email", "test@example.com")
    _git(repo, "config", "user.name", "Test")
    (repo / "a.py").write_text("a\n", encoding="utf-8")
    (repo / "b.py").write_text("b\n", encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-q", "-m", "base")
    base = _git(repo, "rev-parse", "HEAD")
    (repo / "a.py").write_text("a2\n", encoding="utf-8")
    (repo / "b.py").write_text("b2\n", encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-q", "-m", "joint")
    return repo / ".git", base


def test_history_policy_uses_no_replace_objects_for_original_dag(repository, monkeypatch):
    repo, base = repository
    calls = []

    def capture(command, **kwargs):
        calls.append(command)
        return SimpleNamespace(stdout="")

    monkeypatch.setattr(_module().subprocess, "run", capture)
    _module()._git(repo, "show", git_history_policy="original_dag")

    assert calls[0][:3] == ["git", "--no-replace-objects", "--git-dir"]


def test_replacement_aware_history_remains_explicit_default(repository, monkeypatch):
    repo, base = repository
    calls = []

    def capture(command, **kwargs):
        calls.append(command)
        return SimpleNamespace(stdout="")

    monkeypatch.setattr(_module().subprocess, "run", capture)
    _module()._git(repo, "show", git_history_policy="replacement_aware")

    assert calls[0][:2] == ["git", "--git-dir"]


def test_unknown_history_policy_is_rejected(repository):
    repo, base = repository
    with pytest.raises(ValueError, match="git history policy"):
        _module()._history(repo, base, {"a.py"}, git_history_policy="silent_fallback")
