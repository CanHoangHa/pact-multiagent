from __future__ import annotations

import argparse
from pathlib import Path

from ...common import base_manifest, download_file, http_json, require_fields, write_json


OWNER = "benedikt-schesch"
REPOSITORY = "Merge-Bench"
RELEASE_TAG = "main"
API_URL = f"https://api.github.com/repos/{OWNER}/{REPOSITORY}/releases/tags/{RELEASE_TAG}"
SOURCE_URL = f"https://github.com/{OWNER}/{REPOSITORY}/releases/tag/{RELEASE_TAG}"


def fetch(output_root: Path, *, force: bool = False, metadata_only: bool = False) -> Path:
    release = http_json(API_URL)
    require_fields(release, ("id", "tag_name", "published_at"), API_URL)
    release_id = str(release["id"])
    destination = output_root / "merge_bench" / f"release-{release_id}"
    destination.mkdir(parents=True, exist_ok=True)
    write_json(destination / "source_metadata.json", release)

    assets = release.get("assets", [])
    if not assets:
        raise RuntimeError("Merge-Bench release contains no downloadable assets")

    manifest = base_manifest(
        dataset_id=f"github:{OWNER}/{REPOSITORY}",
        source_url=SOURCE_URL,
        version={
            "kind": "github_release",
            "release_id": release["id"],
            "tag": release["tag_name"],
            "target_commitish": release.get("target_commitish"),
            "published_at": release["published_at"],
            "immutable_identity": f"release-id:{release['id']}",
        },
        license_info={
            "dataset_tooling": "MIT",
            "repository_code": "retain original per-repository OSS licenses",
        },
        labels={
            "dataset_role": "historical_merge_replay",
            "task_family": "merge_conflict_resolution",
            "raw_status": "unfiltered",
            "proposal_scope": "historically_real_overlap_replay",
        },
        curation={
            "eligibility": "repositories with at least 3 concurrent-conflict-eligible pull requests",
            "ground_truth": "developer_committed_resolution",
            "required_labels": [
                "repository", "merge_commit", "parents", "conflicted_file", "language"
            ],
        },
    )

    if not metadata_only:
        for asset in assets:
            require_fields(asset, ("id", "name", "browser_download_url", "size"), API_URL)
            record = download_file(
                asset["browser_download_url"],
                destination / asset["name"],
                force=force,
                expected_size=int(asset["size"]),
            )
            record["github_asset_id"] = asset["id"]
            record["github_download_count_at_retrieval"] = asset.get("download_count")
            record["github_updated_at"] = asset.get("updated_at")
            manifest["files"].append(record)
    else:
        manifest["planned_files"] = [
            {"asset_id": a.get("id"), "name": a.get("name"), "bytes": a.get("size")}
            for a in assets
        ]

    manifest_path = destination / "manifest.json"
    write_json(manifest_path, manifest)
    write_json(output_root / "merge_bench" / "LATEST.json", {
        "dataset_id": manifest["dataset_id"],
        "release_id": release["id"],
        "manifest": manifest_path.relative_to(output_root).as_posix(),
    })
    return manifest_path


def main() -> None:
    parser = argparse.ArgumentParser(description="Fetch a version-pinned Merge-Bench release")
    parser.add_argument("--output-root", type=Path, default=Path("data/raw"))
    parser.add_argument("--force", action="store_true")
    parser.add_argument("--metadata-only", action="store_true")
    args = parser.parse_args()
    print(fetch(args.output_root, force=args.force, metadata_only=args.metadata_only))


if __name__ == "__main__":
    main()

