
from __future__ import annotations

import pytest

pytest.importorskip("pandas", reason="needs the `data` extra: pip install -e '.[data]'")
pytest.importorskip("pyarrow", reason="needs the `data` extra: pip install -e '.[data]'")

pytestmark = pytest.mark.requires_data


import unittest

from pact_artifact.data.swesmith import infer_language, parse_repository, target_files
from pact_artifact.data.travistorrent import as_bool, as_float, era_of, year_of


class SweSmithNormalizerTests(unittest.TestCase):
    def test_repository_and_short_commit(self) -> None:
        self.assertEqual(
            parse_repository("swesmith/Instagram__MonkeyType.70c3acf6"),
            ("Instagram/MonkeyType", "Instagram", "MonkeyType", "70c3acf6"),
        )

    def test_target_files_are_unique_b_side_paths(self) -> None:
        patch = "diff --git a/a.py b/a.py\n@@\ndiff --git a/a.py b/a.py\n"
        self.assertEqual(target_files(patch), ["a.py"])
        self.assertEqual(infer_language(["a.py"]), "python")


class TravisTorrentNormalizerTests(unittest.TestCase):
    def test_tolerant_scalars(self) -> None:
        self.assertIsNone(as_float("\\N"))
        self.assertEqual(as_float("12.5"), 12.5)
        self.assertTrue(as_bool("TRUE"))

    def test_era(self) -> None:
        self.assertEqual(year_of("2015-02-03 10:00:00"), 2015)
        self.assertEqual(era_of(2015), "middle_2015")


if __name__ == "__main__":
    unittest.main()

