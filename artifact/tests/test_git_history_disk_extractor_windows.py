from __future__ import annotations

import stat

import pytest
from pact_artifact.interaction_graph.git_history.disk_extractor import (
    _remove_readonly,
)


def test_remove_readonly_clears_write_bit_and_retries(monkeypatch):
    calls: list[tuple[object, ...]] = []
    error = PermissionError("readonly")

    monkeypatch.setattr(
        "pact_artifact.interaction_graph.git_history.disk_extractor.os.chmod",
        lambda path, mode: calls.append(("chmod", path, mode)),
    )

    def retry(path: str) -> None:
        calls.append(("retry", path))

    _remove_readonly(retry, "pairs.parquet", (PermissionError, error, None))

    assert calls == [
        ("chmod", "pairs.parquet", stat.S_IWRITE),
        ("retry", "pairs.parquet"),
    ]


def test_remove_readonly_does_not_mask_other_errors():
    error = OSError("different failure")

    with pytest.raises(OSError, match="different failure"):
        _remove_readonly(lambda _: None, "pairs.parquet", (OSError, error, None))
