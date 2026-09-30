from __future__ import annotations

import json

from scripts import check_dispatch_readiness as readiness


def _release_set() -> dict:
    return {
        "releases": [
            {
                "run_id": f"core-shard-{shard:02d}",
                "cell_count": 139_968,
            }
            for shard in range(1, 5)
        ]
    }


def test_readiness_pass_binds_core_total_eta_and_disk() -> None:
    shard_cells, total_cells = readiness.expected_release_cells(
        _release_set(), "core-shard-03"
    )
    report = readiness.evaluate_readiness(
        run_id="core-shard-03",
        expected_cells=shard_cells,
        release_total_cells=total_cells,
        sample_cells=1_000,
        sample_seconds=100.0,
        sample_bytes=100_000_000,
        free_bytes=100_000_000_000,
        reserve_bytes=10_000_000_000,
        max_hours=8.0,
    )

    assert total_cells == 559_872
    assert report["status"] == "PASS"
    assert report["errors"] == []


def test_readiness_fails_closed_for_eta_and_disk() -> None:
    report = readiness.evaluate_readiness(
        run_id="core-shard-03",
        expected_cells=139_968,
        release_total_cells=559_872,
        sample_cells=1_000,
        sample_seconds=3_600.0,
        sample_bytes=100_000_000_000,
        free_bytes=2_000_000_000,
        reserve_bytes=1_000_000_000,
        max_hours=8.0,
    )

    assert report["status"] == "FAIL"
    assert report["errors"] == [
        "projected_eta_exceeds_limit",
        "projected_output_exceeds_free_disk_after_reserve",
    ]


def test_cli_writes_failure_report_for_unknown_run(tmp_path) -> None:
    release_set = tmp_path / "release_set.json"
    release_set.write_text(json.dumps(_release_set()), encoding="utf-8")
    output = tmp_path / "readiness.json"

    result = readiness.main(
        [
            "--release-set",
            str(release_set),
            "--run-id",
            "missing",
            "--sample-cells",
            "10",
            "--sample-seconds",
            "10",
            "--sample-bytes",
            "10",
            "--free-bytes",
            "1000",
            "--max-hours",
            "10",
            "--output",
            str(output),
        ]
    )

    assert result == 2
    assert json.loads(output.read_text(encoding="utf-8"))["status"] == "FAIL"
