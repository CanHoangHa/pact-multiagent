from __future__ import annotations

import importlib.util
import io
import tarfile
from pathlib import Path

import pytest


def _module():
    path = Path(__file__).parents[2] / "scripts" / "rebuild_established_baseline_rows.py"
    spec = importlib.util.spec_from_file_location("rebuild_established_rows", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _tar_with_entry(path: Path, name: str, payload: bytes) -> None:
    with tarfile.open(path, "w:gz") as archive:
        info = tarfile.TarInfo(name)
        info.size = len(payload)
        archive.addfile(info, io.BytesIO(payload))


def test_extract_trace_tar_streams_compressed_archive(tmp_path: Path) -> None:
    module = _module()
    archive = tmp_path / "closure.tar.gz"
    payload = b'{"event_type":"episode_started"}\n'
    relative = "raw/ep-a/pact/gamma-1.0/slot-0/rep-0/events.jsonl"
    _tar_with_entry(archive, relative, payload)
    destination = tmp_path / "traces"
    destination.mkdir()
    module._extract_trace_tar(archive, destination)
    assert (destination / Path(relative)).read_bytes() == payload


def test_extract_trace_tar_rejects_path_traversal(tmp_path: Path) -> None:
    module = _module()
    archive = tmp_path / "unsafe.tar.gz"
    _tar_with_entry(archive, "../events.jsonl", b"{}\n")
    destination = tmp_path / "traces"
    destination.mkdir()
    with pytest.raises(ValueError, match="unsafe trace path"):
        module._extract_trace_tar(archive, destination)
