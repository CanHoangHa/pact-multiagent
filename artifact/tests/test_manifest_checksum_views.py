"""Checksum contract tests for newline-preserving manifest validation."""

import importlib
import hashlib


def _module():
    return importlib.import_module(
        "pact_artifact.data.benchmark.concurrent_swe.validate_manifest_release"
    )


def test_checksum_views_distinguish_raw_and_canonical_lf_bytes():
    raw = b'{\r\n  "x": 1\r\n}\r\n'
    expected = hashlib.sha256(raw.replace(b"\r\n", b"\n")).hexdigest()
    result = _module().checksum_views(raw, expected)

    assert result["raw_sha256"] != result["canonical_lf_sha256"]
    assert result["canonical_lf_sha256"] == result["index_sha256"]
    assert result["raw_matches_index"] is False
    assert result["canonical_lf_matches_index"] is True
    assert result["newline_style"] == "CRLF"
    assert result["raw_byte_variance"] == "NEWLINE_ONLY"


def test_checksum_views_detect_non_newline_corruption():
    raw = b'{\r\n  "x": 2\r\n}\r\n'
    result = _module().checksum_views(raw, "expected")

    assert result["canonical_lf_matches_index"] is False
    assert result["raw_byte_variance"] == "CONTENT_OR_FORMAT_MISMATCH"


def test_checksum_summary_reports_both_contracts():
    records = [
        {"raw_matches_index": False, "canonical_lf_matches_index": True, "newline_style": "CRLF"},
        {"raw_matches_index": True, "canonical_lf_matches_index": True, "newline_style": "LF"},
    ]
    result = _module().checksum_summary(records)

    assert result["raw_checksum_matches"] == 1
    assert result["canonical_lf_checksum_matches"] == 2
    assert result["newline_styles"] == {"CRLF": 1, "LF": 1}
