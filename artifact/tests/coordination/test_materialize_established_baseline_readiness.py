from __future__ import annotations

import importlib.util
import json
from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]
SCRIPT = ROOT / "artifact/scripts/materialize_established_baseline_readiness.py"
SPEC = importlib.util.spec_from_file_location("readiness_materializer", SCRIPT)
assert SPEC and SPEC.loader
module = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(module)


def test_readiness_subset_is_one_per_stratum_and_locked(tmp_path, monkeypatch):
    source = tmp_path / "selection"
    source.mkdir()
    (source / "selection_lock.json").write_text("source-lock", encoding="utf-8")
    rows = []
    for shard in range(1, 5):
        for stratum in range(2):
            for candidate in range(2):
                episode_id = f"ep-{shard}-{stratum}-{candidate}"
                rows.append(
                    {
                        "source_shard": f"shard-{shard:02d}",
                        "source_runlist_entry": f"../../manifests/{episode_id}.json",
                        "episode_id": episode_id,
                        "manifest_checksum": f"{shard}{stratum}{candidate}".ljust(64, "0"),
                        "repository_id": f"repo-{stratum}",
                        "N": 4,
                        "interaction_control_class": "interaction_evidenced",
                    }
                )
    (source / "selection_manifest.jsonl").write_text(
        "".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8"
    )
    monkeypatch.setattr(
        module,
        "verify_selection_package",
        lambda _: {"selection_identity_sha256": "a" * 64},
    )

    output = tmp_path / "readiness"
    report = module.materialize(source, output)

    assert report["counts"]["manifests"] == 8
    assert set(report["counts"]["by_shard"].values()) == {2}
    assert set(report["counts"]["cells_per_shard"].values()) == {36}
    assert (output / "readiness_lock.json").is_file()
    assert all(
        len((output / f"runlists/shard-{shard:02d}.txt").read_text().splitlines())
        == 2
        for shard in range(1, 5)
    )
