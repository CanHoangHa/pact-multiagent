from __future__ import annotations

import json
import subprocess
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from pact_artifact.data.mergebench_v2.replay_batch import BatchReplayConfig, run_replay_batch, semantic_config
from pact_artifact.data.mergebench_v2.runtime import effective_config_hash
from pact_artifact.data.mergebench_v2.resource_guard import GuardAction, GuardResult, ResourceSnapshot
from pact_artifact.data.mergebench_v2.supervisor import SupervisorConfig
from pact_artifact.data.mergebench_v2.runtime import normalize_semantic_artifact


def run_git(repo: Path, *args: str) -> str:
    return subprocess.check_output(["git", *args], cwd=repo, text=True).strip()


def make_conflicting_merge(repo: Path) -> None:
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


def make_plain_repo(repo: Path) -> None:
    subprocess.run(["git", "init", "-q", "-b", "main"], cwd=repo, check=True)
    subprocess.run(["git", "config", "user.email", "test@example.invalid"], cwd=repo, check=True)
    subprocess.run(["git", "config", "user.name", "replay-test"], cwd=repo, check=True)
    (repo / "README").write_text("fixture\n", encoding="utf-8")
    subprocess.run(["git", "add", "README"], cwd=repo, check=True)
    subprocess.run(["git", "commit", "-qm", "base"], cwd=repo, check=True)


