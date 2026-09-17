import json

from pact_artifact.data.benchmark.concurrent_swe.materialize_audit_v2_runlists import (
    APPROVED_CANDIDATE_RELEASE_TARGET,
    APPROVED_GRAPH_RELEASE,
    build_runlists,
    validate_runlists,
)


def _shards(tmp_path):
    paths = []
    for index in range(8):
        path = tmp_path / f"shard-{index:02d}.jsonl"
        records = [
            {"manifest_id": f"m{index}-{item}", "path": f"release/m{index}-{item}.json",
             "sha256": f"sha-{index}-{item}"}
            for item in range(2 if index < 4 else 1)
        ]
        path.write_text("".join(json.dumps(row) + "\n" for row in records), encoding="utf-8")
        paths.append(path)
    return paths


def test_build_runlists_pairs_two_physical_shards_and_is_exhaustive(tmp_path):
    sources = _shards(tmp_path)
    output = tmp_path / "runlists"
    report = build_runlists(sources, output, allow_synthetic=True)
    assert report["pairs"] == [["shard-00", "shard-04"], ["shard-01", "shard-05"],
                                ["shard-02", "shard-06"], ["shard-03", "shard-07"]]
    assert [row["manifest_count"] for row in report["runlists"]] == [3, 3, 3, 3]
    assert report["source_evidence_class"] == "synthetic"
    assert report["release_target"] == "synthetic-fixture"
    assert report["graph_release"] == APPROVED_GRAPH_RELEASE
    assert validate_runlists([output / f"shard-{i:02d}.txt" for i in range(1, 5)], expected_count=12)["status"] == "PASS"


def test_production_candidate_target_is_in_v3_release_namespace():
    assert APPROVED_CANDIDATE_RELEASE_TARGET == (
        "artifact/data/manifests/main/"
        "episode_manifests_candidate_v3_20260916"
    )


def test_runlist_validator_rejects_duplicate_path(tmp_path):
    first = tmp_path / "one.txt"
    second = tmp_path / "two.txt"
    first.write_text("a.json\n", encoding="utf-8")
    second.write_text("a.json\n", encoding="utf-8")
    result = validate_runlists([first, second], expected_count=2)
    assert result["status"] == "FAIL"
    assert result["duplicate_manifest_paths"] == ["a.json"]


def test_materializer_rejects_old_confirmatory_v3_paths(tmp_path):
    sources = _shards(tmp_path)
    payload = json.loads(sources[0].read_text(encoding="utf-8").splitlines()[0])
    payload["path"] = (
        "artifact/interaction_graph_v2/workload_revision_v2/"
        "episode_manifests_confirmatory_v3_20260916/shard-00/old.json"
    )
    sources[0].write_text(json.dumps(payload) + "\n", encoding="utf-8")

    import pytest

    with pytest.raises(ValueError, match="confirmatory-v3"):
        build_runlists(sources, tmp_path / "runlists", allow_synthetic=True)


def test_validator_rejects_old_confirmatory_v3_binding(tmp_path):
    runlist = tmp_path / "shard-01.txt"
    runlist.write_text(
        "artifact/interaction_graph_v2/workload_revision_v2/"
        "episode_manifests_confirmatory_v3_20260916/shard-00/old.json\n",
        encoding="utf-8",
    )

    result = validate_runlists([runlist], expected_count=1)

    assert result["status"] == "FAIL"
    assert any("confirmatory-v3" in failure for failure in result["failures"])
