#!/usr/bin/env python3
"""Create a new proposed metadata view by applying verified closure receipts."""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
from pathlib import Path
from typing import Any


def _read(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError(f"expected JSON object: {path}")
    return value


def _write(path: Path, value: Any) -> None:
    path.write_text(
        json.dumps(value, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
        newline="\n",
    )


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--proposal-root", required=True, type=Path)
    parser.add_argument("--output-root", required=True, type=Path)
    parser.add_argument("--receipt-root", action="append", required=True, type=Path)
    args = parser.parse_args()

    proposal_root = args.proposal_root.resolve()
    output_root = args.output_root.resolve()
    if output_root.exists():
        raise ValueError(f"output root already exists: {output_root}")
    output_root.mkdir(parents=True)
    shutil.copyfile(
        proposal_root / "PACKAGE_LOCK.proposed.json",
        output_root / "PACKAGE_LOCK.proposed.json",
    )
    raw = _read(proposal_root / "RAW_AVAILABILITY.proposed.json")
    records = {
        (str(item.get("family_id")), str(item.get("shard"))): item
        for item in raw.get("records", [])
    }
    applied: list[dict[str, Any]] = []
    for supplied_root in args.receipt_root:
        root = supplied_root.resolve()
        receipt_path = root / "RECEIPT.json"
        inspection_path = root / "inspection" / "INSPECTION.json"
        receipt = _read(receipt_path)
        inspection = _read(inspection_path)
        key = (str(receipt.get("family_id")), str(receipt.get("shard")))
        if key not in records:
            raise ValueError(f"receipt does not map to a raw record: {key}")
        if receipt.get("verification") != "verified":
            raise ValueError(f"cannot apply unverified receipt: {key}")
        archive = root / str(receipt["archive_path"])
        if archive.stat().st_size != receipt.get("receipt_size_bytes"):
            raise ValueError(f"receipt size mismatch: {key}")
        if _sha256(archive) != receipt.get("receipt_sha256"):
            raise ValueError(f"receipt SHA-256 mismatch: {key}")
        if inspection.get("raw_status") != receipt.get("raw_status"):
            raise ValueError(f"inspection/receipt status mismatch: {key}")

        record = records[key]
        counts = inspection.get("counts", {})
        journal_available = counts.get("journals") == 1 or isinstance(
            counts.get("journal_records"), int
        )
        record.update(
            {
                "status": receipt["raw_status"],
                "verification": "verified",
                "raw_available": receipt["raw_status"] == "RAW_COMPLETE",
                "rerun_required_for_raw_replay": receipt["raw_status"] != "RAW_COMPLETE",
                "closure_available": True,
                "closure_status": receipt.get("closure_status"),
                "journal_available": journal_available,
                "closure_archive_sha256": receipt["receipt_sha256"],
                "closure_archive_size_bytes": receipt["receipt_size_bytes"],
                "transport_checksum_verified": receipt.get(
                    "transport_checksum_verified", False
                ),
            }
        )
        applied.append(
            {
                "family_id": key[0],
                "shard": key[1],
                "raw_status": receipt["raw_status"],
                "closure_status": receipt.get("closure_status"),
                "receipt_sha256": _sha256(receipt_path),
                "inspection_sha256": _sha256(inspection_path),
            }
        )
    raw["status"] = "PROPOSED_PARTIALLY_VERIFIED"
    _write(output_root / "RAW_AVAILABILITY.proposed.json", raw)
    _write(
        output_root / "CLOSURE_RECEIPT_APPLICATION_REPORT.json",
        {
            "schema": "pact.replication-closure-receipt-application/v1",
            "source_proposal": proposal_root.name,
            "applied": sorted(applied, key=lambda item: (item["family_id"], item["shard"])),
        },
    )
    print(f"applied {len(applied)} verified closure receipts")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
