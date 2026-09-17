from __future__ import annotations

import hashlib
import json
import os
import shutil
import tempfile
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable


USER_AGENT = "PACT-artifact-data-fetcher/1.0"
MANIFEST_SCHEMA = "pact.dataset-manifest/v1"


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def http_json(url: str) -> dict[str, Any]:
    request = urllib.request.Request(
        url,
        headers={"Accept": "application/json", "User-Agent": USER_AGENT},
    )
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            return json.load(response)
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"HTTP {exc.code} while reading {url}: {body[:500]}") from exc


def sha256_file(path: Path, chunk_size: int = 1024 * 1024) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        while chunk := stream.read(chunk_size):
            digest.update(chunk)
    return digest.hexdigest()


def md5_file(path: Path, chunk_size: int = 1024 * 1024) -> str:
    digest = hashlib.md5(usedforsecurity=False)
    with path.open("rb") as stream:
        while chunk := stream.read(chunk_size):
            digest.update(chunk)
    return digest.hexdigest()


def download_file(
    url: str,
    destination: Path,
    *,
    force: bool = False,
    expected_size: int | None = None,
    expected_md5: str | None = None,
    expected_sha256: str | None = None,
) -> dict[str, Any]:
    destination.parent.mkdir(parents=True, exist_ok=True)
    if destination.exists() and not force:
        size = destination.stat().st_size
        if expected_size is not None and size != expected_size:
            raise RuntimeError(
                f"Existing file has wrong size: {destination} ({size} != {expected_size})"
            )
        if expected_md5 and md5_file(destination).lower() != expected_md5.lower():
            raise RuntimeError(f"Existing file has wrong MD5: {destination}")
        if expected_sha256 and sha256_file(destination).lower() != expected_sha256.lower():
            raise RuntimeError(f"Existing file has wrong SHA256: {destination}")
        return file_record(
            destination,
            url=url,
            expected_md5=expected_md5,
            expected_sha256=expected_sha256,
            reused=True,
        )

    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    temporary = destination.with_name(destination.name + ".part")
    temporary.unlink(missing_ok=True)
    try:
        with urllib.request.urlopen(request, timeout=120) as response, temporary.open("wb") as output:
            shutil.copyfileobj(response, output, length=1024 * 1024)
        size = temporary.stat().st_size
        if expected_size is not None and size != expected_size:
            raise RuntimeError(f"Downloaded size mismatch for {destination.name}: {size} != {expected_size}")
        if expected_md5 and md5_file(temporary).lower() != expected_md5.lower():
            raise RuntimeError(f"Downloaded MD5 mismatch for {destination.name}")
        if expected_sha256 and sha256_file(temporary).lower() != expected_sha256.lower():
            raise RuntimeError(f"Downloaded SHA256 mismatch for {destination.name}")
        os.replace(temporary, destination)
    finally:
        temporary.unlink(missing_ok=True)
    return file_record(
        destination,
        url=url,
        expected_md5=expected_md5,
        expected_sha256=expected_sha256,
        reused=False,
    )


def file_record(
    path: Path,
    *,
    url: str,
    expected_md5: str | None = None,
    expected_sha256: str | None = None,
    reused: bool = False,
) -> dict[str, Any]:
    record: dict[str, Any] = {
        "path": path.as_posix(),
        "source_url": url,
        "bytes": path.stat().st_size,
        "sha256": sha256_file(path),
        "reused_from_cache": reused,
    }
    if expected_md5:
        record["source_md5"] = expected_md5
        record["md5_verified"] = md5_file(path).lower() == expected_md5.lower()
    if expected_sha256:
        record["expected_sha256"] = expected_sha256
        record["sha256_verified"] = sha256_file(path).lower() == expected_sha256.lower()
    return record


def write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        "w",
        encoding="utf-8",
        newline="\n",
        dir=path.parent,
        delete=False,
        suffix=".tmp",
    ) as stream:
        json.dump(value, stream, indent=2, ensure_ascii=False, sort_keys=True)
        stream.write("\n")
        temporary = Path(stream.name)
    os.replace(temporary, path)


def base_manifest(
    *,
    dataset_id: str,
    source_url: str,
    version: dict[str, Any],
    license_info: dict[str, Any],
    labels: dict[str, Any],
    curation: dict[str, Any],
) -> dict[str, Any]:
    return {
        "manifest_schema": MANIFEST_SCHEMA,
        "dataset_id": dataset_id,
        "source_url": source_url,
        "retrieved_at": utc_now(),
        "version": version,
        "license": license_info,
        "labels": labels,
        "curation": curation,
        "files": [],
    }


def require_fields(value: dict[str, Any], fields: Iterable[str], source: str) -> None:
    missing = [field for field in fields if value.get(field) in (None, "")]
    if missing:
        raise RuntimeError(f"Missing required metadata from {source}: {', '.join(missing)}")

