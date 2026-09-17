import importlib.util
from pathlib import Path

def _module():
    path = Path(__file__).parents[1] / "scripts" / "materialize_candidate_physical_shards.py"
    spec = importlib.util.spec_from_file_location("candidate_shard_materializer", path)
    module = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(module)
    return module


def test_materialize_candidate_shards_is_deterministic(tmp_path, monkeypatch):
    import pytest

    pd = pytest.importorskip("pandas")

    module = _module()

    root = tmp_path / "repo"
    index = root / "artifact" / "interaction_graph_v3" / "workload_revision_v3" / "episode_manifests_candidate_v3_20260916" / "manifest_index.parquet"
    index.parent.mkdir(parents=True)
    rows = [{
        "manifest_id": f"m{number:02d}",
        "path": "artifact/interaction_graph_v3/workload_revision_v3/episode_manifests_candidate_v3_20260916/m.json",
        "sha256": f"sha-{number:02d}",
        "task_count": 4,
        "routable_conflict_share": 0.0,
    } for number in range(16)]
    pd.DataFrame(rows).to_parquet(index)
    monkeypatch.setattr(module, "REPO_ROOT", root)

    report = module.materialize(index, tmp_path / "shards", tmp_path / "report.json")

    assert report["status"] == "PASS"
    assert report["artifact_role"] == "physical_shard_materialization"
    assert report["evidence_class"] == "audit_only"
    assert report["total_manifests"] == 16
    assert [row["manifest_count"] for row in report["shards"]] == [2] * 8
    assert (tmp_path / "shards" / "shard-00.jsonl").read_text().splitlines()[0].find('"m00"') >= 0
