import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from pact_artifact.data.mergebench_v2.branch_change import (
    ExtractionPolicy,
    extract_repository,
    resource_id_for_path,
    run_branch_change_extraction,
)
from pact_artifact.data.mergebench_v2.runtime import repository_uid


def git(repo: Path, *args: str) -> str:
    result = subprocess.run(
        ["git", *args], cwd=repo, check=True, text=True,
        encoding="utf-8", stdout=subprocess.PIPE, stderr=subprocess.PIPE,
    )
    return result.stdout.strip()


def make_repo(root: Path) -> tuple[Path, str, str, str, str]:
    uid = repository_uid("owner/repo")
    repo = root / "cache" / uid
    repo.mkdir(parents=True)
    git(repo, "init", "-q")
    git(repo, "config", "user.email", "test@example.invalid")
    git(repo, "config", "user.name", "Test")
    git(repo, "remote", "add", "origin", "https://github.com/owner/repo.git")
    (repo / "same.txt").write_text("base\n", encoding="utf-8")
    (repo / "old.txt").write_text("old\n", encoding="utf-8")
    git(repo, "add", ".")
    git(repo, "commit", "-qm", "base")
    base = git(repo, "rev-parse", "HEAD")
    git(repo, "checkout", "-qb", "left")
    (repo / "same.txt").write_text("left\n", encoding="utf-8")
    (repo / "old.txt").unlink()
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "left")
    left = git(repo, "rev-parse", "HEAD")
    git(repo, "checkout", "-q", "-b", "right", base)
    (repo / "same.txt").write_text("right\n", encoding="utf-8")
    (repo / "new.txt").write_text("new\n", encoding="utf-8")
    git(repo, "add", ".")
    git(repo, "commit", "-qm", "right")
    right = git(repo, "rev-parse", "HEAD")
    tree = git(repo, "rev-parse", "right^{tree}")
    merge = subprocess.run(
        ["git", "commit-tree", tree, "-p", left, "-p", right], cwd=repo,
        input="synthetic merge\n", text=True, encoding="utf-8", check=True,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE,
    ).stdout.strip()
    return repo, base, left, right, merge


class BranchChangeTests(unittest.TestCase):
    def test_branch_change_uses_unique_merge_base_and_path_sets(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            repo, _base, left, right, merge = make_repo(root)
            row = {
                "merge_id": "merge-1", "repository_uid": repository_uid("owner/repo"),
                "repository": "owner/repo", "partition_id": "python/test",
                "merge_commit": merge, "parent_1": left, "parent_2": right,
                "cutoff_commit": left, "cutoff_timestamp": "2020-01-01T00:00:00Z",
                "label": "CONFLICT", "replay_verified": True,
            }
            result = extract_repository(repo, [row], ExtractionPolicy())
            self.assertEqual(result["status"], "SUCCESS")
            overlap = result["overlaps"][0]
            self.assertEqual(overlap["intersection_count"], 1)
            self.assertEqual(overlap["union_count"], 3)
            self.assertAlmostEqual(overlap["branch_change_file_jaccard"], 1 / 3)
            self.assertEqual({c["change_type"] for c in result["footprints"][0]["changes"]}, {"M", "D"})
            self.assertEqual({c["change_type"] for c in result["footprints"][1]["changes"]}, {"M", "A"})

    def test_empty_union_is_not_applicable_and_not_zero(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            repo, base, _left, _right, merge = make_repo(root)
            row = {
                "merge_id": "merge-empty", "repository_uid": repository_uid("owner/repo"),
                "repository": "owner/repo", "partition_id": "python/test",
                "merge_commit": merge, "parent_1": base, "parent_2": base,
                "cutoff_commit": base, "cutoff_timestamp": "2020-01-01T00:00:00Z",
                "label": "CLEAN", "replay_verified": True,
            }
            result = extract_repository(repo, [row], ExtractionPolicy())
            overlap = result["overlaps"][0]
            self.assertEqual(overlap["status"], "NOT_APPLICABLE")
            self.assertIsNone(overlap["branch_change_file_jaccard"])
            self.assertEqual(overlap["reason"], "EMPTY_UNION")

    def test_missing_object_is_explicit_failure(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            repo, _base, left, _right, merge = make_repo(root)
            row = {
                "merge_id": "merge-missing", "repository_uid": repository_uid("owner/repo"),
                "repository": "owner/repo", "partition_id": "python/test",
                "merge_commit": merge, "parent_1": left, "parent_2": "0" * 40,
                "cutoff_commit": left, "cutoff_timestamp": "2020-01-01T00:00:00Z",
                "label": "CLEAN", "replay_verified": True,
            }
            result = extract_repository(repo, [row], ExtractionPolicy())
            self.assertEqual(result["status"], "MISSING_INPUT")
            self.assertIn("missing", result["reason"].lower())

    def test_resource_id_does_not_depend_on_absolute_runtime_path(self):
        uid_a = repository_uid("owner/repo")
        uid_b = repository_uid("other/repo")
        self.assertEqual(
            resource_id_for_path(uid_a, b"src/file.py"),
            resource_id_for_path(uid_a, b"src/file.py"),
        )
        self.assertNotEqual(
            resource_id_for_path(uid_a, b"src/file.py"),
            resource_id_for_path(uid_b, b"src/file.py"),
        )

    def test_full_run_writes_v3_join_and_resume_checkpoint(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            repo, _base, left, right, merge = make_repo(root)
            modeling = root / "modeling.jsonl"
            features = root / "features.jsonl"
            uid = repository_uid("owner/repo")
            row = {
                "merge_id": "merge-1", "repository_uid": uid,
                "repository": "owner/repo", "partition_id": "python/test",
                "merge_commit": merge, "parent_1": left, "parent_2": right,
                "cutoff_commit": left, "cutoff_timestamp": "2020-01-01T00:00:00Z",
                "label": "CONFLICT", "replay_verified": True,
                "eligible_for_modeling": True,
            }
            modeling.write_text(json.dumps(row) + "\n", encoding="utf-8")
            features.write_text(json.dumps({
                "merge_id": "merge-1", "repository_uid": uid, "split": "discovery",
                "label": "CONFLICT", "features": {}, "leakage_audit_status": "PASS",
            }) + "\n", encoding="utf-8")
            output = root / "out"
            result = run_branch_change_extraction(
                modeling, features, root / "cache", output,
                policy=ExtractionPolicy(workers=1),
            )
            self.assertEqual(result["status"], "COMPLETE")
            feature = json.loads((output / "feature_table_v3.jsonl").read_text(encoding="utf-8"))
            self.assertEqual(feature["features"]["branch_change_file_jaccard"]["status"], "AVAILABLE")
            checkpoint = json.loads((output / "checkpoint.json").read_text(encoding="utf-8"))
            self.assertEqual(checkpoint["status"], "COMPLETE")


if __name__ == "__main__":
    unittest.main()
