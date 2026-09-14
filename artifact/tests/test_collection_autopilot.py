import os
import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch


@unittest.skipUnless(os.name == "nt", "Windows process semantics only")
class CollectionAutopilotTests(unittest.TestCase):
    def test_alive_returns_false_for_nonexistent_process(self):
        from pact_artifact.data.mergebench_v2.collection_autopilot import _alive

        self.assertFalse(_alive(4_000_000_000))

    def test_second_autopilot_cannot_acquire_same_run_lock(self):
        from pact_artifact.data.mergebench_v2.collection_autopilot import _run_lock

        with tempfile.TemporaryDirectory() as directory:
            lock = Path(directory) / "autopilot.lock"
            with _run_lock(lock, {"batch_id": "target200"}):
                with self.assertRaises(RuntimeError):
                    with _run_lock(lock, {"batch_id": "target200"}):
                        pass

    def test_hung_clone_is_recorded_and_does_not_abort_materialization(self):
        from pact_artifact.data.mergebench_v2.collection_autopilot import _materialize_target200

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            selection = root / "selection.json"
            materialization = root / "materialization.json"
            replay_manifest = root / "replay.json"
            selection.write_text(json.dumps({"repositories": [{
                "repository": "fixture/hung",
                "canonical_repository_identity": "github.com/fixture/hung",
                "partition_id": "python/test",
                "repository_uid": "hung-uid",
            }]}), encoding="utf-8")

            with patch("pact_artifact.data.mergebench_v2.collection_autopilot._git_valid", return_value=False), \
                 patch("pact_artifact.data.mergebench_v2.collection_autopilot._run_clone", side_effect=__import__("subprocess").TimeoutExpired("git clone", 900)):
                result = _materialize_target200(selection, materialization, replay_manifest, root / "git")

            self.assertEqual(result["materialization_failures"], 1)
            self.assertEqual(json.loads(replay_manifest.read_text(encoding="utf-8"))["materialization_failures"][0]["status"], "TERMINAL_FAILURE")

    def test_clone_timeout_invokes_full_tree_termination(self):
        from pact_artifact.data.mergebench_v2.collection_autopilot import _run_clone

        process = SimpleNamespace(returncode=None, pid=42, _handle=7)
        process.communicate = lambda timeout: (_ for _ in ()).throw(subprocess.TimeoutExpired("git clone", timeout))
        with patch("pact_artifact.data.mergebench_v2.collection_autopilot.subprocess.Popen", return_value=process), \
             patch("pact_artifact.data.mergebench_v2.collection_autopilot._create_kill_on_close_job", return_value=None), \
             patch("pact_artifact.data.mergebench_v2.collection_autopilot._terminate_clone_tree") as terminate:
            with self.assertRaises(subprocess.TimeoutExpired):
                _run_clone("https://example.invalid/repo.git", Path("partial"), 1)
        terminate.assert_called_once_with(process, None)


if __name__ == "__main__":
    unittest.main()
