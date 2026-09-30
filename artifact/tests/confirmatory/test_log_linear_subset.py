from __future__ import annotations

import json
import hashlib
from pathlib import Path
from types import SimpleNamespace

import pytest
from pact_artifact.analysis import (
    log_linear_selection_provenance,
    verify_log_linear_selection,
)
from pact_artifact.data.confirmatory.log_linear_subset import (
    LogLinearSelectionError,
    allocate_stratum_quotas,
    load_manifest_index,
    select_all_shards,
    select_shard_rows,
    selection_identity,
    verify_selection_package,
)


def _row(index: int, *, repository: str, n: int, interaction: str) -> dict[str, object]:
    return {
        "episode_id": f"ep-{index:024x}",
        "manifest_checksum": f"{index + 1:064x}",
        "manifest_path": f"manifests/ep-{index:024x}.json",
        "repository_id": repository,
        "N": n,
        "interaction_control_class": interaction,
    }


def _write_production_manifest(
    root: Path, row: dict[str, object]
) -> dict[str, object]:
    relative = Path(str(row["manifest_path"]))
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "episode_id": row["episode_id"],
        "repository": row["repository_id"],
        "notes": {
            "overlap": {"N": row["N"]},
            "interaction_control_class": row["interaction_control_class"],
        },
    }
    data = (json.dumps(payload, sort_keys=True, separators=(",", ":")) + "\n").encode()
    path.write_bytes(data)
    checksum = hashlib.sha256(data).hexdigest()
    return {
        "manifest_id": row["episode_id"],
        "sha256": checksum,
        "path": relative.as_posix(),
        "evidence_class": "confirmatory",
        "partition": "confirmatory",
    }


def test_largest_remainder_is_exact_and_retains_each_stratum() -> None:
    counts = {("a", 4, "x"): 7, ("b", 8, "y"): 2, ("c", 16, "z"): 3}
    quotas = allocate_stratum_quotas(counts, 6)
    assert sum(quotas.values()) == 6
    assert all(1 <= quotas[key] <= counts[key] for key in counts)


def test_selection_is_independent_of_input_order() -> None:
    rows = [
        _row(i, repository=f"r{i % 3}", n=(4, 8)[i % 2], interaction=f"c{i % 2}")
        for i in range(24)
    ]
    first, first_quotas = select_shard_rows(rows, target=12)
    second, second_quotas = select_shard_rows(list(reversed(rows)), target=12)
    assert first == second
    assert first_quotas == second_quotas


def test_selector_rejects_outcome_fields(tmp_path: Path) -> None:
    row = _row(1, repository="repo", n=4, interaction="control")
    row["modeled_social_cost"] = 1.0
    path = tmp_path / "index.jsonl"
    path.write_text(json.dumps(row) + "\n", encoding="utf-8")
    with pytest.raises(LogLinearSelectionError, match="outcome/runtime"):
        load_manifest_index(path)


def test_production_index_schema_is_enriched_from_verified_manifest(
    tmp_path: Path,
) -> None:
    expected = _row(1, repository="repo", n=32, interaction="collision-control")
    index_row = _write_production_manifest(tmp_path, expected)
    path = tmp_path / "index.jsonl"
    path.write_text(json.dumps(index_row) + "\n", encoding="utf-8")

    assert load_manifest_index(path) == [
        {
            "episode_id": expected["episode_id"],
            "manifest_checksum": index_row["sha256"],
            "manifest_path": index_row["path"],
            "repository_id": "repo",
            "N": 32,
            "interaction_control_class": "collision-control",
        }
    ]

    manifest = tmp_path / str(index_row["path"])
    manifest.write_bytes(manifest.read_bytes() + b" ")
    with pytest.raises(LogLinearSelectionError, match="checksum mismatch"):
        load_manifest_index(path)


def test_all_shards_are_exact_disjoint_and_exhaustive() -> None:
    rows: list[dict[str, object]] = []
    entries: dict[str, list[str]] = {}
    for shard_index, shard in enumerate(("01", "02", "03", "04")):
        shard_rows = [
            _row(
                shard_index * 8 + i,
                repository=f"repo-{i % 2}",
                n=(4, 8)[i % 2],
                interaction=f"class-{i % 2}",
            )
            for i in range(8)
        ]
        rows.extend(shard_rows)
        entries[shard] = [f"../../frozen/{row['manifest_path']}" for row in shard_rows]
    selected = select_all_shards(
        rows,
        entries,
        per_shard=4,
        expected_source_per_shard=8,
        namespace="test-selection",
    )
    assert {shard: len(values) for shard, values in selected.items()} == {
        "01": 4,
        "02": 4,
        "03": 4,
        "04": 4,
    }
    selected_ids = [
        row["episode_id"] for values in selected.values() for row in values
    ]
    assert len(selected_ids) == len(set(selected_ids)) == 16
    assert selection_identity(selected, namespace="test-selection") == selection_identity(
        selected, namespace="test-selection"
    )


