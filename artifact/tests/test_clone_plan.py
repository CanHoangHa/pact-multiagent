
from __future__ import annotations

import pytest

pytest.importorskip("pandas", reason="needs the `data` extra: pip install -e '.[data]'")
pytest.importorskip("pyarrow", reason="needs the `data` extra: pip install -e '.[data]'")

pytestmark = pytest.mark.requires_data


import unittest

from pact_artifact.data.clone_repositories import safe_directory_name
from pact_artifact.data.curate_swesmith_python import build_clone_plan


class ClonePlanTests(unittest.TestCase):
    def test_plan_uses_versioned_swesmith_mirror_first(self) -> None:
        import pyarrow as pa
        table = pa.Table.from_pylist([{
            "repository_id": "Instagram/MonkeyType",
            "repo_source": "swesmith/Instagram__MonkeyType.70c3acf6",
            "base_commit_short": "70c3acf6",
        }])
        row = build_clone_plan(table)[0]
        self.assertEqual(
            row["primary_clone_url"],
            "https://github.com/swesmith/Instagram__MonkeyType.70c3acf6.git",
        )
        self.assertEqual(row["fallback_clone_url"], "https://github.com/Instagram/MonkeyType.git")

    def test_local_name_has_no_directory_separator(self) -> None:
        self.assertNotIn("/", safe_directory_name("swesmith/a__b.12345678"))


if __name__ == "__main__":
    unittest.main()
