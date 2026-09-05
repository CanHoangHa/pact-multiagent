from __future__ import annotations

import argparse
from pathlib import Path

from ..sources.mergebench import fetch as fetch_mergebench
from ..sources.swesmith import fetch as fetch_swesmith
from ..sources.travistorrent import fetch as fetch_travistorrent
from ..common import utc_now, write_json


def main() -> None:
    parser = argparse.ArgumentParser(description="Fetch all PACT source datasets with provenance")
    parser.add_argument("--output-root", type=Path, default=Path("data/raw"))
    parser.add_argument("--force", action="store_true")
    parser.add_argument("--metadata-only", action="store_true")
    args = parser.parse_args()

    manifests = [
        fetch_swesmith.fetch(args.output_root, force=args.force, metadata_only=args.metadata_only),
        fetch_mergebench.fetch(args.output_root, force=args.force, metadata_only=args.metadata_only),
        fetch_travistorrent.fetch(args.output_root, force=args.force, metadata_only=args.metadata_only),
    ]
    index = {
        "schema": "pact.dataset-index/v1",
        "generated_at": utc_now(),
        "metadata_only": args.metadata_only,
        "manifests": [path.relative_to(args.output_root).as_posix() for path in manifests],
    }
    write_json(args.output_root / "dataset_index.json", index)
    print(args.output_root / "dataset_index.json")


if __name__ == "__main__":
    main()

