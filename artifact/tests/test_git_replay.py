from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from pact_artifact.data.mergebench_v2.replay_runner import (
    ReplayConfig,
    annotate_official_matches,
    discover_merges,
    ensure_replay_objects,
    parse_conflict_hunks,
    promote_replay_result,
    replay_repository,
)
from pact_artifact.data.mergebench_v2.runtime import repository_uid
from pact_artifact.data.mergebench_v2.supervisor import ResourceSlots, SupervisorConfig
from pact_artifact.data.mergebench_v2.cli import main


def run_git(repo: Path, *args: str) -> str:
    return subprocess.check_output(["git", *args], cwd=repo, text=True).strip()


class GitReplayTests(unittest.TestCase):
    def test_replay_config_canonicalizes_worktree_root(self):
        config = ReplayConfig(worktree_root=Path("relative-worktrees"))
        self.assertTrue(config.worktree_root.is_absolute())

    def test_replay_config_accepts_independent_git_root(self):
        config = ReplayConfig(worktree_root=Path("relative-worktrees"), git_root=Path("relative-git"))
        self.assertTrue(config.git_root.is_absolute())

    def test_official_match_requires_unique_fingerprint(self):
        records = [{"question_answer_fingerprint": "fp", "candidate_key": "0"}]
        official = [{"case_id": "case-1", "content_hash": "fp"}]
        matched = annotate_official_matches(records, official)
        self.assertEqual(matched[0]["mapping_status"], "VERIFIED")
        self.assertEqual(matched[0]["case_id"], "case-1")

        ambiguous = annotate_official_matches(
            records,
            [
                {"case_id": "case-1", "content_hash": "fp"},
                {"case_id": "case-2", "content_hash": "fp"},
            ],
        )
        self.assertEqual(ambiguous[0]["mapping_status"], "AMBIGUOUS")
        self.assertIsNone(ambiguous[0]["case_id"])

    def test_conflict_parser_preserves_each_side_and_line_ranges(self):
        conflict = (
            "prefix\n"
            "<<<<<<< HEAD\n"
            "ours one\n"
            "ours two\n"
            "=======\n"
            "theirs one\n"
            ">>>>>>> feature\n"
            "middle\n"
            "<<<<<<< HEAD\n"
            "ours three\n"
            "=======\n"
            "theirs three\n"
            "theirs four\n"
            ">>>>>>> feature\n"
        )

        rows = parse_conflict_hunks(
            conflict,
            repository="fixture/repo",
            merge_commit="merge-sha",
            conflicted_file="sample.py",
            resolved_content="resolved\n",
        )

        self.assertEqual([row["hunk_index"] for row in rows], [0, 1])
        self.assertEqual(rows[0]["ours_content"], "ours one\nours two\n")
        self.assertEqual(rows[0]["theirs_content"], "theirs one\n")
        self.assertEqual(rows[0]["ours_start"], 3)
        self.assertEqual(rows[0]["ours_end"], 4)
        self.assertEqual(rows[0]["theirs_start"], 6)
        self.assertEqual(rows[0]["theirs_end"], 6)
        self.assertEqual(rows[0]["resolved_content"], "resolved\n")
        self.assertEqual(rows[0]["candidate_key"], "fixture/repo:merge-sha:sample.py:0")
        self.assertEqual(rows[0]["hunk_key"], "fixture/repo:merge-sha:sample.py:0")
        self.assertNotEqual(rows[0]["ours_sha256"], rows[0]["theirs_sha256"])

    def test_merge_discovery_limits_ref_queries_to_selected_merges(self):
        output = "m3 p3a p3b\nm1 p1a p1b\nm2 p2a p2b\n"

        def fake_run(_repo, args, _timeout, *, env=None):
            if args[:2] == ["rev-list", "--all"]:
                return 0, output, 0.0
            return 0, "refs/heads/main\n", 0.0

        with patch("pact_artifact.data.mergebench_v2.replay_runner._run_git", side_effect=fake_run) as mocked:
            merges = discover_merges(Path("/tmp/fixture-repo"), max_merges=1)

        self.assertEqual([merge.commit for merge in merges], ["m1"])
        self.assertEqual(mocked.call_count, 2)

    def make_conflicting_merge(self, repo: Path) -> None:
        subprocess.run(["git", "init", "-q", "-b", "main"], cwd=repo, check=True)
        subprocess.run(["git", "config", "user.email", "test@example.invalid"], cwd=repo, check=True)
        subprocess.run(["git", "config", "user.name", "replay-test"], cwd=repo, check=True)
        (repo / "sample.py").write_text("value = 1\n", encoding="utf-8")
        subprocess.run(["git", "add", "sample.py"], cwd=repo, check=True)
        subprocess.run(["git", "commit", "-qm", "base"], cwd=repo, check=True)

        subprocess.run(["git", "checkout", "-qb", "feature"], cwd=repo, check=True)
        (repo / "sample.py").write_text("value = 2\n", encoding="utf-8")
        subprocess.run(["git", "commit", "-qam", "feature change"], cwd=repo, check=True)
        subprocess.run(["git", "checkout", "-q", "main"], cwd=repo, check=True)
        (repo / "sample.py").write_text("value = 3\n", encoding="utf-8")
        subprocess.run(["git", "commit", "-qam", "main change"], cwd=repo, check=True)

        subprocess.run(["git", "merge", "--no-commit", "--no-ff", "feature"], cwd=repo, check=False)
        (repo / "sample.py").write_text("value = 4\n", encoding="utf-8")
        subprocess.run(["git", "add", "sample.py"], cwd=repo, check=True)
        subprocess.run(["git", "commit", "-qm", "resolve merge"], cwd=repo, check=True)

    def test_replay_reproduces_conflict_and_resolution_from_merge_commit(self):
        with tempfile.TemporaryDirectory() as directory:
            repo = Path(directory) / "repo"
            repo.mkdir()
            self.make_conflicting_merge(repo)
            subprocess.run(["git", "config", "--unset", "user.name"], cwd=repo, check=False)
            subprocess.run(["git", "config", "--unset", "user.email"], cwd=repo, check=False)
            worktrees = Path(directory) / "worktrees"

            merges = discover_merges(repo, max_merges=10)
            self.assertEqual(len(merges), 1)
            self.assertEqual(len(merges[0].parents), 2)
            self.assertTrue(ensure_replay_objects(repo, merges[0], timeout_seconds=10)["verified"])

            result = replay_repository(
                repo,
                repository="fixture/repo",
                language="python",
                config=ReplayConfig(worktree_root=worktrees, max_merges=10),
            )

            self.assertEqual(result["status"], "REPLAY_COMPLETE")
            self.assertEqual(result["merges_inspected"], 1)
            self.assertEqual(result["merges_replayed"], 1)
            self.assertEqual(result["conflict_blocks"], 1)
            block = result["blocks"][0]
            self.assertEqual(block["repository"], "fixture/repo")
            self.assertEqual(block["conflicted_file"], "sample.py")
            self.assertIn("<<<<<<<", block["conflict_content"])
            self.assertEqual(block["resolved_content"], "value = 4\n")
            self.assertEqual(block["replay_status"], "REPLAYED")
            self.assertEqual(block["resolution_commit"], merges[0].commit)
            self.assertEqual(block["merge_exit_code"], 1)
            self.assertTrue(block["replay_verified"])
            self.assertEqual(block["branch_ref"], "refs/heads/main")
            self.assertEqual(len(result["hunks"]), 1)
            self.assertIsNone(result["hunks"][0]["case_id"])
            self.assertEqual(list(worktrees.rglob("*")), [])

            official = [{
                "case_id": "case-1",
                "content_hash": result["builder_records"][0]["question_answer_fingerprint"],
            }]
            promoted = promote_replay_result(result, official)
            self.assertEqual(promoted["verified_case_count"], 1)
            self.assertEqual(promoted["hunks"][0]["case_id"], "case-1")
            self.assertEqual(promoted["hunks"][0]["mapping_status"], "VERIFIED")

            legacy = {**result, "hunks": []}
            backfilled = promote_replay_result(legacy, [])
            self.assertEqual(backfilled["hunk_count"], 1)
            self.assertIsNone(backfilled["hunks"][0]["case_id"])

    def test_cli_replay_writes_atomic_result(self):
        with tempfile.TemporaryDirectory() as directory:
            repo = Path(directory) / "repo"
            repo.mkdir()
            self.make_conflicting_merge(repo)
            output = Path(directory) / "replay.json"
            exit_code = main([
                "replay",
                "--repo-path", str(repo),
                "--repository", "fixture/repo",
                "--language", "python",
                "--worktree-root", str(Path(directory) / "worktrees"),
                "--output", str(output),
                "--max-merges", "10",
            ])
            self.assertEqual(exit_code, 0)
            self.assertTrue(output.exists())
            self.assertNotIn(".tmp", output.name)

    def test_replay_uses_native_git_root_and_repository_worktree_namespace(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            repo = root / "repo"
            repo.mkdir()
            self.make_conflicting_merge(repo)
            subprocess.run(["git", "remote", "add", "origin", "https://github.com/fixture/repo.git"], cwd=repo, check=True)
            git_root = root / "native-git"
            worktree_root = root / "native-worktrees"
            result = replay_repository(
                repo,
                repository="fixture/repo",
                language="python",
                config=ReplayConfig(worktree_root=worktree_root, git_root=git_root, max_merges=10),
            )
            uid = repository_uid("fixture/repo", "https://github.com/fixture/repo.git")
            self.assertEqual(result["repository_uid"], uid)
            self.assertTrue(
                os.path.samefile(Path(result["runtime_metadata"]["repository_path"]), git_root / uid)
            )
            self.assertEqual(result["hunks"][0]["repository"], "fixture/repo")
            self.assertFalse(any((worktree_root / uid).rglob("*")) if (worktree_root / uid).exists() else False)

    def test_replay_reports_heavy_filesystem_stage_without_holding_network_slot(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            repo = root / "repo"
            repo.mkdir()
            self.make_conflicting_merge(repo)
            slots = ResourceSlots(SupervisorConfig(max_active_repositories=1, max_git_network_slots=1, max_heavy_filesystem_slots=1))
            replay_repository(
                repo,
                repository="fixture/repo",
                language="python",
                config=ReplayConfig(worktree_root=root / "worktrees", max_merges=10),
                resource_slots=slots,
            )
            telemetry = slots.telemetry()
            self.assertGreaterEqual(telemetry["heavy_filesystem"]["acquisition_count"], 2)
            self.assertEqual(telemetry["git_network"]["acquisition_count"], 0)


if __name__ == "__main__":
    unittest.main()
