import json
import tempfile
import unittest
from pathlib import Path

from pact_artifact.data.mergebench_v2.pilot_bridge import (
    bridge_freeze,
    canonical_raw_case_id,
    extract_repository_aggregate,
    iter_top_level_array_objects,
    match_raw_case,
)


class PilotBridgeTests(unittest.TestCase):
    def test_bridge_freeze_streams_repository_artifacts_and_writes_compact_outputs(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            artifact = root / "repo.json"
            block = {
                "repository_uid": "github:owner/repo",
                "merge_commit": "m1",
                "parent_1": "p1",
                "parent_2": "p2",
                "conflicted_file": "src/a.py",
                "block_index": 0,
                "language": "python",
                "conflict_content": "<<<<<<< ours\na\n=======\nb\n>>>>>>> theirs",
                "resolved_content": "prefix\nresolved\nsuffix\n",
                "replay_verified": True,
            }
            artifact.write_text(json.dumps({
                "repository_uid": "github:owner/repo",
                "status": "REPLAY_COMPLETE",
                "merges_inspected": 1,
                "merges_replayed": 1,
                "conflicting_merges": 1,
                "blocks": [block],
            }, indent=2), encoding="utf-8")
            freeze = root / "freeze.json"
            freeze.write_text(json.dumps({
                "target": 800,
                "selection_manifest_sha256": "selection",
                "accounting": [{
                    "repository_uid": "github:owner/repo",
                    "repository": "owner/repo",
                    "partition_id": "python/test",
                    "selection_index": 0,
                    "status": "REPLAY_COMPLETE",
                    "artifact_path": "repo.json",
                }],
            }), encoding="utf-8")
            output = root / "bridge"

            report = bridge_freeze(freeze, root, [], output)

            self.assertEqual(report["repositories"], 1)
            self.assertEqual(report["raw_cases"], 1)
            self.assertEqual(report["exact_verified"], 0)
            self.assertTrue((output / "raw_cases.jsonl").exists())
            summary = (output / "repository_summary.jsonl").read_text(encoding="utf-8")
            self.assertIn('"raw_case_count": 1', summary)

    def test_streams_blocks_and_reads_scalars_after_large_payload(self):
        block = {
            "repository_uid": "github:owner/repo",
            "merge_commit": "m1",
            "parent_1": "p1",
            "parent_2": "p2",
            "conflicted_file": "src/a.py",
            "block_index": 0,
            "conflict_content": "<<<<<<< ours\na\n=======\nb\n>>>>>>> theirs",
            "resolved_content": "a\n",
            "replay_verified": True,
        }
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "repository.json"
            value = {
                "repository_uid": "github:owner/repo",
                "status": "REPLAY_COMPLETE",
                "merges_inspected": 7,
                "merges_replayed": 3,
                "conflicting_merges": 1,
                "builder_records": "x" * (5 * 1024 * 1024),
                "blocks": [block],
            }
            path.write_text(json.dumps(value), encoding="utf-8")

            streamed = list(iter_top_level_array_objects(path, "blocks"))
            aggregate = extract_repository_aggregate(path)

        self.assertEqual(streamed, [block])
        self.assertEqual(aggregate["raw_case_count"], 1)
        self.assertEqual(aggregate["candidate_count"], 7)
        self.assertEqual(aggregate["merge_replayed_count"], 3)
        self.assertEqual(aggregate["conflicting_merge_count"], 1)

    def test_exact_bridge_requires_marker_and_resolved_containment(self):
        raw = {
            "repository_uid": "github:owner/repo",
            "merge_commit": "m1",
            "parent_1": "p1",
            "parent_2": "p2",
            "conflicted_file": "src/a.py",
            "block_index": 0,
            "language": "python",
            "conflict_content": "<<<<<<< ours\na\n=======\nb\n>>>>>>> theirs\n",
            "resolved_content": "prefix\nresolved\nsuffix\n",
        }
        official = [{
            "case_id": "official-1",
            "language": "python",
            "conflict_snippet": "context\n<<<<<<< ours\na\n=======\nb\n>>>>>>> theirs\ncontext",
            "answer": "resolved\n",
        }]

        result = match_raw_case(raw, official)

        self.assertEqual(result["mapping_status"], "EXACT_VERIFIED")
        self.assertEqual(result["official_case_ids"], ["official-1"])

    def test_bridge_distinguishes_ambiguous_and_unresolved(self):
        raw = {
            "repository_uid": "github:owner/repo",
            "merge_commit": "m1",
            "parent_1": "p1",
            "parent_2": "p2",
            "conflicted_file": "src/a.py",
            "block_index": 0,
            "language": "python",
            "conflict_content": "<<<<<<< ours\na\n=======\nb\n>>>>>>> theirs",
            "resolved_content": "resolved\n",
        }
        official = [
            {"case_id": "official-1", "language": "python", "conflict_snippet": raw["conflict_content"], "answer": "resolved"},
            {"case_id": "official-2", "language": "python", "conflict_snippet": raw["conflict_content"], "answer": "resolved"},
        ]
        ambiguous = match_raw_case(raw, official)
        unresolved = match_raw_case({**raw, "language": "java"}, official)

        self.assertEqual(ambiguous["mapping_status"], "AMBIGUOUS")
        self.assertEqual(unresolved["mapping_status"], "UNRESOLVED_NO_EXACT_EVIDENCE")

    def test_raw_case_identity_is_stable_and_provenance_bound(self):
        raw = {
            "repository_uid": "github:owner/repo",
            "merge_commit": "m1",
            "conflicted_file": "src/a.py",
            "block_index": 2,
            "conflict_sha256": "abc",
        }
        first = canonical_raw_case_id(raw)
        second = canonical_raw_case_id(dict(raw))
        self.assertEqual(first, second)
        self.assertNotEqual(first, canonical_raw_case_id({**raw, "block_index": 3}))


if __name__ == "__main__":
    unittest.main()
