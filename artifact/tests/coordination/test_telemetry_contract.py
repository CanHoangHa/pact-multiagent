from __future__ import annotations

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
