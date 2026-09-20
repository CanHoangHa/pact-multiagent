from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from pact_artifact.data.mergebench_v2.replay_batch import BatchReplayConfig, load_replay_manifest
from pact_artifact.data.mergebench_v2.runtime import (
    canonical_remote_identity,
    effective_config_hash,
    manifest_hash,
    normalize_semantic_artifact,
    repository_snapshot_identity,
    repository_uid,
    resolve_runtime_repository,
    worktree_path,
    cleanup_orphan_worktrees,
)
from pact_artifact.data.mergebench_v2.supervisor import ResourceSlots, SupervisorConfig


def git(repo: Path, *args: str) -> str:
    return subprocess.check_output(["git", *args], cwd=repo, text=True).strip()


def make_repo(path: Path, remote: str | None = None) -> Path:
    path.mkdir(parents=True)
    subprocess.run(["git", "init", "-q", "-b", "main"], cwd=path, check=True)
    subprocess.run(["git", "config", "user.name", "runtime-test"], cwd=path, check=True)
    subprocess.run(["git", "config", "user.email", "runtime@example.invalid"], cwd=path, check=True)
    (path / "README").write_text("fixture\n", encoding="utf-8")
    subprocess.run(["git", "add", "README"], cwd=path, check=True)
    subprocess.run(["git", "commit", "-qm", "fixture"], cwd=path, check=True)
    if remote:
        subprocess.run(["git", "remote", "add", "origin", remote], cwd=path, check=True)
    return path


