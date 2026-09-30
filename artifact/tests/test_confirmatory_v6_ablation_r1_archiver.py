from __future__ import annotations

import gzip
import importlib.util
import json
from pathlib import Path

import pytest


SCRIPT = Path(__file__).parents[2] / "CONFIRMATORY_V6_ABLATION_R1_ARCHIVER.py"


def load_archiver():
    spec = importlib.util.spec_from_file_location("ablation_r1_archiver", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_ablation_paths_cover_all_four_shards(tmp_path: Path) -> None:
    archiver = load_archiver()
    key = ["episode", "pact_no_prices", 1.0, 2, 3]

    for shard in ("01", "02", "03", "04"):
        assert archiver.trace_path(tmp_path, shard, key) == (
            tmp_path.resolve()
            / "raw"
            / f"confirmatory-v6-active-v5-ablation-r1-shard-{shard}"
            / "episode"
            / "pact_no_prices"
            / "gamma-1"
            / "slot-2"
            / "rep-3"
            / "events.jsonl"
        )
        assert archiver.journal_path(tmp_path, shard) == (
            tmp_path
            / "results"
            / f"confirmatory-v6-active-v5-ablation-r1-shard-{shard}.csv.journal.jsonl"
        )

    with pytest.raises(ValueError, match="method is not in ablation lock"):
        archiver.trace_path(tmp_path, "01", ["episode", "ilp", 1.0, 0, 0])


def test_archive_is_verified_idempotent_and_preserves_raw_on_mismatch(
    tmp_path: Path,
) -> None:
    archiver = load_archiver()
    key = ["episode", "pact", 0.25, 0, 0]
    raw = archiver.trace_path(tmp_path, "01", key)
    raw.parent.mkdir(parents=True)
    raw.write_bytes(b'{"event_type":"episode_finished"}\n' * 50)
    index: dict[str, str] = {}

    archiver.archive_one(tmp_path, "01", key, index)
    archiver.archive_one(tmp_path, "01", key, index)

    archived = raw.with_name("events.jsonl.gz")
    relative = raw.relative_to(tmp_path.resolve()).as_posix()
    assert not raw.exists()
    assert gzip.decompress(archived.read_bytes()) == (
        b'{"event_type":"episode_finished"}\n' * 50
    )
    assert index[relative] == archiver.sha256(archived, compressed=True)

    other_key = ["episode", "pact", 0.25, 1, 0]
    other = archiver.trace_path(tmp_path, "01", other_key)
    other.parent.mkdir(parents=True, exist_ok=True)
    other.write_bytes(b"original")
    other.with_name("events.jsonl.gz").write_bytes(gzip.compress(b"wrong"))

    with pytest.raises(ValueError, match="archive differs from raw trace"):
        archiver.archive_one(tmp_path, "01", other_key, index)
    assert other.read_bytes() == b"original"


def test_journal_drives_archiving_and_ablation_count_is_exact(tmp_path: Path) -> None:
    archiver = load_archiver()
    key = ["episode", "pact_log_linear", 4.0, 5, 5]
    run_id = "confirmatory-v6-active-v5-ablation-r1-shard-04"
    journal = archiver.journal_path(tmp_path, "04")
    journal.parent.mkdir(parents=True)
    journal.write_text(
        json.dumps({"cell_key": key, "run_binding": {"run_id": run_id}}) + "\n",
        encoding="utf-8",
    )

    assert list(
        archiver.journal_keys(journal, follow=False, expected_run_id=run_id)
    ) == [key]
    archiver.verify_count(174960)
    with pytest.raises(ValueError, match="incomplete shard: 175932/174960"):
        archiver.verify_count(175932)

    journal.write_text(
        json.dumps({"cell_key": key, "run_binding": {"run_id": "primary"}}) + "\n",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="journal run_id mismatch"):
        list(archiver.journal_keys(journal, follow=False, expected_run_id=run_id))


def test_cli_accepts_shard_01_and_rejects_unknown_shard(tmp_path: Path) -> None:
    archiver = load_archiver()

    args = archiver.parse_args([str(tmp_path), "01", "--once"])
    assert args.shard == "01"
    assert args.once is True

    with pytest.raises(SystemExit):
        archiver.parse_args([str(tmp_path), "05", "--once"])
