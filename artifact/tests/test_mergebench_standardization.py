import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from pact_artifact.data.mergebench_v2.pilot_bridge import canonical_raw_case_id, extract_repository_aggregate
from pact_artifact.data.mergebench_v2.pilot_cohort import ecosystem_for_partition
from pact_artifact.data.mergebench_v2.pilot_enrichment import build_history_row
from pact_artifact.data.mergebench_v2.standardization import (
    audit_standardized_raw_cases,
    build_feature_row,
    build_merge_row,
    canonical_merge_id,
    summarize_bridge_dispositions,
    standardize_replay_artifacts,
)


class MergeBenchStandardizationTests(unittest.TestCase):
    def test_csharp_is_not_coerced_into_c_cpp(self):
        self.assertEqual(ecosystem_for_partition("csharp/test"), "csharp")
        self.assertNotEqual(ecosystem_for_partition("csharp/test"), "c_cpp")

    def test_repository_counters_derive_conflicts_and_verified_blocks_from_source(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "repo.json"
            block = {
                "repository_uid": "r",
                "merge_commit": "m2",
                "parent_1": "p1",
                "parent_2": "p2",
                "conflicted_file": "a.py",
                "block_index": 0,
                "replay_verified": True,
            }
            path.write_text(json.dumps({
                "repository_uid": "r",
                "status": "REPLAY_COMPLETE",
                "merges_inspected": 2,
                "merges_replayed": 2,
                "merge_failures": 0,
                "merges": [
                    {"merge_commit": "m1", "merge_status": "CLEAN", "merge_exit_code": 0,
                     "git_object_evidence": {"verified": True}},
                    {"merge_commit": "m2", "merge_status": "CONFLICT", "merge_exit_code": 1,
                     "replay_verified": True, "blocks": [block]},
                ],
                "blocks": [block],
                "conflict_blocks": 1,
                "hunk_count": 1,
                "verified_case_count": 0,
            }), encoding="utf-8")

            aggregate = extract_repository_aggregate(path)

        self.assertEqual(aggregate["candidate_merge_count"], 2)
        self.assertEqual(aggregate["replayed_merge_count"], 2)
        self.assertEqual(aggregate["clean_merge_count"], 1)
        self.assertEqual(aggregate["conflict_merge_count"], 1)
        self.assertEqual(aggregate["conflicted_file_count"], 1)
        self.assertEqual(aggregate["raw_conflict_block_count"], 1)
        self.assertEqual(aggregate["replay_verified_block_count"], 1)

    def test_merge_identity_is_unique_and_clean_verification_is_evidence_bound(self):
        merge = {
            "repository_uid": "r",
            "merge_commit": "m",
            "parent_1": "p1",
            "parent_2": "p2",
            "merge_status": "CLEAN",
            "merge_exit_code": 0,
            "replay_verified": False,
            "git_object_evidence": {"verified": True},
            "cutoff_commit": "p1",
        }
        row = build_merge_row(merge, "python/test", "python", "artifact.json", "hash")
        self.assertEqual(row["merge_id"], canonical_merge_id(merge))
        self.assertEqual(row["label"], "CLEAN")
        self.assertTrue(row["replay_verified"])
        self.assertEqual(row["verification_basis"], "GIT_OBJECT_EVIDENCE_AND_EXIT")

    def test_failed_merge_is_excluded_and_blocks_do_not_create_merge_rows(self):
        failed = build_merge_row(
            {"repository_uid": "r", "merge_commit": "m", "parent_1": "p1", "parent_2": "p2",
             "merge_status": "REPLAY_FAILED", "merge_exit_code": 1},
            "python/test", "python", "artifact.json", "hash",
        )
        self.assertFalse(failed["eligible_for_modeling"])
        self.assertIsNone(failed["label"])
        block_a = {"repository_uid": "r", "merge_commit": "m", "parent_1": "p1", "parent_2": "p2", "block_index": 0}
        block_b = {**block_a, "block_index": 1}
        self.assertEqual(canonical_merge_id(block_a), canonical_merge_id(block_b))

    def test_bridge_report_separates_exact_ids_from_ambiguous_only_ids(self):
        result = summarize_bridge_dispositions([
            {"mapping_status": "EXACT_VERIFIED", "official_case_ids": ["a"]},
            {"mapping_status": "AMBIGUOUS", "official_case_ids": ["a", "b"]},
            {"mapping_status": "UNRESOLVED_NO_EXACT_EVIDENCE", "official_case_ids": []},
        ], official_total=3)
        self.assertEqual(result["exact_unique_official_case_ids"], 1)
        self.assertEqual(result["ambiguous_only_official_case_ids"], 1)
        self.assertEqual(result["official_ids_seen_in_any_candidate"], 2)

    def test_missing_graph_feature_is_statused_not_zero(self):
        row = build_feature_row(
            {"merge_id": "m", "repository_uid": "r", "partition_id": "python/test", "ecosystem": "python", "split": "discovery", "cutoff_commit": "p"},
            {},
        )
        self.assertIsNone(row["features"]["direct_file_overlap_jaccard"]["value"])
        self.assertEqual(row["features"]["direct_file_overlap_jaccard"]["status"], "MISSING_INPUT")
        self.assertEqual(row["features"]["verified_test_coverage_jaccard"]["status"], "NOT_RUN")

    def test_cutoff_commit_is_not_future_leakage(self):
        row = build_history_row("case", "cutoff", ["cutoff", "future"], ["2020-01-01T00:00:00+00:00", "2020-01-02T00:00:00+00:00"], cutoff_timestamp="2020-01-01T00:00:00+00:00")
        self.assertTrue(row["future_leakage"])
        row = build_history_row("case", "cutoff", ["cutoff"], ["2020-01-01T00:00:00+00:00"], cutoff_timestamp="2020-01-01T00:00:00+00:00")
        self.assertFalse(row["future_leakage"])

    def test_integrity_audit_applies_accounting_uid_to_source_merge(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "source.json"
            conflict = "<<<<<<< HEAD\nold\n=======\nnew\n>>>>>>> branch\n"
            resolved = "new\n"
            block = {
                "merge_commit": "m", "parent_1": "p1", "parent_2": "p2",
                "conflicted_file": "a.py", "block_index": 0,
                "replay_verified": True, "conflict_content": conflict,
                "resolved_content": resolved,
                "conflict_sha256": hashlib.sha256(conflict.encode()).hexdigest(),
                "resolved_sha256": hashlib.sha256(resolved.encode()).hexdigest(),
            }
            source.write_text(json.dumps({
                "merges": [{"merge_commit": "m", "parent_1": "p1", "parent_2": "p2", "merge_status": "CONFLICT", "merge_exit_code": 1}],
                "blocks": [block],
            }), encoding="utf-8")
            bridge_row = dict(block, repository_uid="uid")
            bridge = root / "bridge.jsonl"
            bridge.write_text(json.dumps({
                "raw_case_id": canonical_raw_case_id(bridge_row),
                "repository_uid": "uid", "source_artifact_path": str(source),
            }) + "\n", encoding="utf-8")
            result = audit_standardized_raw_cases(bridge)
        self.assertEqual(result["valid"], 1)
        self.assertEqual(result["invalid"], 0)

    def test_standardized_compact_outputs_are_deterministic_across_output_dirs(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            freeze = root / "freeze.json"
            freeze.write_text(json.dumps({"accounting": [{
                "repository_uid": "uid", "repository": "owner/repo",
                "partition_id": "python/test", "language": "python",
                "selection_index": 0, "status": "NO_MERGES_FOUND",
                "artifact_path": None,
            }]}), encoding="utf-8")
            outputs = []
            for name in ("a", "b"):
                out = root / name
                result = standardize_replay_artifacts(
                    freeze, root, [], out,
                    official_source_path=freeze,
                )
                outputs.append((out, result))
            for filename in (
                "bridge/repository_summary.jsonl",
                "modeling/canonical_merge_modeling.jsonl",
                "modeling/conflict_block_relation.jsonl",
                "modeling/merge_exclusion_ledger.jsonl",
                "integrity/raw_case_integrity.json",
            ):
                self.assertEqual(
                    (outputs[0][0] / filename).read_bytes(),
                    (outputs[1][0] / filename).read_bytes(),
                )


if __name__ == "__main__":
    unittest.main()
