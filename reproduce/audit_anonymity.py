#!/usr/bin/env python3
"""Fail closed when submission metadata discloses host or submitter identity."""
from __future__ import annotations

import argparse
import io
import json
import re
import tempfile
import zipfile
from pathlib import Path
from typing import BinaryIO, Iterable

TEXT_SUFFIXES = {
    ".bib", ".csv", ".json", ".jsonl", ".md", ".patch", ".ps1", ".py",
    ".sh", ".tex", ".toml", ".tsv", ".txt", ".yaml", ".yml",
}
PATTERNS = {
    "posix_home": re.compile(rb"/home/[A-Za-z0-9._-]+/", re.IGNORECASE),
    "windows_user_profile": re.compile(rb"[A-Za-z]:\\Users\\[^\\/\s]+[\\/]", re.IGNORECASE),
    "mounted_host_drive": re.compile(rb"/mnt/[A-Za-z]/", re.IGNORECASE),
    "personal_email": re.compile(rb"[A-Z0-9._%+-]+@(gmail|outlook|hotmail|protonmail)\.[A-Z]{2,}", re.IGNORECASE),
}


def _scan_stream(stream: BinaryIO) -> list[str]:
    found: set[str] = set()
    carry = b""
    while True:
        chunk = stream.read(1024 * 1024)
        if not chunk:
            break
        data = carry + chunk
        for name, pattern in PATTERNS.items():
            if pattern.search(data):
                found.add(name)
        carry = data[-512:]
    return sorted(found)


def _text_name(name: str) -> bool:
    return Path(name).suffix.lower() in TEXT_SUFFIXES


def _scan_zip(bundle: zipfile.ZipFile, label: str, *, depth: int) -> Iterable[dict[str, str]]:
    for info in bundle.infolist():
        if info.is_dir():
            continue
        logical = f"{label}!{info.filename}"
        if _text_name(info.filename):
            with bundle.open(info) as stream:
                for finding in _scan_stream(stream):
                    yield {"path": logical, "finding": finding}
        elif depth < 3 and info.filename.lower().endswith(".zip"):
            with tempfile.SpooledTemporaryFile(max_size=64 * 1024 * 1024) as temporary:
                with bundle.open(info) as source:
                    while chunk := source.read(1024 * 1024):
                        temporary.write(chunk)
                temporary.seek(0)
                with zipfile.ZipFile(temporary) as nested:
                    yield from _scan_zip(nested, logical, depth=depth + 1)


def audit(root: Path) -> dict[str, object]:
    root = root.resolve()
    findings: list[dict[str, str]] = []
    scanned = 0
    for path in sorted(root.rglob("*")):
        if not path.is_file() or path.is_symlink():
            continue
        relative = path.relative_to(root).as_posix()
        if _text_name(relative):
            scanned += 1
            with path.open("rb") as stream:
                findings.extend({"path": relative, "finding": item} for item in _scan_stream(stream))
        elif path.suffix.lower() == ".zip":
            scanned += 1
            with zipfile.ZipFile(path) as bundle:
                findings.extend(_scan_zip(bundle, relative, depth=1))
    return {
        "schema": "pact.submission-anonymity-audit/v1",
        "status": "PASS" if not findings else "FAIL",
        "scanned_files_and_archives": scanned,
        "findings": findings,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--report", type=Path)
    args = parser.parse_args()
    result = audit(args.root)
    payload = json.dumps(result, indent=2, sort_keys=True) + "\n"
    if args.report:
        args.report.write_text(payload, encoding="utf-8", newline="\n")
    print(payload, end="")
    return 0 if result["status"] == "PASS" else 2


if __name__ == "__main__":
    raise SystemExit(main())
