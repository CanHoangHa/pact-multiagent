from __future__ import annotations

import csv
from dataclasses import FrozenInstanceError

import pytest

from pact_artifact.analysis import read_episode_rows
from pact_artifact.reproduction.compact_rows import read_compact_episode_rows

FIELDS = ["manifest_checksum", "repository", "method", "gamma", "modeled_social_cost", "termination", "evidence_class", "extra"]


def _csv(path, rows):
    with path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.writer(stream)
        writer.writerow(FIELDS)
        writer.writerows(rows)


def test_exact_lossless_mappings_across_pool_eviction_and_shards(tmp_path):
    paths = [tmp_path / "one.csv", tmp_path / "two.csv"]
    rows = [[f"sha{i}", "repo", "pact", "1.0", f"{i}.000", "completed", "confirmatory", 'quoted,\n"text"'] for i in range(12)]
    _csv(paths[0], rows[:6])
    _csv(paths[1], rows[6:])
    original = read_episode_rows(paths)
    compact = read_compact_episode_rows(paths, pool_limit=2)
    assert [dict(row) for row in compact] == original
    assert compact == original
    assert compact[0] != {**original[0], "extra": "different"}
    assert compact[0].positions is compact[-1].positions
    assert list(compact[0]) == FIELDS
    assert compact[0].get("absent", "default") == "default"
    with pytest.raises(KeyError):
        compact[0]["absent"]
    with pytest.raises(FrozenInstanceError):
        compact[0].values = ()


@pytest.mark.parametrize("text", ["a,a\n1,2\n", ",\n1\n", "", "manifest_checksum,repository\na,b,c\n"])
def test_malformed_input_fails_closed(tmp_path, text):
    path = tmp_path / "bad.csv"
    path.write_text(text)
    with pytest.raises(ValueError):
        read_compact_episode_rows([path])


def test_empty_columns_are_not_dropped(tmp_path):
    path = tmp_path / "empty.csv"
    _csv(path, [["checksum", "repo", "pact", "1.0", "0", "completed", "confirmatory", ""]])
    row = read_compact_episode_rows([path])[0]
    assert row["extra"] == ""
    assert len(row) == len(FIELDS)
