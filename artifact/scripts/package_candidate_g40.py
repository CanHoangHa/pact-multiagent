"""Create the canonical Candidate-G40 ZIP without an external descriptor."""

from __future__ import annotations

import argparse
from pathlib import Path
import sys
import zipfile

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT / "artifact") not in sys.path:
    sys.path.insert(0, str(ROOT / "artifact"))

from pact_artifact.data.confirmatory.candidate_release import (  # noqa: E402
    PROVENANCE_FILENAME,
    payload_inventory,
    verify_candidate_bundle,
)


def _path(value: str) -> Path:
    path = Path(value)
    return path if path.is_absolute() else ROOT / path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--inputs-root", required=True)
    parser.add_argument("--graph-root", required=True)
    parser.add_argument("--provenance", required=True)
    parser.add_argument("--output", required=True)
    args = parser.parse_args(argv)
    inputs, graph = _path(args.inputs_root), _path(args.graph_root)
    provenance, output = _path(args.provenance), _path(args.output)
    if output.exists():
        raise FileExistsError(f"refusing to overwrite Candidate bundle: {output}")
    roots = {"inputs": inputs, "graph": graph}
    inventory = payload_inventory(roots)
    output.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(output, "x", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        for row in inventory:
            label, relative = str(row["path"]).split("/", 1)
            source = roots[label] / Path(relative)
            info = zipfile.ZipInfo(str(row["path"]), date_time=(1980, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o100644 << 16
            archive.writestr(info, source.read_bytes(), compresslevel=9)
        info = zipfile.ZipInfo(f"graph/{PROVENANCE_FILENAME}", date_time=(1980, 1, 1, 0, 0, 0))
        info.compress_type = zipfile.ZIP_DEFLATED
        info.external_attr = 0o100644 << 16
        archive.writestr(info, provenance.read_bytes(), compresslevel=9)
    result = verify_candidate_bundle(output, roots, provenance)
    print(result["bundle_sha256"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