class ReplayBatchTests(unittest.TestCase):
    def test_semantic_config_hash_ignores_operational_profile_but_detects_replay_change(self):
        base = {
            "max_merges": 100, "timeout_seconds": 300,
            "allow_unfiltered_fallback": False, "fetch_pr_refs": False,
            "source_identity": "source", "pipeline_version": "p", "schema_version": "s",
            "supervisor": {"max_active_repositories": 2, "cache_policy": {"root": "run-a"}},
        }
        other_runtime = dict(base)
        other_runtime["supervisor"] = {"max_active_repositories": 4, "cache_policy": {"root": "run-b"}}
        changed_replay = dict(base)
        changed_replay["max_merges"] = 50
        self.assertEqual(effective_config_hash(semantic_config(base)), effective_config_hash(semantic_config(other_runtime)))
        self.assertNotEqual(effective_config_hash(semantic_config(base)), effective_config_hash(semantic_config(changed_replay)))

    def test_batch_cli_accepts_resource_profile_overrides(self):
        from pact_artifact.data.mergebench_v2.cli import main

        with tempfile.TemporaryDirectory() as temp_dir:
            output_root = Path(temp_dir) / "output"
            with patch("pact_artifact.data.mergebench_v2.replay_batch.run_replay_batch", return_value={"status": "BATCH_COMPLETE"}) as run:
                self.assertEqual(
                    main([
                        "batch-replay",
                        "--manifest", str(Path(temp_dir) / "manifest.json"),
                        "--output-root", str(output_root),
                        "--max-logical-workers", "4",
                        "--max-active-repositories", "1",
                        "--max-git-network-slots", "2",
                        "--max-heavy-filesystem-slots", "1",
                    ]),
                    0,
                )
            config = run.call_args.args[1]
            self.assertEqual(config.supervisor.max_logical_workers, 4)
            self.assertEqual(config.supervisor.max_active_repositories, 1)
            self.assertEqual(config.supervisor.max_git_network_slots, 2)
            self.assertEqual(config.supervisor.max_heavy_filesystem_slots, 1)

    def test_batch_writes_per_repository_result_and_resumes(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            repo = root / "repo"
            repo.mkdir()
            make_conflicting_merge(repo)
            manifest = root / "manifest.json"
            manifest.write_text(
                json.dumps(
                    {
                        "schema": "pact.mergebench-v2-git-replay-manifest/1",
                        "batch_id": "test-batch",
                        "repositories": [
                            {"repository": "fixture/repo", "language": "python", "repo_path": str(repo)}
                        ],
                    }
                ),
                encoding="utf-8",
            )
            output_root = root / "output"
            class AlwaysAllowGuard:
                def check(self):
                    return GuardResult(GuardAction.ALLOW, "TEST", ResourceSnapshot(0, 100 * 1024**3))

            run_replay_batch(
                manifest,
                BatchReplayConfig(output_root=output_root, max_merges=10, timeout_seconds=10),
                resource_guard=AlwaysAllowGuard(),
            )
            summary = json.loads((output_root / "batch_result.json").read_text(encoding="utf-8"))
            self.assertEqual(summary["status"], "BATCH_COMPLETE")
            self.assertEqual(summary["counts"]["replay_complete"], 1)
            self.assertEqual(len(list((output_root / "repositories").glob("*.json"))), 1)
            result_path = next((output_root / "repositories").glob("*.json"))
            result = json.loads(result_path.read_text(encoding="utf-8"))
            self.assertEqual(result["hunk_count"], 1)
            self.assertIsNone(result["hunks"][0]["case_id"])
            self.assertIn("branch_ref", result["hunks"][0])
            self.assertIn("resolution_commit", result["hunks"][0])

            run_replay_batch(
                manifest,
                BatchReplayConfig(output_root=output_root, max_merges=10, timeout_seconds=10),
                resource_guard=AlwaysAllowGuard(),
            )
            resumed = json.loads((output_root / "batch_result.json").read_text(encoding="utf-8"))
            self.assertEqual(resumed["counts"]["resumed"], 1)

    def test_batch_uses_bounded_repository_concurrency_and_max_one_does_not_deadlock(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            repositories = []
            for index in range(3):
                repo = root / f"repo-{index}"
                repo.mkdir()
                make_plain_repo(repo)
                repositories.append(repo)
            manifest = root / "manifest.json"
            manifest.write_text(
                json.dumps({
                    "schema": "pact.mergebench-v2-git-replay-manifest/1",
                    "batch_id": "concurrency",
                    "repositories": [
                        {"repository": f"fixture/repo-{index}", "language": "python", "repo_path": str(repo)}
                        for index, repo in enumerate(repositories)
                    ],
                }),
                encoding="utf-8",
            )
            class AlwaysAllowGuard:
                def check(self):
                    return GuardResult(GuardAction.ALLOW, "TEST", ResourceSnapshot(0, 100 * 1024**3))

            active = 0
            peak = 0
            lock = threading.Lock()

            def fake_replay(*args, **kwargs):
                nonlocal active, peak
                with lock:
                    active += 1
                    peak = max(peak, active)
                time.sleep(0.05)
                with lock:
                    active -= 1
                return {"status": "REPLAY_COMPLETE", "repository": kwargs["repository"], "hunks": [], "blocks": [], "builder_records": [], "merges": []}

            with patch("pact_artifact.data.mergebench_v2.replay_batch.replay_repository", side_effect=fake_replay):
                summary = run_replay_batch(
                    manifest,
                    BatchReplayConfig(
                        output_root=root / "output",
                        supervisor=SupervisorConfig(max_logical_workers=4, max_active_repositories=2),
                    ),
                    resource_guard=AlwaysAllowGuard(),
                )
            self.assertEqual(summary["status"], "BATCH_COMPLETE")
            self.assertLessEqual(peak, 2)
            self.assertGreaterEqual(peak, 2)
            self.assertEqual([entry["repository"] for entry in summary["repositories"]], ["fixture/repo-0", "fixture/repo-1", "fixture/repo-2"])

            with patch("pact_artifact.data.mergebench_v2.replay_batch.replay_repository", side_effect=fake_replay):
                one_summary = run_replay_batch(
                    manifest,
                    BatchReplayConfig(
                        output_root=root / "output-one",
                        supervisor=SupervisorConfig(max_logical_workers=2, max_active_repositories=1),
                    ),
                    resource_guard=AlwaysAllowGuard(),
                )
            self.assertEqual(one_summary["status"], "BATCH_COMPLETE")

    def test_checkpoint_rejects_changed_semantic_config(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            repo = root / "repo"
            repo.mkdir()
            make_plain_repo(repo)
            manifest = root / "manifest.json"
            manifest.write_text(json.dumps({
                "schema": "pact.mergebench-v2-git-replay-manifest/1",
                "batch_id": "identity",
                "repositories": [{"repository": "fixture/identity", "language": "python", "repo_path": str(repo)}],
            }), encoding="utf-8")
            class AlwaysAllowGuard:
                def check(self):
                    return GuardResult(GuardAction.ALLOW, "TEST", ResourceSnapshot(0, 100 * 1024**3))

            result = {"status": "REPLAY_COMPLETE", "repository": "fixture/identity", "hunks": [], "blocks": [], "builder_records": [], "merges": [], "runtime_metadata": {}}
            with patch("pact_artifact.data.mergebench_v2.replay_batch.replay_repository", return_value=result):
                run_replay_batch(manifest, BatchReplayConfig(output_root=root / "output", max_merges=5), resource_guard=AlwaysAllowGuard())
            with self.assertRaisesRegex(ValueError, "identity mismatch"):
                run_replay_batch(manifest, BatchReplayConfig(output_root=root / "output", max_merges=6), resource_guard=AlwaysAllowGuard())

    def test_crash_resume_skips_out_of_order_completed_repositories(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            repositories = []
            for index in range(3):
                repo = root / f"repo-{index}"
                repo.mkdir()
                make_plain_repo(repo)
                repositories.append(repo)
            manifest = root / "manifest.json"
            manifest.write_text(json.dumps({
                "schema": "pact.mergebench-v2-git-replay-manifest/1",
                "batch_id": "crash-resume",
                "repositories": [
                    {"repository": f"fixture/crash-{index}", "language": "python", "repo_path": str(repo)}
                    for index, repo in enumerate(repositories)
                ],
            }), encoding="utf-8")
            class AlwaysAllowGuard:
                def check(self):
                    return GuardResult(GuardAction.ALLOW, "TEST", ResourceSnapshot(0, 100 * 1024**3))

            from pact_artifact.data.mergebench_v2.replay_batch import load_replay_manifest
            loaded = load_replay_manifest(manifest)
            snapshots = {item["repository"]: item["snapshot_identity"] for item in loaded["repositories"]}
            calls = []
            first_run = True

            def fake_replay(*args, **kwargs):
                nonlocal first_run
                repository = kwargs["repository"]
                calls.append(repository)
                if first_run and repository.endswith("crash-0"):
                    time.sleep(0.1)
                    raise RuntimeError("simulated worker crash")
                return {
                    "status": "REPLAY_COMPLETE",
                    "repository": repository,
                    "hunks": [], "blocks": [], "builder_records": [], "merges": [],
                    "runtime_metadata": {"snapshot_identity": snapshots[repository]},
                }

            original_summary = __import__("pact_artifact.data.mergebench_v2.replay_batch", fromlist=["_write_batch_summary"])._write_batch_summary
            summary_calls = 0

            def crash_after_first_summary(*args, **kwargs):
                nonlocal summary_calls
                summary_calls += 1
                if summary_calls == 2:
                    raise RuntimeError("simulated coordinator crash")
                return original_summary(*args, **kwargs)

            with patch("pact_artifact.data.mergebench_v2.replay_batch.replay_repository", side_effect=fake_replay), patch(
                "pact_artifact.data.mergebench_v2.replay_batch._write_batch_summary", side_effect=crash_after_first_summary
            ):
                with self.assertRaisesRegex(RuntimeError, "simulated coordinator crash"):
                    run_replay_batch(
                        manifest,
                        BatchReplayConfig(
                            output_root=root / "output",
                            supervisor=SupervisorConfig(max_logical_workers=3, max_active_repositories=3),
                        ),
                        resource_guard=AlwaysAllowGuard(),
                    )

            first_calls = list(calls)
            self.assertIn("fixture/crash-1", first_calls)
            checkpoint = json.loads((root / "output" / "batch_checkpoint.json").read_text(encoding="utf-8"))
            self.assertEqual(checkpoint["next_repository_index"], 0)
            self.assertIn(1, checkpoint["completed_repository_indices"])
            self.assertIn(2, checkpoint["completed_repository_indices"])

            first_run = False
            calls.clear()
            with patch("pact_artifact.data.mergebench_v2.replay_batch.replay_repository", side_effect=fake_replay):
                summary = run_replay_batch(
                    manifest,
                    BatchReplayConfig(
                        output_root=root / "output",
                        supervisor=SupervisorConfig(max_logical_workers=3, max_active_repositories=3),
                    ),
                    resource_guard=AlwaysAllowGuard(),
                )
            self.assertEqual(calls, ["fixture/crash-0"])
            self.assertEqual(summary["status"], "BATCH_COMPLETE")
            self.assertGreaterEqual(summary["counts"]["resumed"], 2)
            final_checkpoint = json.loads((root / "output" / "batch_checkpoint.json").read_text(encoding="utf-8"))
            self.assertEqual(final_checkpoint["next_repository_index"], 3)

    def test_resource_guard_stops_new_repository_scheduling_without_losing_active_result(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            repos = []
            for index in range(2):
                repo = root / f"guard-{index}"
                repo.mkdir()
                make_plain_repo(repo)
                repos.append(repo)
            manifest = root / "manifest.json"
            manifest.write_text(json.dumps({
                "schema": "pact.mergebench-v2-git-replay-manifest/1",
                "batch_id": "guard",
                "repositories": [
                    {"repository": f"fixture/guard-{index}", "language": "python", "repo_path": str(repo)}
                    for index, repo in enumerate(repos)
                ],
            }), encoding="utf-8")
            calls = []

            class StopAfterFirstCheck:
                def __init__(self):
                    self.checks = 0

                def check(self):
                    self.checks += 1
                    action = GuardAction.ALLOW if self.checks == 1 else GuardAction.STOP_SCHEDULING
                    return GuardResult(action, "TEST_STOP", ResourceSnapshot(0, 100 * 1024**3))

            def fake_replay(*args, **kwargs):
                calls.append(kwargs["repository"])
                return {"status": "REPLAY_COMPLETE", "repository": kwargs["repository"], "hunks": [], "blocks": [], "builder_records": [], "merges": [], "runtime_metadata": {}}

            with patch("pact_artifact.data.mergebench_v2.replay_batch.replay_repository", side_effect=fake_replay):
                summary = run_replay_batch(
                    manifest,
                    BatchReplayConfig(output_root=root / "output", supervisor=SupervisorConfig(max_logical_workers=2, max_active_repositories=1)),
                    resource_guard=StopAfterFirstCheck(),
                )
            self.assertEqual(calls, ["fixture/guard-0"])
            self.assertEqual(summary["status"], "BATCH_PAUSED_RESOURCE_GUARD")
            self.assertTrue((root / "output" / "batch_checkpoint.json").exists())

    def test_sequential_and_concurrent_outputs_are_semantically_equivalent(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            repos = []
            for index in range(2):
                repo = root / f"oracle-{index}"
                repo.mkdir()
                make_conflicting_merge(repo)
                repos.append(repo)
            manifest = root / "manifest.json"
            manifest.write_text(json.dumps({
                "schema": "pact.mergebench-v2-git-replay-manifest/1",
                "batch_id": "oracle",
                "repositories": [
                    {"repository": f"fixture/oracle-{index}", "language": "python", "repo_path": str(repo)}
                    for index, repo in enumerate(repos)
                ],
            }), encoding="utf-8")
            class AlwaysAllowGuard:
                def check(self):
                    return GuardResult(GuardAction.ALLOW, "TEST", ResourceSnapshot(0, 100 * 1024**3))

            sequential = run_replay_batch(
                manifest,
                BatchReplayConfig(
                    output_root=root / "sequential",
                    supervisor=SupervisorConfig(max_logical_workers=1, max_active_repositories=1),
                ),
                resource_guard=AlwaysAllowGuard(),
            )
            concurrent = run_replay_batch(
                manifest,
                BatchReplayConfig(
                    output_root=root / "concurrent",
                    supervisor=SupervisorConfig(max_logical_workers=2, max_active_repositories=2),
                ),
                resource_guard=AlwaysAllowGuard(),
            )
            self.assertEqual(sequential["status"], "BATCH_COMPLETE")
            self.assertEqual(concurrent["status"], "BATCH_COMPLETE")
            for sequential_entry, concurrent_entry in zip(sequential["repositories"], concurrent["repositories"]):
                sequential_artifact = json.loads(Path(sequential_entry["result_path"]).read_text(encoding="utf-8"))
                concurrent_artifact = json.loads(Path(concurrent_entry["result_path"]).read_text(encoding="utf-8"))
                self.assertEqual(normalize_semantic_artifact(sequential_artifact), normalize_semantic_artifact(concurrent_artifact))


if __name__ == "__main__":
    unittest.main()
