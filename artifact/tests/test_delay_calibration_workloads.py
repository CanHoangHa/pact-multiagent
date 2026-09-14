from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from pact_artifact.data.delay_calibration.repository import materialize_repository, preflight_repository
from pact_artifact.data.delay_calibration.models import WorkloadSpec
from pact_artifact.data.delay_calibration.workload_select import check_workload_environment, load_workload_manifest, screen_k1_baselines, validate_workloads


def workload_dict(**overrides):
    value = {
        "workload_id": "w1",
        "repository_id": "example/repo",
        "repository_path": "repos/example",
        "repository_commit": "abc123",
        "command": ["python", "-c", "print('ok')"],
        "timeout_seconds": 30,
        "size_stratum": "small",
        "runtime_class": "short",
        "fold": "calibration",
        "network_required": False,
    }
    value.update(overrides)
    return value


class WorkloadContractTests(unittest.TestCase):
    def test_manifest_requires_reproducible_execution_contract(self):
        for field in ("repository_commit", "command", "timeout_seconds", "repository_path"):
            value = workload_dict()
            value.pop(field)
            errors = validate_workloads([value])
            self.assertTrue(any(field in error for error in errors), (field, errors))

    def test_manifest_rejects_network_and_invalid_fold(self):
        errors = validate_workloads([workload_dict(network_required=True, fold="other")])
        self.assertTrue(any("network_required" in error for error in errors))
        self.assertTrue(any("fold" in error for error in errors))

    def test_manifest_rejects_duplicates_and_non_positive_timeout(self):
        errors = validate_workloads([workload_dict(timeout_seconds=0), workload_dict()])
        self.assertTrue(any("timeout_seconds" in error for error in errors))
        self.assertTrue(any("duplicate" in error for error in errors))

    def test_load_manifest_and_screen_excludes_marked_warmup(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "manifest.json"
            path.write_text('{"workloads": [' + __import__("json").dumps(workload_dict()) + "]}", encoding="utf-8")
            workloads = load_workload_manifest(path)
        self.assertEqual(workloads[0].workload_id, "w1")

        calls = []

        def runner(workload, repetition, warmup):
            calls.append((repetition, warmup))
            return {"status": "pass", "turnaround_seconds": 10.0 + repetition}

        result = screen_k1_baselines(workloads, runner, measured_repetitions=3, warmup=True)
        self.assertEqual(result["workloads"]["w1"]["measured_count"], 3)
        self.assertEqual(result["workloads"]["w1"]["warmup_count"], 1)
        self.assertEqual(len(calls), 4)

    def test_environment_check_rejects_missing_or_unpinned_checkout(self):
        errors = check_workload_environment([workload_dict(repository_path="missing-checkout")])
        self.assertTrue(any("repository_path" in error for error in errors))

    def test_manifest_accepts_explicit_bare_cache_locator(self):
        value = workload_dict(
            repository_path=None,
            repository_locator="cache/org__repo",
            locator_mode="bare_cache",
            workspace_mode="clone_local",
        )
        errors = validate_workloads([value])
        self.assertFalse(errors, errors)
        workload = load_workload_manifest_from_value(value)
        self.assertEqual(workload.repository_locator, "cache/org__repo")
        self.assertEqual(workload.locator_mode, "bare_cache")

    def test_bare_cache_preflight_and_materialization_pin_revision_without_mutating_source(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "org__repo"
            checkout = root / "seed"
            __import__("subprocess").run(["git", "init", "--bare", str(source)], check=True, capture_output=True)
            __import__("subprocess").run(["git", "clone", str(source), str(checkout)], check=True, capture_output=True)
            (checkout / "hello.txt").write_text("hello", encoding="utf-8")
            __import__("subprocess").run(["git", "-C", str(checkout), "add", "hello.txt"], check=True, capture_output=True)
            __import__("subprocess").run(["git", "-C", str(checkout), "-c", "user.email=test@example.com", "-c", "user.name=test", "commit", "-m", "seed"], check=True, capture_output=True)
            revision = __import__("subprocess").run(["git", "-C", str(checkout), "rev-parse", "HEAD"], check=True, text=True, capture_output=True).stdout.strip()
            __import__("subprocess").run(["git", "-C", str(checkout), "push", "origin", "HEAD"], check=True, capture_output=True)
            workload = WorkloadSpec.from_dict(workload_dict(repository_id="org/repo", repository_path=str(source), repository_commit=revision, locator_mode="bare_cache", workspace_mode="clone_local"))
            preflight = preflight_repository(workload)
            self.assertTrue(preflight["valid"], preflight)
            self.assertTrue(preflight["identity_verified"])
            materialized = materialize_repository(workload, root / "requests" / "request-1")
            self.assertEqual(materialized.resolved_revision, revision)
            self.assertTrue((materialized.execution_path / "hello.txt").exists())
            self.assertEqual(__import__("subprocess").run(["git", "-C", str(source), "rev-parse", "HEAD"], check=True, text=True, capture_output=True).stdout.strip(), revision)


if __name__ == "__main__":
    unittest.main()


def load_workload_manifest_from_value(value):
    return WorkloadSpec.from_dict(value)