class ReplayRuntimeTests(unittest.TestCase):
    def test_remote_identity_normalizes_protocol_git_suffix_and_github_case(self):
        values = {
            canonical_remote_identity("https://GitHub.com/Acme/Widget.git"),
            canonical_remote_identity("git@github.com:acme/widget.git"),
            canonical_remote_identity("ssh://git@github.com/ACME/Widget"),
        }
        self.assertEqual(values, {"github.com/acme/widget"})

    def test_non_github_uid_includes_host_and_physical_path_does_not_matter(self):
        first = repository_uid("team/widget", "https://git.example/team/widget.git")
        second = repository_uid("team/widget", "ssh://git@git.example/team/widget")
        self.assertEqual(first, second)
        self.assertEqual(first, repository_uid("team/widget", "git.example/team/widget"))
        self.assertNotEqual(first, repository_uid("team/widget", "https://other.example/team/widget"))

    def test_worktree_path_is_repository_scoped(self):
        path = worktree_path(Path("/native/worktrees"), "uid123", 7, "abcdef1234567890")
        self.assertEqual(path, (Path("/native/worktrees").expanduser().resolve() / "uid123" / "0007_abcdef123456"))

    def test_runtime_repo_is_atomically_cloned_under_git_root(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = make_repo(root / "source", "https://github.com/acme/widget.git")
            runtime = resolve_runtime_repository(
                source,
                "Acme/Widget",
                git_root=root / "git",
                required_snapshot=repository_snapshot_identity(source, 10),
                timeout_seconds=10,
            )
            self.assertEqual(runtime.repository_uid, repository_uid("Acme/Widget", "https://github.com/acme/widget.git"))
            self.assertTrue(os.path.samefile(runtime.path, root / "git" / runtime.repository_uid))
            self.assertNotEqual(runtime.path, source.resolve())
            self.assertEqual(git(runtime.path, "rev-parse", "HEAD"), git(source, "rev-parse", "HEAD"))
            self.assertFalse(any(path.name.startswith(runtime.path.name + ".partial") for path in (root / "git").iterdir()))

    def test_wrong_published_runtime_repo_fails_closed(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = make_repo(root / "source", "https://github.com/acme/widget.git")
            wrong = make_repo(root / "git" / repository_uid("Acme/Widget"), "https://github.com/other/repo.git")
            with self.assertRaisesRegex(ValueError, "identity|remote|snapshot"):
                resolve_runtime_repository(
                    source,
                    "Acme/Widget",
                    git_root=root / "git",
                    required_snapshot=repository_snapshot_identity(source, 10),
                    timeout_seconds=10,
                )
            self.assertTrue((wrong / ".git").exists())

    def test_partial_runtime_directory_is_not_reused_after_crash(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = make_repo(root / "source", "https://github.com/acme/partial.git")
            uid = repository_uid("Acme/Partial", "https://github.com/acme/partial.git")
            git_root = root / "git"
            git_root.mkdir()
            partial = git_root / f".{uid}.partial-crashed"
            partial.mkdir()
            (partial / "not-a-repository").write_text("partial", encoding="utf-8")
            runtime = resolve_runtime_repository(
                source,
                "Acme/Partial",
                git_root=git_root,
                required_snapshot=repository_snapshot_identity(source, 10),
                timeout_seconds=10,
            )
            self.assertTrue(runtime.path.exists())
            self.assertFalse(partial.exists())

    def test_orphan_cleanup_is_limited_to_expected_uid_run_namespace(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            repo = make_repo(root / "repo", "https://github.com/acme/cleanup.git")
            uid = repository_uid("Acme/Cleanup", "https://github.com/acme/cleanup.git")
            worktrees = root / "worktrees"
            expected = worktree_path(worktrees, uid, 0, git(repo, "rev-parse", "HEAD"))
            sibling = worktree_path(worktrees, uid, 99, git(repo, "rev-parse", "HEAD"))
            expected.parent.mkdir(parents=True)
            subprocess.run(["git", "worktree", "add", "--detach", str(expected), "HEAD"], cwd=repo, check=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
            sibling.parent.mkdir(parents=True, exist_ok=True)
            subprocess.run(["git", "worktree", "add", "--detach", str(sibling), "HEAD"], cwd=repo, check=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
            audit = cleanup_orphan_worktrees(
                repo,
                worktrees,
                uid,
                run_id="resume-run",
                timeout_seconds=10,
                expected_paths=[expected],
            )
            self.assertEqual(audit["removed"], [str(expected)])
            self.assertFalse(expected.exists())
            self.assertTrue(sibling.exists())
            subprocess.run(["git", "worktree", "remove", "--force", str(sibling)], cwd=repo, check=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)

    def test_manifest_rejects_canonical_duplicate_identity_and_resolved_path(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            repo = make_repo(root / "repo", "https://github.com/acme/widget.git")
            manifest = root / "manifest.json"
            manifest.write_text(
                json.dumps(
                    {
                        "schema": "pact.mergebench-v2-git-replay-manifest/1",
                        "batch_id": "runtime-tests",
                        "repositories": [
                            {"repository": "Acme/Widget", "language": "python", "repo_path": str(repo)},
                            {"repository": "acme/widget", "language": "python", "repo_path": str(repo)},
                        ],
                    }
                ),
                encoding="utf-8",
            )
            with self.assertRaisesRegex(ValueError, "duplicate"):
                load_replay_manifest(manifest)

    def test_run_hashes_are_stable_and_config_includes_semantic_settings(self):
        manifest = {"schema": "manifest/1", "repositories": [{"repository": "a/r", "snapshot_identity": "snap"}]}
        self.assertEqual(manifest_hash(manifest), manifest_hash(json.loads(json.dumps(manifest))))
        base = effective_config_hash({"max_merges": 5, "fetch_pr_refs": False, "source_identity": "source-a"})
        changed = effective_config_hash({"max_merges": 6, "fetch_pr_refs": False, "source_identity": "source-a"})
        self.assertNotEqual(base, changed)
        self.assertEqual(BatchReplayConfig(output_root=Path("out"), git_root=Path("git"), worktree_root=Path("wt")).git_root, Path("git"))

    def test_resource_slots_record_thread_safe_wait_hold_and_acquisition(self):
        slots = ResourceSlots(
            SupervisorConfig(
                max_logical_workers=2,
                max_active_repositories=1,
                max_git_network_slots=1,
                max_cpu_analysis_slots=1,
                max_heavy_filesystem_slots=1,
                max_build_test_slots=1,
            )
        )
        with slots.held("git_network"):
            pass
        telemetry = slots.telemetry()["git_network"]
        self.assertEqual(telemetry["acquisition_count"], 1)
        self.assertGreaterEqual(telemetry["wait_seconds"], 0)
        self.assertGreaterEqual(telemetry["hold_seconds"], 0)

    def test_resource_slot_order_rejects_reverse_acquisition(self):
        slots = ResourceSlots(SupervisorConfig(max_active_repositories=1, max_git_network_slots=1, max_heavy_filesystem_slots=1))
        with slots.held("heavy_filesystem"):
            with self.assertRaisesRegex(RuntimeError, "order violation"):
                with slots.held("git_network"):
                    pass

    def test_resource_slot_capacity_is_bounded_and_wait_is_measured(self):
        slots = ResourceSlots(SupervisorConfig(max_active_repositories=1, max_git_network_slots=1, max_heavy_filesystem_slots=1))
        active = 0
        peak = 0
        lock = __import__("threading").Lock()

        def worker():
            nonlocal active, peak
            with slots.held("git_network"):
                with lock:
                    active += 1
                    peak = max(peak, active)
                __import__("time").sleep(0.03)
                with lock:
                    active -= 1

        with ThreadPoolExecutor(max_workers=3) as pool:
            list(pool.map(lambda _: worker(), range(3)))
        telemetry = slots.telemetry()["git_network"]
        self.assertEqual(peak, 1)
        self.assertEqual(telemetry["acquisition_count"], 3)
        self.assertGreater(telemetry["wait_seconds"], 0)

    def test_semantic_normalizer_removes_runtime_fields_but_keeps_provenance(self):
        first = {
            "repository": "acme/widget",
            "hunks": [{"case_id": None, "merge_commit": "abc", "conflict_content": "same"}],
            "runtime_metadata": {"repository_path": "F:/one", "resource_telemetry": {"git_network": {}}},
            "run_identity": {"manifest_hash": "one"},
            "merges": [{"merge_duration_seconds": 1.0, "merge_commit": "abc"}],
        }
        second = {
            **first,
            "runtime_metadata": {"repository_path": "/home/tiennam/two"},
            "run_identity": {"manifest_hash": "two"},
            "merges": [{"merge_duration_seconds": 99.0, "merge_commit": "abc"}],
        }
        self.assertEqual(normalize_semantic_artifact(first), normalize_semantic_artifact(second))
        changed = {**second, "hunks": [{"case_id": None, "merge_commit": "abc", "conflict_content": "changed"}]}
        self.assertNotEqual(normalize_semantic_artifact(first), normalize_semantic_artifact(changed))

    def test_replay_batch_import_does_not_require_parquet_extra(self):
        probe = subprocess.run(
            [sys.executable, "-c", "import sys; sys.modules['pyarrow'] = None; import pact_artifact.data.mergebench_v2.replay_batch"],
            cwd=Path(__file__).parents[1],
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            check=False,
        )
        self.assertEqual(probe.returncode, 0, probe.stdout)


if __name__ == "__main__":
    unittest.main()
