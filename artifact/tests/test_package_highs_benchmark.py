from __future__ import annotations

import hashlib
from pathlib import Path

from scripts import package_highs_benchmark


def test_text_package_payloads_are_canonicalized_to_lf_before_hashing():
    assert package_highs_benchmark._canonical_payload_bytes(b"a\r\nb\r\n", ".json") == b"a\nb\n"
    assert package_highs_benchmark._canonical_payload_bytes(b"a\r\nb", ".parquet") == b"a\r\nb"


def test_checked_in_package_checksums_match_canonical_payloads():
    root = Path(
        "artifact/interaction_graph_v3/workload_revision_v3/"
        "benchmark_package_highs_v1_20260917"
    )
    for line in (root / "checksums.sha256").read_text(encoding="utf-8").splitlines():
        expected, relative = line.split("  ", 1)
        payload = (root / relative).read_bytes()
        canonical = package_highs_benchmark._canonical_payload_bytes(
            payload, Path(relative).suffix
        )
        assert hashlib.sha256(canonical).hexdigest() == expected
