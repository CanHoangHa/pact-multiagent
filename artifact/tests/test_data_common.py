from __future__ import annotations

import hashlib
import tempfile
import unittest
from pathlib import Path

from pact_artifact.data.common import base_manifest, download_file, sha256_file, write_json
from pact_artifact.data.fetch_travistorrent import (
    FIGSHARE_FILE_ID,
    PREFERRED_FILE,
    _select_csv,
)


class DataCommonTests(unittest.TestCase):
    def test_sha256_file(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "value.bin"
            path.write_bytes(b"PACT")
            self.assertEqual(sha256_file(path), hashlib.sha256(b"PACT").hexdigest())

    def test_atomic_json_write(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "manifest.json"
            write_json(path, {"label": "raw"})
            self.assertIn('"label": "raw"', path.read_text(encoding="utf-8"))
            self.assertNotIn(b"\r\n", path.read_bytes())
            self.assertTrue(path.read_bytes().endswith(b"\n"))

    def test_travistorrent_prefers_named_standard_dump(self) -> None:
        files = [
            {"id": 2, "name": "other.csv.gz", "size": 999},
            {"id": FIGSHARE_FILE_ID, "name": PREFERRED_FILE, "size": 1},
        ]
        self.assertEqual(_select_csv(files)["size"], 1)

    def test_travistorrent_selection_rejects_wrong_file_identity(self) -> None:
        with self.assertRaises(RuntimeError):
            _select_csv([{"id": 999, "name": "final-2017-01-25.csv.gz", "size": 264607174}])

    def test_download_file_checks_sha256_for_cached_payload(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "payload"
            path.write_bytes(b"payload")
            with self.assertRaises(RuntimeError):
                download_file(
                    "https://example.invalid/payload",
                    path,
                    expected_sha256="0" * 64,
                )

    def test_manifest_has_version_and_labels(self) -> None:
        manifest = base_manifest(
            dataset_id="example",
            source_url="https://example.test",
            version={"revision": "abc"},
            license_info={"name": "MIT"},
            labels={"raw_status": "unfiltered"},
            curation={"sample": 10},
        )
        self.assertEqual(manifest["version"]["revision"], "abc")
        self.assertEqual(manifest["labels"]["raw_status"], "unfiltered")


if __name__ == "__main__":
    unittest.main()
