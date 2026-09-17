"""Build a byte-stable ZIP from one compiled pilot-manifest directory."""

from __future__ import annotations

import argparse
import hashlib
import zipfile
from pathlib import Path


ZIP_EPOCH = (1980, 1, 1, 0, 0, 0)
REGULAR_FILE_MODE = 0o100644 << 16


def build_bundle(source: Path, destination: Path) -> str:
    """Write a deterministic archive and return its SHA-256 digest."""

    source = source.resolve()
    destination = destination.resolve()
    if not source.is_dir():
        raise ValueError(f"pilot source is not a directory: {source}")
    if destination.exists():
        raise FileExistsError(f"refusing to overwrite pilot bundle: {destination}")
    files = sorted(path for path in source.rglob("*") if path.is_file())
    if not files:
        raise ValueError("pilot source contains no files")
    destination.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(
        destination, "x", compression=zipfile.ZIP_DEFLATED, compresslevel=9
    ) as archive:
        for path in files:
            relative = path.relative_to(source).as_posix()
            info = zipfile.ZipInfo(f"{source.name}/{relative}", date_time=ZIP_EPOCH)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.create_system = 0
            info.external_attr = REGULAR_FILE_MODE
            archive.writestr(info, path.read_bytes(), compress_type=zipfile.ZIP_DEFLATED,
                             compresslevel=9)
    return hashlib.sha256(destination.read_bytes()).hexdigest()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    digest = build_bundle(args.source, args.output)
    print(f"bundle: {args.output}")
    print(f"sha256: {digest}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
