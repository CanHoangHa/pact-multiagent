from __future__ import annotations

import gzip
import importlib.util
import json
from pathlib import Path

import pytest


SCRIPT = (
    Path(__file__).parents[2] / "CONFIRMATORY_V6_ABLATION_CORE_R2_ARCHIVER.py"
)


def load_archiver():
    spec = importlib.util.spec_from_file_location("ablation_core_r2_archiver", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_core_paths_match_artifact_results_layout(tmp_path: Path) -> None:
    archiver = load_archiver()
    key = ["episode", "pact_no_prices", 1.0, 2, 3]

    assert archiver.trace_path(tmp_path, "03", key) == (
        tmp_path.resolve()
        / "raw"
        / "confirmatory-v6-active-v5-ablation-core-r2-shard-03"
        / "episode"
        / "pact_no_prices"
        / "gamma-1"
        / "slot-2"
        / "rep-3"
        / "events.jsonl"
    )
    assert archiver.journal_path(tmp_path, "03") == (
        tmp_path
        / "confirmatory-v6-active-v5-ablation-core-r2-shard-03.csv.journal.jsonl"
    )

    with pytest.raises(ValueError, match="method is not in core-r2 lock"):
        archiver.trace_path(tmp_path, "03", ["episode", "pact_log_linear", 1, 0, 0])


def test_archive_is_verified_idempotent_and_preserves_raw_on_mismatch(
    tmp_path: Path,
) -> None:
    archiver = load_archiver()
    key = ["episode", "pact", 1.0, 0, 0]
    raw = archiver.trace_path(tmp_path, "04", key)
    raw.parent.mkdir(parents=True)
    raw.write_bytes(b'{"event_type":"episode_finished"}\n' * 50)
    index: dict[str, str] = {}

    archiver.archive_one(tmp_path, "04", key, index)
    archiver.archive_one(tmp_path, "04", key, index)

    archived = raw.with_name("events.jsonl.gz")
    relative = raw.relative_to(tmp_path.resolve()).as_posix()
    assert not raw.exists()
    assert gzip.decompress(archived.read_bytes()) == (
        b'{"event_type":"episode_finished"}\n' * 50
    )
    assert index[relative] == archiver.sha256(archived, compressed=True)

    other_key = ["episode", "pact", 1.0, 1, 0]
    other = archiver.trace_path(tmp_path, "04", other_key)
    other.parent.mkdir(parents=True, exist_ok=True)
    other.write_bytes(b"original")
    other.with_name("events.jsonl.gz").write_bytes(gzip.compress(b"wrong"))

    with pytest.raises(ValueError, match="archive differs from raw trace"):
        archiver.archive_one(tmp_path, "04", other_key, index)
    assert other.read_bytes() == b"original"


def test_journal_binding_and_exact_count(tmp_path: Path) -> None:
    archiver = load_archiver()
    key = ["episode", "pact_conflict_only", 1.0, 5, 5]
    expected_run_id = "confirmatory-v6-active-v5-ablation-core-r2-shard-03"
    journal = archiver.journal_path(tmp_path, "03")
    journal.write_text(
        json.dumps(
            {"cell_key": key, "run_binding": {"run_id": expected_run_id}}
        )
        + "\n",
        encoding="utf-8",
    )

    assert list(
        archiver.journal_keys(
            journal, follow=False, expected_run_id=expected_run_id
        )
    ) == [key]
    archiver.verify_count(139_968)
    with pytest.raises(ValueError, match="incomplete shard: 139967/139968"):
        archiver.verify_count(139_967)

    journal.write_text(
        json.dumps({"cell_key": key, "run_binding": {"run_id": "wrong"}}) + "\n",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="journal run_id mismatch"):
        list(
            archiver.journal_keys(
                journal, follow=False, expected_run_id=expected_run_id
            )
        )
