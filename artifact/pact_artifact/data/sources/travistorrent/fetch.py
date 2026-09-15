from __future__ import annotations

import argparse
from pathlib import Path

from ...common import base_manifest, download_file, http_json, require_fields, write_json


ARTICLE_ID = 19314170
API_URL = f"https://api.figshare.com/v2/articles/{ARTICLE_ID}"
SOURCE_URL = f"https://figshare.com/articles/dataset/TravisTorrent/{ARTICLE_ID}"
ARTICLE_VERSION = 1
FIGSHARE_FILE_ID = 34303124
PREFERRED_FILE = "final-2017-01-25.csv.gz"
EXPECTED_BYTES = 264607174
EXPECTED_SHA256 = "d04ad99ddfb2220ca8d7e7fdae63820a853d2b4a022705d46550691471fee0dc"


def _select_csv(files: list[dict]) -> dict:
    exact = [
        item for item in files
        if item.get("id") == FIGSHARE_FILE_ID and item.get("name") == PREFERRED_FILE
    ]
    if exact:
        return exact[0]
    raise RuntimeError(
        f"Figshare article does not contain the pinned TravisTorrent file "
        f"id={FIGSHARE_FILE_ID}, name={PREFERRED_FILE!r}"
    )


def fetch(output_root: Path, *, force: bool = False, metadata_only: bool = False) -> Path:
    article = http_json(API_URL)
    require_fields(article, ("id", "title", "version", "modified_date"), API_URL)
    if int(article["id"]) != ARTICLE_ID or int(article["version"]) != ARTICLE_VERSION:
        raise RuntimeError(
            f"Expected immutable Figshare article {ARTICLE_ID} v{ARTICLE_VERSION}; "
            f"received article {article.get('id')} v{article.get('version')}"
        )
    selected = _select_csv(article.get("files", []))
    require_fields(selected, ("id", "name", "download_url", "size"), API_URL)
    if int(selected["size"]) != EXPECTED_BYTES:
        raise RuntimeError(f"Pinned TravisTorrent file size changed: {selected['size']} != {EXPECTED_BYTES}")

    version = str(article["version"])
    destination = output_root / "travis_torrent" / f"article-{ARTICLE_ID}-v{version}"
    destination.mkdir(parents=True, exist_ok=True)
    write_json(destination / "source_metadata.json", article)

    manifest = base_manifest(
        dataset_id=f"figshare:{ARTICLE_ID}",
        source_url=SOURCE_URL,
        version={
            "kind": "figshare_article_version",
            "article_id": article["id"],
            "version": article["version"],
            "doi": article.get("doi"),
            "modified_at": article["modified_date"],
            "file_id": selected["id"],
        },
        license_info={
            "name": (article.get("license") or {}).get("name", "CC BY 4.0"),
            "url": (article.get("license") or {}).get("url"),
        },
        labels={
            "dataset_role": "ci_delay_calibration",
            "task_family": "continuous_integration_build_jobs",
            "raw_status": "unfiltered",
            "proposal_scope": "affine_delay_and_capacity_calibration",
        },
        curation={
            "planned_sample_size": 50000,
            "sampling": "stratified_by_project_size_and_era",
            "exclusion": "discard builds with missing duration fields",
            "calibration_targets": ["alpha_r", "beta_r", "C_max", "SD_d"],
            "expected_population_builds": 2640825,
        },
    )

    if not metadata_only:
        record = download_file(
            selected["download_url"],
            destination / selected["name"],
            force=force,
            expected_size=int(selected["size"]),
            expected_md5=selected.get("supplied_md5") or selected.get("computed_md5"),
            expected_sha256=EXPECTED_SHA256,
        )
        record["figshare_file_id"] = selected["id"]
        manifest["files"].append(record)
    else:
        manifest["planned_files"] = [{
            "file_id": selected["id"],
            "name": selected["name"],
            "bytes": selected["size"],
            "source_md5": selected.get("supplied_md5") or selected.get("computed_md5"),
        }]

    manifest_path = destination / "manifest.json"
    write_json(manifest_path, manifest)
    write_json(output_root / "travis_torrent" / "LATEST.json", {
        "dataset_id": manifest["dataset_id"],
        "article_version": article["version"],
        "manifest": manifest_path.relative_to(output_root).as_posix(),
    })
    return manifest_path


def main() -> None:
    parser = argparse.ArgumentParser(description="Fetch the versioned TravisTorrent CSV dump")
    parser.add_argument("--output-root", type=Path, default=Path("data/raw"))
    parser.add_argument("--force", action="store_true")
    parser.add_argument("--metadata-only", action="store_true")
    args = parser.parse_args()
    print(fetch(args.output_root, force=args.force, metadata_only=args.metadata_only))


if __name__ == "__main__":
    main()

