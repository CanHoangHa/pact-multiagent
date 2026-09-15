from __future__ import annotations

import os
import stat

import pytest
from pact_artifact.data.maintenance.clone_repositories import _remove_readonly


def test_remove_readonly_clears_write_bit_and_retries(monkeypatch):
    calls = []

    monkeypatch.setattr(
        os,
        "chmod",
        lambda path, mode: calls.append(("chmod", path, mode)),
    )

    def retry(path):
        calls.append(("retry", path))

    error = PermissionError("readonly")
    _remove_readonly(retry, "pack.idx", (PermissionError, error, None))

    assert calls == [
        ("chmod", "pack.idx", stat.S_IWRITE),
        ("retry", "pack.idx"),
    ]


def test_remove_readonly_does_not_mask_other_errors():
    error = OSError("unrelated")
    with pytest.raises(OSError, match="unrelated"):
        _remove_readonly(lambda _: None, "pack.idx", (OSError, error, None))
