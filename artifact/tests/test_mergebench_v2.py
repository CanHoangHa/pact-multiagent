
from __future__ import annotations

import pytest

pytest.importorskip("pandas", reason="needs the `data` extra: pip install -e '.[data]'")
pytest.importorskip("pyarrow", reason="needs the `data` extra: pip install -e '.[data]'")

pytestmark = pytest.mark.requires_data


import hashlib
import tempfile
import unittest
import subprocess
from pathlib import Path

from pact_artifact.data.mergebench_v2.finalize import reject_weights_without_formula, validate_source_accounting
from pact_artifact.data.mergebench_v2.git_verify import verify_git_evidence
from pact_artifact.data.mergebench_v2.legacy import compare_legacy
from pact_artifact.data.mergebench_v2.git_cache import CacheManager, CachePolicy, FailureClass, can_evict, ensure_cache_layout
from pact_artifact.data.mergebench_v2.hunks import digest, validate_hunks
from pact_artifact.data.mergebench_v2.provenance import MappingClass, ProvenanceCandidate, choose_verified
from pact_artifact.data.mergebench_v2.quality import gate_case
from pact_artifact.data.mergebench_v2.source import case_id, content_hash, validate_source_rows
from pact_artifact.data.mergebench_v2.supervisor import LeaseBook, SupervisorConfig
from pact_artifact.data.mergebench_v2.worker import RetryPolicy, begin_transaction, promote_transaction
from pact_artifact.data.mergebench_v2.finalizer import assign_official_identity, finalize_without_git
from pact_artifact.data.mergebench_v2.streaming import BuilderConflictBlock, BuilderMerge, StreamingBuilderAdapter, build_query
from pact_artifact.data.mergebench_v2.ordering import order_blocks, order_conflict_files, order_merges
from pact_artifact.data.mergebench_v2.hydration import ensure_required_blob, read_blob
from pact_artifact.data.mergebench_v2.smoke_runner import _marker_blocks
from pact_artifact.data.mergebench_v2.partition_engine import (ExecutionMode, PartitionCheckpoint,
    PartitionScheduler, PartitionState, SupervisorConfig as EngineSupervisorConfig,
    SharedHydrationCache, official_partitions, partition_targets, total_official_target)
from pact_artifact.data.mergebench_v2.resource_guard import ResourceGuard
from pact_artifact.data.mergebench_v2.partition_finalizer import validate_global_case_identity, validate_partition_accounting
from pact_artifact.data.swesmith_sampler import select_rows
from pact_artifact.data.interaction_graph import GraphBuilder, write_graph

