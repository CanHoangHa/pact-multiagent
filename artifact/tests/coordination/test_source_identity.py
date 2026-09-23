from __future__ import annotations

from pathlib import Path
import subprocess

from pact_artifact.coordination.source_identity import tracked_tree_sha256


def _git(repo: Path, *args: str) -> None:
    subprocess.run(
        ["git", *args],
        cwd=repo,
        check=True,
        capture_output=True,
    )


def test_tracked_tree_identity_is_independent_of_checkout_line_endings(
    tmp_path: Path, monkeypatch
):
    monkeypatch.delenv("PACT_BUILD_TREE_SHA256", raising=False)
    _git(tmp_path, "init")
    (tmp_path / ".gitattributes").write_text("*.txt text eol=lf\n", encoding="utf-8")
    source = tmp_path / "example.txt"
    source.write_bytes(b"one\ntwo\n")
    _git(tmp_path, "add", ".gitattributes", "example.txt")
    expected = tracked_tree_sha256(tmp_path)

    source.write_bytes(b"one\r\ntwo\r\n")
    assert tracked_tree_sha256(tmp_path) == expected
    _git(tmp_path, "add", "example.txt")
    assert tracked_tree_sha256(tmp_path) == expected

    source.write_bytes(b"one\r\nchanged\r\n")
    _git(tmp_path, "add", "example.txt")
    assert tracked_tree_sha256(tmp_path) != expected
