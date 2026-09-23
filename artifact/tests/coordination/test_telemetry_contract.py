from __future__ import annotations

import pact_artifact.coordination.telemetry as telemetry
from pact_artifact.coordination.telemetry import TelemetrySample, collect_telemetry


def test_missing_telemetry_is_null_with_a_reason_not_zero():
    sample = TelemetrySample(
        parent_rss_bytes=None,
        unavailable_reasons={"parent_rss_bytes": "permission denied"},
    )
    payload = sample.to_payload()
    assert payload["parent_rss_bytes"] is None
    assert payload["parent_rss_bytes_unavailable_reason"] == "permission denied"


def test_local_collection_is_diagnostic_and_has_no_scientific_event_fields():
    payload = collect_telemetry().to_payload()
    assert payload["telemetry_contract_version"] == "pact.resource-telemetry/v1"
    assert "event_type" not in payload
    assert "sequence" not in payload


def test_major_page_faults_use_the_proc_stat_majflt_field(monkeypatch):
    fields = ["0"] * 13
    fields[9] = "7"
    fields[11] = "101"
    monkeypatch.setattr(
        telemetry,
        "_read_text",
        lambda _path: "123 (worker) " + " ".join(fields),
    )

    assert telemetry._proc_tree_major_page_faults((123,)) == 7


def test_resource_snapshot_is_available_without_posix_resource(monkeypatch):
    monkeypatch.setattr(telemetry, "_resource", None)

    snapshot = telemetry.capture_resource_snapshot()

    assert snapshot.child_user_seconds is None
    assert snapshot.child_system_seconds is None
    assert snapshot.child_major_page_faults is None


def test_cgroup_v1_swap_uses_memory_stat_not_combined_memsw(monkeypatch):
    monkeypatch.setattr(
        telemetry,
        "_cgroup_value",
        lambda *names: {
            ("memory.swap.current",): None,
            ("memory.memsw.usage_in_bytes",): 65_000_000,
            ("memory.usage_in_bytes",): 50_000_000,
        }.get(names),
    )
    monkeypatch.setattr(
        telemetry,
        "_cgroup_counter",
        lambda filename, key: 0
        if (filename, key) == ("memory.stat", "total_swap")
        else None,
    )

    assert telemetry._cgroup_swap_bytes() == 0


def test_cgroup_v1_swap_fallback_subtracts_memory_from_memsw(monkeypatch):
    monkeypatch.setattr(
        telemetry,
        "_cgroup_value",
        lambda *names: {
            ("memory.swap.current",): None,
            ("memory.memsw.usage_in_bytes",): 65_000_000,
            ("memory.usage_in_bytes",): 50_000_000,
        }.get(names),
    )
    monkeypatch.setattr(telemetry, "_cgroup_counter", lambda *_args: None)

    assert telemetry._cgroup_swap_bytes() == 15_000_000
