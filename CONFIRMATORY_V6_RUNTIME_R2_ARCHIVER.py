#!/usr/bin/env python3
"""Archive only traces whose completed cells appear in the durable journal."""

import argparse
import gzip
import hashlib
import json
import os
import shutil
import tempfile
import time
from pathlib import Path

TOTAL_CELLS = 175932


def sha256(path: Path, *, compressed: bool = False) -> str:
    digest = hashlib.sha256()
    opener = gzip.open if compressed else open
    with opener(path, "rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def trace_path(out: Path, shard: str, key: list) -> Path:
    if not isinstance(key, list) or len(key) != 5:
        raise ValueError(f"invalid journal cell_key: {key!r}")
    episode, method, gamma, slot, repetition = key
    run_id = f"confirmatory-v6-active-v5-runtime-r2-shard-{shard}-primary"
    root = (out / "raw").resolve()
    path = (
        root / run_id / str(episode) / str(method)
        / f"gamma-{float(gamma):g}" / f"slot-{int(slot)}"
        / f"rep-{int(repetition)}" / "events.jsonl"
    )
    if not path.resolve().is_relative_to(root):
        raise ValueError(f"trace path escapes output root: {path}")
    return path


def journal_path(out: Path, shard: str) -> Path:
    name = f"confirmatory-v6-active-v5-runtime-r2-shard-{shard}-primary.csv"
    return out / "results" / f"{name}.journal.jsonl"


def journal_keys(path: Path, *, follow: bool):
    while not path.exists():
        if not follow:
            raise FileNotFoundError(path)
        time.sleep(3)
    with path.open(encoding="utf-8") as stream:
        while True:
            position = stream.tell()
            line = stream.readline()
            if not line or not line.endswith("\n"):
                if not follow:
                    if line:
                        raise ValueError("incomplete final journal line")
                    return
                stream.seek(position)
                time.sleep(3)
                continue
            yield json.loads(line)["cell_key"]


def load_index(path: Path) -> dict[str, str]:
    index = {}
    if path.exists():
        with path.open(encoding="utf-8") as stream:
            for line in stream:
                item = json.loads(line)
                previous = index.setdefault(item["path"], item["sha256"])
                if previous != item["sha256"]:
                    raise ValueError(f"conflicting archive digest: {item['path']}")
    return index


def record_digest(path: Path, relative: str, digest: str, index: dict[str, str]):
    if relative in index:
        if index[relative] != digest:
            raise ValueError(f"archive digest changed: {relative}")
        return
    with path.open("a", encoding="utf-8") as stream:
        stream.write(json.dumps({"path": relative, "sha256": digest}) + "\n")
        stream.flush()
        os.fsync(stream.fileno())
    index[relative] = digest


def archive_one(out: Path, shard: str, key: list, index: dict[str, str]):
    raw = trace_path(out, shard, key)
    archived = raw.with_name(raw.name + ".gz")
    relative = raw.relative_to(out.resolve()).as_posix()
    if raw.is_symlink() or archived.is_symlink():
        raise ValueError(f"symlink in raw trace path: {raw}")
    if raw.exists():
        original = sha256(raw)
        if relative in index and index[relative] != original:
            raise ValueError(f"raw trace digest changed: {relative}")
        if not archived.exists():
            descriptor, temporary_name = tempfile.mkstemp(
                prefix="events.jsonl.", suffix=".gz.tmp", dir=raw.parent
            )
            os.close(descriptor)
            temporary = Path(temporary_name)
            try:
                with raw.open("rb") as source, temporary.open("wb") as destination:
                    with gzip.GzipFile(
                        fileobj=destination, mode="wb", filename="", mtime=0
                    ) as packed:
                        shutil.copyfileobj(source, packed)
                    destination.flush()
                    os.fsync(destination.fileno())
                if sha256(temporary, compressed=True) != original:
                    raise ValueError(f"compressed trace differs: {raw}")
                os.replace(temporary, archived)
            finally:
                temporary.unlink(missing_ok=True)
        if sha256(archived, compressed=True) != original:
            raise ValueError(f"archive differs from raw trace: {raw}")
        record_digest(out / f"trace-sha256-shard-{shard}.jsonl", relative, original, index)
        raw.unlink()
    elif archived.exists():
        if relative not in index:
            digest = sha256(archived, compressed=True)
            record_digest(out / f"trace-sha256-shard-{shard}.jsonl", relative, digest, index)
    else:
        raise FileNotFoundError(f"journal cell has no raw trace or archive: {raw}")


def self_test():
    with tempfile.TemporaryDirectory() as directory:
        out = Path(directory)
        key = ["episode", "pact", 1.0, 0, 0]
        raw = trace_path(out, "02", key)
        raw.parent.mkdir(parents=True)
        raw.write_bytes(b'{"event_type":"episode_finished"}\n' * 100)
        journal = journal_path(out, "02")
        journal.parent.mkdir(parents=True)
        journal.write_text(json.dumps({"cell_key": key}) + "\n", encoding="utf-8")
        index = {}
        for entry in journal_keys(journal, follow=False):
            archive_one(out, "02", entry, index)
            archive_one(out, "02", entry, index)
        assert not raw.exists()
        assert sha256(raw.with_name("events.jsonl.gz"), compressed=True) == index[
            raw.relative_to(out).as_posix()
        ]
        other = trace_path(out, "02", ["episode", "pact", 1.0, 1, 0])
        other.parent.mkdir(parents=True)
        other.write_bytes(b"original")
        other.with_name("events.jsonl.gz").write_bytes(gzip.compress(b"wrong"))
        try:
            archive_one(out, "02", ["episode", "pact", 1.0, 1, 0], index)
        except ValueError:
            pass
        else:
            raise AssertionError("mismatched archive was accepted")
        assert other.read_bytes() == b"original"
    print("PASS: archive matches raw, rerun is idempotent, mismatch keeps raw")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", nargs="?", type=Path)
    parser.add_argument("shard", nargs="?", choices=("02", "03", "04"))
    parser.add_argument("--once", action="store_true", help="archive current journal and exit")
    parser.add_argument("--verify", action="store_true", help="verify every archived journal cell")
    parser.add_argument("--self-test", action="store_true")
    args = parser.parse_args()
    if args.self_test:
        self_test()
        return
    if args.out is None or args.shard is None:
        parser.error("out and shard are required")
    out = args.out.resolve()
    index_path = out / f"trace-sha256-shard-{args.shard}.jsonl"
    index = load_index(index_path)
    count = 0
    try:
        for key in journal_keys(journal_path(out, args.shard), follow=not (args.once or args.verify)):
            raw = trace_path(out, args.shard, key)
            relative = raw.relative_to(out).as_posix()
            if args.verify:
                archived = raw.with_name(raw.name + ".gz")
                if relative not in index or not archived.is_file():
                    raise ValueError(f"missing archive or digest: {relative}")
                if sha256(archived, compressed=True) != index[relative]:
                    raise ValueError(f"archive checksum mismatch: {relative}")
            else:
                archive_one(out, args.shard, key, index)
            count += 1
            if count % 1000 == 0:
                print(f"archived/verified {count} cells", flush=True)
    except KeyboardInterrupt:
        print(f"stopped after {count} archived cells; run --once to finish", flush=True)
        return
    if args.verify and count != TOTAL_CELLS:
        raise ValueError(f"incomplete shard: {count}/{TOTAL_CELLS}")
    print(f"{count}/{TOTAL_CELLS} journal cells archived/verified", flush=True)


if __name__ == "__main__":
    try:
        main()
    except PermissionError as error:
        raise SystemExit(
            f"{error}\nDocker-owned trace directories require: "
            "sudo /usr/bin/python3 CONFIRMATORY_V6_RUNTIME_R2_ARCHIVER.py ..."
        ) from error