def test_all_shards_reject_overlap_and_non_exhaustive_source() -> None:
    rows = [_row(i, repository="repo", n=4, interaction="control") for i in range(8)]
    same = [f"../../frozen/{row['manifest_path']}" for row in rows[:2]]
    entries = {shard: list(same) for shard in ("01", "02", "03", "04")}
    with pytest.raises(LogLinearSelectionError, match="overlap"):
        select_all_shards(
            rows,
            entries,
            per_shard=1,
            expected_source_per_shard=2,
        )


def test_materializer_is_atomic_and_tamper_evident(tmp_path: Path) -> None:
    from artifact.scripts import materialize_log_linear_subset as script

    index = tmp_path / "manifest_index.jsonl"
    runlists = tmp_path / "source" / "runlists"
    runlists.mkdir(parents=True)
    rows: list[dict[str, object]] = []
    for shard_index, shard in enumerate(("01", "02", "03", "04")):
        shard_rows = [
            _row(
                shard_index * 8 + i,
                repository=f"repo-{i % 2}",
                n=(4, 8)[i % 2],
                interaction=f"class-{i % 2}",
            )
            for i in range(8)
        ]
        rows.extend(shard_rows)
        (runlists / f"shard-{shard}.txt").write_text(
            "".join(f"../../frozen/{row['manifest_path']}\n" for row in shard_rows),
            encoding="utf-8",
        )
    production_rows = [_write_production_manifest(tmp_path, row) for row in rows]
    index.write_text(
        "".join(json.dumps(row, sort_keys=True) + "\n" for row in production_rows),
        encoding="utf-8",
    )
    output = tmp_path / "selection"
    result = script.materialize(
        SimpleNamespace(
            manifest_index=str(index),
            runlists_root=str(runlists),
            output_root=str(output),
            selector_revision="abc123",
            namespace="test-selection",
            per_shard=4,
            expected_source_per_shard=8,
        )
    )
    assert result["selected_manifests"] == 16
    lock = verify_selection_package(output)
    assert lock["status"] == "LOCKED_PRE_OUTCOME"
    selected_rows = [
        json.loads(line)
        for line in (output / "selection_manifest.jsonl")
        .read_text(encoding="utf-8")
        .splitlines()
    ]
    assert verify_log_linear_selection(selected_rows, output) == lock[
        "selection_identity_sha256"
    ]
    provenance = log_linear_selection_provenance(selected_rows, output)
    assert provenance["coverage"]["repositories"] == {
        "repo-0": 8,
        "repo-1": 8,
    }
    result_rows = [
        {
            **row,
            "method": "pact",
            "selection_identity_sha256": provenance[
                "selection_identity_sha256"
            ],
            "selection_lock_checksum": provenance["selection_lock_checksum"],
        }
        for row in selected_rows
    ]
    assert verify_log_linear_selection(result_rows, output) == lock[
        "selection_identity_sha256"
    ]
    result_rows[0]["selection_lock_checksum"] = "0" * 64
    with pytest.raises(ValueError, match="selection lock checksum"):
        verify_log_linear_selection(result_rows, output)
    with pytest.raises(ValueError, match="do not match"):
        verify_log_linear_selection(selected_rows[:-1], output)
    selected_runlist = output / "runlists" / "shard-01.txt"
    selected_runlist.write_bytes(selected_runlist.read_bytes() + b"#tamper\n")
    with pytest.raises(LogLinearSelectionError, match="mismatch"):
        verify_selection_package(output)


def test_existing_destination_is_not_overwritten(tmp_path: Path) -> None:
    from artifact.scripts import materialize_log_linear_subset as script

    output = tmp_path / "selection"
    output.mkdir()
    with pytest.raises(FileExistsError):
        script.materialize(
            SimpleNamespace(
                manifest_index=str(tmp_path / "missing"),
                runlists_root=str(tmp_path / "missing-runlists"),
                output_root=str(output),
                selector_revision="abc123",
                namespace="test-selection",
                per_shard=4,
                expected_source_per_shard=8,
            )
        )