class V2Tests(unittest.TestCase):
    @staticmethod
    def scheduler(config, mode=ExecutionMode.DISCOVERY_ONLY):
        """Build a deterministic unit scheduler without weakening production guards."""

        guard = ResourceGuard(
            config,
            rss_reader=lambda: 0,
            disk_reader=lambda _path: config.disk_safety_floor_bytes + 1,
        )
        return PartitionScheduler(config, mode, resource_guard=guard)

    def source_row(self, i=0):
        q, a = "q", "a"; d = content_hash(q, a)
        return {"case_id":case_id("m",i,d),"content_hash":d,"official_member":"m",
                "official_row_index":i,"language":"python","split":"test","question":q,
                "answer":a,"conflict_snippet":"<<<<<<< ours\nX\n>>>>>>> theirs"}

    def test_identity_and_duplicate_rejection(self):
        row=self.source_row(); self.assertEqual(validate_source_rows([row],1),[row])
        with self.assertRaises(ValueError): validate_source_rows([row,row],2)

    def test_state_and_bounded_retry(self):
        p=RetryPolicy(max_attempts=2); self.assertTrue(p.can_retry(FailureClass.TRANSIENT_NETWORK,1)); self.assertFalse(p.can_retry(FailureClass.TEST_FAILED,1))

    def test_atomic_promotion_and_failure_isolation(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d); stage=begin_transaction(root,"r"); (stage/"manifest.json").write_text("{}")
            with self.assertRaises(ValueError): promote_transaction(stage,root/"completed",quality_gate_passed=False,artifact_complete=False)
            dest=promote_transaction(stage,root/"completed",quality_gate_passed=True,artifact_complete=True)
            self.assertTrue((dest/"manifest.json").exists()); self.assertFalse(stage.exists())

    def test_lease_handling(self):
        b=LeaseBook(); self.assertTrue(b.acquire("r","a")); self.assertFalse(b.acquire("r","b")); b.release("r","a")
        with self.assertRaises(ValueError): b.release("r","b")

    def test_provenance_ambiguity_and_verified(self):
        c=ProvenanceCandidate("c","o/r","m","p1","p2","f","exact_commit_file",MappingClass.VERIFIED)
        self.assertEqual(choose_verified([c]),c)
        with self.assertRaises(ValueError): choose_verified([c,c])

    def test_hunk_and_feature_integrity(self):
        c=self.source_row(); h={"hunk_key":"h","case_id":c["case_id"],"conflicted_file":"f","hunk_index":0,
          "ours_start":1,"ours_end":2,"theirs_start":1,"theirs_end":2,"ours_content":"o","theirs_content":"t",
          "raw_conflict_content":"r","resolved_content":"v","ours_sha256":digest("o"),"theirs_sha256":digest("t"),
          "raw_conflict_sha256":digest("r"),"resolved_sha256":digest("v")}
        validate_hunks([c],[h])

    def test_temporal_leakage_and_graph_refs(self):
        from pact_artifact.data.mergebench_v2.history_n50 import validate_history
        with self.assertRaises(ValueError): validate_history([{"history_requested":50,"history_used":0,"historical_commits":[],"commit_timestamps":[],"future_leakage":True}])

    def test_cache_eviction_guard(self):
        self.assertFalse(can_evict(artifact_complete=True,quality_gate_passed=True,checksums_exist=True,git_evidence_materialized=True,cache_safe_to_evict=False))
        self.assertTrue(can_evict(artifact_complete=True,quality_gate_passed=True,checksums_exist=True,git_evidence_materialized=True,cache_safe_to_evict=True))

    def test_explicit_cache_namespaces(self):
        with tempfile.TemporaryDirectory() as d:
            paths=ensure_cache_layout(CachePolicy(root=Path(d)/"cache"))
            self.assertEqual(set(paths), {"git","worktrees","build","parser"})
            self.assertTrue(all(path.is_dir() for path in paths.values()))

    def test_source_accounting(self):
        rows=[{"case_id":"a","status":"COMPLETE"},{"case_id":"b","status":"TEST_FAILED"}]
        self.assertEqual(validate_source_accounting({"a","b"},rows)["status_counts"],{"COMPLETE":1,"TEST_FAILED":1})
        with self.assertRaises(ValueError): validate_source_accounting({"a"},rows)

    def test_no_implicit_weights_and_case_gate(self):
        with self.assertRaises(ValueError): reject_weights_without_formula([{"weight":1}])
        self.assertFalse(gate_case({"case_id":"c"}).passed)

    def test_git_gate_and_legacy_regression(self):
        evidence={key:True for key in ("repository_reachable","merge_commit_exists","parent_1_exists","parent_2_exists","historical_trees_available")}
        self.assertTrue(verify_git_evidence(evidence)["git_verified"])
        with self.assertRaises(ValueError): verify_git_evidence({})
        self.assertEqual(compare_legacy({"repository":"o/r"},{"repository":"o/r"})["outcome"],"AGREE")
        self.assertEqual(compare_legacy({"repository":"o/r"},{"repository":"x/y"})["outcome"],"DISAGREE")

    def test_builder_ordering_and_provenance_retention(self):
        merges=[BuilderMerge("b/r","z","p1","p2"),BuilderMerge("a/r","a","p1","p2")]
        blocks=[BuilderConflictBlock("b/r","z","p1","p2","z.py","python","zconf","zres"),BuilderConflictBlock("a/r","a","p1","p2","a.py","python","aconf","ares")]
        rows=StreamingBuilderAdapter().process_repository(merges,blocks)
        self.assertEqual(rows[0]["repository"],"a/r"); self.assertEqual(rows[0]["parent_1"],"p1")
        self.assertEqual(rows[0]["conflict_sha256"],hashlib.sha256(b"aconf").hexdigest())
        self.assertTrue(build_query("x","python").endswith("```python\nx\n```"))

    def test_builder_lexical_filename_order(self):
        from pact_artifact.data.mergebench_v2.ordering import builder_order
        rows=[{"conflict_filename":"10-0.conflict","merge_idx":10,"file_index":0,"block_index":0,"candidate_key":"10"},
              {"conflict_filename":"2-0.conflict","merge_idx":2,"file_index":0,"block_index":0,"candidate_key":"2"}]
        self.assertEqual([r["conflict_filename"] for r in builder_order(rows)], ["10-0.conflict","2-0.conflict"])

    def test_duplicate_finalizer_and_no_git(self):
        official=[{"case_id":"1","content_hash":"h1","question":"q","answer":"a","split":"test","official_member":"m","official_row_index":0},
                   {"case_id":"2","content_hash":"h2","question":"q","answer":"a","split":"test","official_member":"m","official_row_index":1}]
        generated=[{"question":"q","answer":"a","merge_idx":0,"file_index":0,"block_index":0,"candidate_key":"0"},
                   {"question":"q","answer":"a","merge_idx":1,"file_index":0,"block_index":0,"candidate_key":"1"}]
        self.assertEqual({r["case_id"] for r in assign_official_identity(generated,official)}, {"1","2"})
        self.assertFalse(finalize_without_git(generated,official)["git_accessed"])

    def test_cache_manager_quarantine_guard(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d); item=root/"cache"/"git"/"r"; item.mkdir(parents=True); (item/"x").write_text("x")
            manager=CacheManager(CachePolicy(root=root/"cache"))
            with self.assertRaises(ValueError): manager.evict(item,lease_free=True,artifact_complete=False,quality_gate_passed=False,checksums_exist=False,git_evidence_materialized=False,cache_safe_to_evict=False)
            manager.evict(item,lease_free=True,artifact_complete=True,quality_gate_passed=True,checksums_exist=True,git_evidence_materialized=True,cache_safe_to_evict=True)
            self.assertFalse(item.exists())

    def test_blob_hydration_idempotent_and_no_lazy_check(self):
        with tempfile.TemporaryDirectory() as d:
            repo = Path(d) / "repo"; repo.mkdir()
            subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
            subprocess.run(["git", "config", "user.email", "test@example.invalid"], cwd=repo, check=True)
            subprocess.run(["git", "config", "user.name", "test"], cwd=repo, check=True)
            (repo / "conflict.py").write_text("<<<<<<< ours\na\n=======\nb\n>>>>>>> theirs\n", encoding="utf-8")
            subprocess.run(["git", "add", "conflict.py"], cwd=repo, check=True)
            subprocess.run(["git", "commit", "-q", "-m", "fixture"], cwd=repo, check=True)
            commit = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=repo, text=True).strip()
            first = ensure_required_blob(repo, commit, "conflict.py")
            second = ensure_required_blob(repo, commit, "conflict.py")
            self.assertTrue(first.retrieved); self.assertEqual(first.level, 0)
            self.assertTrue(second.retrieved); self.assertEqual(second.level, 0)
            self.assertEqual(read_blob(repo, first.oid).decode(), (repo / "conflict.py").read_text())

    def test_blob_hydration_distinguishes_absent_tree_entry(self):
        with tempfile.TemporaryDirectory() as d:
            repo = Path(d) / "repo"; repo.mkdir()
            subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
            (repo / "empty").write_text("x", encoding="utf-8")
            subprocess.run(["git", "add", "empty"], cwd=repo, check=True)
            subprocess.run(["git", "-c", "user.email=x@y", "-c", "user.name=x", "commit", "-qm", "x"], cwd=repo, check=True)
            commit = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=repo, text=True).strip()
            result = ensure_required_blob(repo, commit, "missing.py")
            self.assertEqual(result.error, "TREE_ENTRY_ABSENT")
            self.assertFalse(result.retrieved)

    def test_conflict_marker_extraction_is_observable(self):
        text = "prefix\n<<<<<<< ours\na\n=======\nb\n>>>>>>> theirs\nsuffix\n"
        self.assertEqual(len(_marker_blocks(text)), 1)
        self.assertEqual(_marker_blocks("<<<<<<< ours\na\n=======\n"), [])

    def test_full_dataset_partition_model_is_not_java_specific(self):
        specs = official_partitions(Path("artifact/mergebench_v2/01_candidate_provenance"))
        self.assertEqual(len(specs), 12)
        self.assertEqual(total_official_target(), 12331)
        self.assertEqual({s.partition_id for s in specs}, {"c", "cpp", "csharp", "go", "javascript", "typescript", "java_train", "java_test", "php", "python", "ruby", "rust"})
        self.assertTrue(all(s.adapter.language == s.language for s in specs))
        self.assertEqual(partition_targets()["java_train"], 3424)

    def test_partition_scheduler_resume_and_early_stop(self):
        scheduler = self.scheduler(
            EngineSupervisorConfig(max_logical_workers=1, max_active_repositories=1)
        )
        spec = official_partitions()[0]
        checkpoint = PartitionCheckpoint(spec.partition_id, official_target=2)
        seen = []
        def handler(job, spec, mode, slots, cache):
            seen.append((spec.partition_id, mode.value, job.repository_uid))
            return {"index": job.index, "repository_uid": job.repository_uid, "status": "DISCOVERY_COMPLETE", "case_statuses": ["EXACT"]}
        scheduler.run_partition(spec, ["a/r", "b/r", "c/r"], checkpoint, handler)
        self.assertEqual(checkpoint.state, PartitionState.SOURCE_COMPLETE)
        self.assertEqual(checkpoint.next_repository_index, 2)
        self.assertEqual(len(seen), 2)

    def test_partition_scheduler_tracks_only_valid_completed_prefix_and_calls_coordinator(self):
        scheduler = self.scheduler(
            EngineSupervisorConfig(max_logical_workers=2, max_active_repositories=2)
        )
        spec = official_partitions()[0]
        checkpoint = PartitionCheckpoint(spec.partition_id, official_target=99)
        callbacks = []

        def handler(job, *_):
            status = "BATCH_ERROR" if job.index == 0 else "DISCOVERY_COMPLETE"
            return {"index": job.index, "repository_uid": job.repository_uid, "status": status, "case_statuses": []}

        scheduler.run_partition(
            spec,
            ["a/r", "b/r", "c/r"],
            checkpoint,
            handler,
            on_result=lambda result, state: callbacks.append((result["index"], state.next_repository_index)),
        )
        self.assertEqual(checkpoint.next_repository_index, 0)
        self.assertEqual(checkpoint.completed_repository_indices, {1, 2})
        self.assertEqual({index for index, _ in callbacks}, {0, 1, 2})

    def test_shared_hydration_reused_across_partitions(self):
        cache = SharedHydrationCache(); calls = []
        cache.hydrate_once("same", lambda: calls.append(1) or {"ok": True})
        cache.hydrate_once("same", lambda: calls.append(2) or {"ok": True})
        self.assertEqual(calls, [1]); self.assertEqual(cache.hydration_calls, 1)

    def test_overlapping_repository_inputs_are_deduplicated(self):
        scheduler = self.scheduler(
            EngineSupervisorConfig(max_logical_workers=1, max_active_repositories=1)
        )
        checkpoint = PartitionCheckpoint("python", official_target=1)
        spec = next(s for s in official_partitions() if s.partition_id == "python")
        seen = []
        scheduler.run_partition(spec, ["Owner/Repo", "owner/repo"], checkpoint,
            lambda job, *_: seen.append(job.repository_uid) or {"status": "DISCOVERY_COMPLETE", "case_statuses": ["EXACT"]})
        self.assertEqual(len(seen), 1)

    def test_global_partition_accounting_and_case_identity(self):
        targets = partition_targets()
        rows = [{"partition_id": pid, "official_target": count, "exact_recovered": count, "ambiguous": 0, "unresolved": 0, "terminal_failure": 0, "state": "SOURCE_COMPLETE"} for pid, count in targets.items()]
        self.assertEqual(validate_partition_accounting(rows, targets)["official_target"], 12331)
        ids = {str(i) for i in range(3)}
        self.assertTrue(validate_global_case_identity([{"case_id": str(i)} for i in range(3)], ids)["identity_passed"] is False)

    def test_language_adapter_explicit_unsupported_dispatch(self):
        for spec in official_partitions():
            self.assertTrue(spec.adapter.ast_parser())
            self.assertEqual(spec.adapter.coverage_command(), "UNSUPPORTED")

    def test_swesmith_sampler_is_deterministic_and_stratified(self):
        rows = [{"repository_id": f"o/r{i}", "instance_id": f"i{i}-{j}", "eligible": True} for i in range(6) for j in range(i + 2)]
        a = select_rows(rows, seed=7, target_instances=12, target_repositories=4)
        b = select_rows(rows, seed=7, target_instances=12, target_repositories=4)
        self.assertEqual(a, b); self.assertEqual(len(a[0]), 4); self.assertEqual(len(a[1]), 12)
        self.assertEqual({r["repository_size_stratum"] for r in a[0]}, {"small", "medium", "large"})

    def test_interaction_graph_evidence_and_temporal_gate(self):
        graph = GraphBuilder("o/r", "2026-01-10T00:00:00+00:00")
        source = graph.add_resource("FILE", "src/a.py", language="python")
        target = graph.add_resource("SYMBOL", "src/b.py", qualified_name="b.f", language="python")
        edge = graph.add_edge("IMPORT", source, target, {"parser": "fixture", "case_id": "c"}, evidence_timestamp="2026-01-09T00:00:00+00:00")
        self.assertTrue(edge); self.assertEqual(graph.validate()["future_leakage"], 0)
        with self.assertRaises(ValueError): graph.add_edge("CALL", source, target, {"parser": "fixture"}, evidence_timestamp="2026-01-11T00:00:00+00:00")

    def test_graph_materialization_keeps_raw_evidence(self):
        with tempfile.TemporaryDirectory() as d:
            graph = GraphBuilder("o/r", "2026-01-10T00:00:00+00:00")
            a = graph.add_resource("TEST", "tests/test_a.py", language="python")
            b = graph.add_resource("FILE", "src/a.py", language="python")
            graph.add_edge("COVERAGE", a, b, {"tool": "fixture", "command": "pytest", "version": "x", "case_id": "c"}, evidence_timestamp="2026-01-09T00:00:00+00:00")
            write_graph(graph, Path(d), {"status": "COVERAGE_COMPLETE", "coverage_status": "COVERAGE_COMPLETE", "cache_safe_to_evict": False})
            self.assertTrue((Path(d) / "coverage_evidence.parquet").exists())
            self.assertIn("UNSPECIFIED_RAW_EVIDENCE_ONLY", (Path(d) / "graph_manifest.json").read_text())

if __name__ == "__main__": unittest.main()
