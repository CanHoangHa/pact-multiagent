import os
import tempfile
import unittest
from pathlib import Path

from pact_artifact.data.mergebench_v2.target400 import new_target400_rows, resolve_repair_manifest
from pact_artifact.data.mergebench_v2.target800 import new_target800_rows


class Target400UidExtensionTests(unittest.TestCase):
    def test_extension_uses_uid_set_difference_not_row_positions(self):
        selection200 = [
            {"repository_uid": "a", "repository": "old/a"},
            {"repository_uid": "b", "repository": "old/b"},
        ]
        selection400 = [
            {"repository_uid": "c", "repository": "new/c"},
            {"repository_uid": "a", "repository": "old/a"},
            {"repository_uid": "d", "repository": "new/d"},
            {"repository_uid": "b", "repository": "old/b"},
        ]

        rows = new_target400_rows(selection200, selection400)

        self.assertEqual({row["repository_uid"] for row in rows}, {"c", "d"})
        self.assertEqual(len(rows), 2)

    def test_repair_manifest_is_absolute_when_launched_from_other_directory(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            expected = root / "replay_target400_missing.json"
            expected.write_text("{}", encoding="utf-8")
            old = Path.cwd()
            try:
                os.chdir(root.parent)
                self.assertTrue(os.path.samefile(resolve_repair_manifest(root), expected))
            finally:
                os.chdir(old)

    def test_target800_extension_uses_uid_set_difference(self):
        selection400 = [{"repository_uid": uid} for uid in ("b", "a", "c")]
        selection800 = [{"repository_uid": uid} for uid in ("d", "a", "e", "c", "f", "b")]
        rows = new_target800_rows(selection400, selection800)
        self.assertEqual({row["repository_uid"] for row in rows}, {"d", "e", "f"})
        self.assertEqual(len(rows), 3)


if __name__ == "__main__":
    unittest.main()
