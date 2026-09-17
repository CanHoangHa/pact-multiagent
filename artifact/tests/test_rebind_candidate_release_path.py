import importlib.util
from pathlib import Path


def _module():
    path = Path(__file__).parents[1] / "scripts" / "rebind_candidate_release_path.py"
    spec = importlib.util.spec_from_file_location("candidate_release_path", path)
    module = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(module)
    return module


def test_rebind_preserves_manifest_bytes_and_rewrites_index_paths(tmp_path, monkeypatch):
    import pytest

    pytest.importorskip("pyarrow")
    module = _module()
    root = tmp_path / "repo"
    source = root / "source"
    target = root / "target"
    source.mkdir(parents=True)
    target.mkdir(parents=True)
    manifest = '{"manifest_id":"m1"}\n'
    (source / "m.json").write_text(manifest, encoding="utf-8", newline="\n")
    (target / "m.json").write_text(manifest, encoding="utf-8", newline="\n")
    rows = [{"path": "source/m.json", "manifest_id": "m1", "sha256": "semantic"}]
    module.write_rows(source / "manifest_index.parquet", rows)
    module.write_rows(target / "manifest_index.parquet", rows)
    monkeypatch.setattr(module, "REPO_ROOT", root)
    monkeypatch.setattr(module, "SOURCE_RELEASE", "source")
    monkeypatch.setattr(module, "TARGET_RELEASE", "target")

    report = module.rebind_release_path(source, target, tmp_path / "report.json")

    assert report["manifest_bytes_preserved"] is True
    rebound = module.read_rows(target / "manifest_index.parquet")
    assert rebound[0]["path"] == "target/m.json"
