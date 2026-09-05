from __future__ import annotations

import argparse
import urllib.parse
from pathlib import Path

from ...common import base_manifest, download_file, http_json, require_fields, write_json


DATASET_ID = "SWE-bench/SWE-smith"
API_URL = f"https://huggingface.co/api/datasets/{DATASET_ID}/revision/main"
SOURCE_URL = f"https://huggingface.co/datasets/{DATASET_ID}"


def fetch(output_root: Path, *, force: bool = False, metadata_only: bool = False) -> Path:
    metadata = http_json(API_URL)
    require_fields(metadata, ("sha", "id"), API_URL)
    revision = metadata["sha"]
    destination = output_root / "swe_smith" / revision
    destination.mkdir(parents=True, exist_ok=True)
    write_json(destination / "source_metadata.json", metadata)

    manifest = base_manifest(
        dataset_id=DATASET_ID,
        source_url=SOURCE_URL,
        version={
            "kind": "huggingface_git_revision",
            "revision": revision,
            "requested_ref": "main",
            "immutable": True,
        },
        license_info={"declared": metadata.get("cardData", {}).get("license", "mit")},
        labels={
            "dataset_role": "primary_scheduling_instances",
            "task_family": "repository_level_software_repair",
            "raw_status": "unfiltered",
            "proposal_scope": "ConcurrentSWE-Bench",
        },
        curation={
            "planned_sample_size": 3000,
            "planned_repository_count": 64,
            "sampling": "stratified_by_repository_size",
            "required_labels": ["repository", "target_files", "tests", "base_commit"],
            "verification": "instance oracle and full repository suite must both pass",
        },
    )

    siblings = metadata.get("siblings", [])
    selected = [
        item["rfilename"]
        for item in siblings
        if item.get("rfilename", "").endswith(".parquet")
        or item.get("rfilename") in {"README.md", ".gitattributes"}
    ]
    if not any(name.endswith(".parquet") for name in selected):
        raise RuntimeError("Hugging Face metadata contains no Parquet data files")

    if not metadata_only:
        for filename in selected:
            encoded_name = urllib.parse.quote(filename, safe="/")
            url = f"https://huggingface.co/datasets/{DATASET_ID}/resolve/{revision}/{encoded_name}?download=true"
            manifest["files"].append(
                download_file(url, destination / filename, force=force)
            )
    else:
        manifest["planned_files"] = selected

    manifest_path = destination / "manifest.json"
    write_json(manifest_path, manifest)
    write_json(output_root / "swe_smith" / "LATEST.json", {
        "dataset_id": DATASET_ID,
        "revision": revision,
        "manifest": manifest_path.relative_to(output_root).as_posix(),
    })
    return manifest_path


def main() -> None:
    parser = argparse.ArgumentParser(description="Fetch a version-pinned SWE-Smith snapshot")
    parser.add_argument("--output-root", type=Path, default=Path("data/raw"))
    parser.add_argument("--force", action="store_true")
    parser.add_argument("--metadata-only", action="store_true")
    args = parser.parse_args()
    print(fetch(args.output_root, force=args.force, metadata_only=args.metadata_only))


if __name__ == "__main__":
    main()

