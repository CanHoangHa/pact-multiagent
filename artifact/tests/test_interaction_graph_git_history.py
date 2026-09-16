import pytest

pytest.importorskip("pandas", reason="needs the `data` extra: pip install -e '.[data]'")
pytest.importorskip("pyarrow", reason="needs the `data` extra: pip install -e '.[data]'")

pytestmark = pytest.mark.requires_data

import unittest
import tempfile
from pathlib import Path
from unittest.mock import patch

import pyarrow.parquet as pq
import pyarrow as pa

from pact_artifact.interaction_graph.common.concurrency import run_workers
from pact_artifact.interaction_graph.git_history.cochange import canonical_pair, update_cochange
from pact_artifact.interaction_graph.git_history.commit_parser import parse_log
from pact_artifact.interaction_graph.git_history.file_stats import FileAccumulator, update_file_stats
from pact_artifact.interaction_graph.git_history.spill import PairSpillBuffer
from pact_artifact.interaction_graph.git_history.aggregate import reduce_pairs
from pact_artifact.interaction_graph.git_history.schemas import FILE_STATS_SCHEMA
from pact_artifact.interaction_graph.git_history.validator import metadata_matches, pair_partition, validate_shard_pair

TEST_BASE_COMMIT = "a" * 40

class GitHistoryTests(unittest.TestCase):
    def _validation_shards(self, root, pairs=None, population_hash="h"):
        root.mkdir(parents=True, exist_ok=True)
        fp, cp = root / "f.parquet", root / "c.parquet"
        files = [{"repository": "o/r", "file_path": p, "population_hash": population_hash, "commit_count": 2,
                  "ordinary_commit_count": 2, "merge_commit_count": 0, "first_seen_commit": "a", "last_seen_commit": "b",
                  "first_seen_time": "1", "last_seen_time": "2", "additions_total": 0, "deletions_total": 0,
                  "rename_events": 0, "deletion_events": 0, "copy_events": 0} for p in ("a", "b", "c", "d")]
        if pairs is None:
            pairs = [("a", "b"), ("a", "c"), ("b", "d")]
        pair_rows = [{"repository": "o/r", "file_a": a, "file_b": b, "population_hash": population_hash,
                      "ordinary_joint_commit_count": 1, "merge_joint_commit_count": 0, "joint_commit_count": 1,
                      "file_a_commit_count": 2, "file_b_commit_count": 2, "union_commit_count": 3,
                      "cochange_jaccard": 1 / 3} for a, b in pairs]
        from pact_artifact.interaction_graph.git_history.schemas import COCHANGE_SCHEMA
        pq.write_table(pa.Table.from_pylist(files, schema=FILE_STATS_SCHEMA), fp, row_group_size=1)
        pq.write_table(pa.Table.from_pylist(pair_rows, schema=COCHANGE_SCHEMA), cp, row_group_size=1)
        return fp, cp

    def test_parse_changes_and_merge(self):
        lines = [
            "@@@\tabc\t2024-01-02T00:00:00Z\tparent1 parent2\n",
            ":100644 100644 aaa bbb M\told.py\n",
            "1\t2\told.py\n",
            "@@@\tdef\t2024-01-01T00:00:00Z\tparent\n",
            ":100644 000000 aaa 0000000 D\tgone.py\n",
            "0\t5\tgone.py\n",
            "@@@\tghi\t2024-01-03T00:00:00Z\tparent\n",
            "0\t0\tsrc/{old.py => new.py}\n",
        ]
        commits = list(parse_log(lines))
        self.assertEqual([x.is_merge for x in commits], [True, False, False])
        self.assertEqual({x.path for x in commits[2].changes}, {"src/old.py", "src/new.py"})
        self.assertEqual(commits[1].changes[0].path, "gone.py")

    def test_file_counts_and_pair_counts_are_order_independent(self):
        commits = list(parse_log([
            "@@@\ta\t2024-01-01T00:00:00Z\tp\n", "1\t0\tb.py\n", "2\t0\ta.py\n",
            "@@@\tb\t2024-01-02T00:00:00Z\ta\n", "0\t0\ta.py\n", "0\t0\tb.py\n",
        ]))
        stats = {}
        pairs = {}
        for commit in commits:
            changed = update_file_stats(stats, commit)
            update_cochange(pairs, changed)
        self.assertEqual(stats["a.py"].commit_count, 2)
        self.assertEqual(stats["b.py"].commit_count, 2)
        self.assertEqual(pairs, {("a.py", "b.py"): 2})
        self.assertEqual(canonical_pair("b.py", "a.py"), ("a.py", "b.py"))

    def test_empty_and_single_file_commits(self):
        stats = {}
        pairs = {}
        commits = list(parse_log(["@@@\ta\t2024-01-01T00:00:00Z\tp\n", "@@@\tb\t2024-01-02T00:00:00Z\ta\n", "1\t0\tone.py\n"]))
        self.assertEqual(update_file_stats(stats, commits[0]), set())
        self.assertEqual(update_cochange(pairs, update_file_stats(stats, commits[1])), 0)
        self.assertEqual(len(stats), 1)
        self.assertIsInstance(stats["one.py"], FileAccumulator)

    def test_worker_aggregation(self):
        self.assertEqual(sorted(run_workers([1, 2, 3], lambda x: x * 2, 2)), [2, 4, 6])

    def test_spill_exactness_and_chunk_size_invariance(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            stats = root / "stats.parquet"
            rows = [{"repository": "o/r", "file_path": p, "population_hash": "h",
                     "commit_count": 2, "ordinary_commit_count": 2, "merge_commit_count": 0,
                     "first_seen_commit": "a", "last_seen_commit": "b", "first_seen_time": "1", "last_seen_time": "2",
                     "additions_total": 0, "deletions_total": 0, "rename_events": 0, "deletion_events": 0, "copy_events": 0}
                    for p in ("a.py", "b.py", "c.py")]
            pq.write_table(__import__("pyarrow").Table.from_pylist(rows, schema=FILE_STATS_SCHEMA), stats)
            outputs = []
            for limit in (1, 2, 3):
                work = root / str(limit); buf = PairSpillBuffer("o/r", work, limit)
                events = [("a.py", "b.py")] * 2 + [("a.py", "c.py")] + [("b.py", "c.py")]
                buf.add_many(events, False); buf.flush()
                out = root / f"out{limit}.parquet"
                reduce_pairs(buf.chunks, stats, out, "h")
                outputs.append(sorted(pq.read_table(out).to_pylist(), key=lambda r: (r["file_a"], r["file_b"])))
            self.assertEqual(outputs[0], outputs[1]); self.assertEqual(outputs[1], outputs[2])
            self.assertEqual(sum(r["joint_commit_count"] for r in outputs[0]), 4)

    def test_streaming_shard_validator_rejects_bad_hash_and_duplicates(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp); fp = root / "f.parquet"; cp = root / "c.parquet"
            files = [{"repository": "o/r", "file_path": p, "population_hash": "h", "commit_count": 2,
                      "ordinary_commit_count": 2, "merge_commit_count": 0, "first_seen_commit": "a", "last_seen_commit": "b", "first_seen_time": "1", "last_seen_time": "2", "additions_total": 0, "deletions_total": 0, "rename_events": 0, "deletion_events": 0, "copy_events": 0} for p in ("a", "b")]
            pairs = [{"repository": "o/r", "file_a": "a", "file_b": "b", "population_hash": "h", "ordinary_joint_commit_count": 1, "merge_joint_commit_count": 0, "joint_commit_count": 1, "file_a_commit_count": 2, "file_b_commit_count": 2, "union_commit_count": 3, "cochange_jaccard": 1/3}]
            pq.write_table(pa.Table.from_pylist(files, schema=FILE_STATS_SCHEMA), fp)
            pq.write_table(pa.Table.from_pylist(pairs, schema=__import__("pact_artifact.interaction_graph.git_history.schemas", fromlist=["COCHANGE_SCHEMA"]).COCHANGE_SCHEMA), cp)
            result = validate_shard_pair("o/r", "h", TEST_BASE_COMMIT, fp, cp)
            self.assertEqual(result["status"], "COMPLETE")
            pairs.append(pairs[0])
            pq.write_table(pa.Table.from_pylist(pairs, schema=__import__("pact_artifact.interaction_graph.git_history.schemas", fromlist=["COCHANGE_SCHEMA"]).COCHANGE_SCHEMA), cp)
            with self.assertRaises(ValueError):
                validate_shard_pair("o/r", "h", TEST_BASE_COMMIT, fp, cp)

    def test_partitioned_duplicate_validation_is_exact_and_partition_invariant(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            for partitions in (4, 16, 64):
                fp, cp = self._validation_shards(root / str(partitions))
                result = validate_shard_pair("o/r", "h", TEST_BASE_COMMIT, fp, cp, validation_partitions=partitions)
                self.assertEqual(result["duplicate_validation_strategy"], "partitioned_exact")
                fp, cp = self._validation_shards(root / f"dup{partitions}", [("a", "b"), ("a", "c"), ("a", "b")])
                with self.assertRaisesRegex(ValueError, "duplicate pair"):
                    validate_shard_pair("o/r", "h", TEST_BASE_COMMIT, fp, cp, validation_partitions=partitions)

    def test_partition_hash_collisions_do_not_create_false_duplicates(self):
        partitions = 4
        buckets = {}
        collision = None
        for index in range(100):
            pair = (f"a{index:03d}", f"b{index:03d}")
            bucket = pair_partition("o/r", *pair, partitions)
            if bucket in buckets:
                collision = (buckets[bucket], pair)
                break
            buckets[bucket] = pair
        self.assertIsNotNone(collision)
        self.assertEqual(pair_partition("o/r", *collision[0], partitions), pair_partition("o/r", *collision[1], partitions))
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            # File-stat rows must cover the colliding keys used by the pair rows.
            fp, cp = self._validation_shards(root)
            from pact_artifact.interaction_graph.git_history.schemas import COCHANGE_SCHEMA
            rows = []
            for a, b in collision:
                rows.append({"repository": "o/r", "file_a": a, "file_b": b, "population_hash": "h",
                             "ordinary_joint_commit_count": 1, "merge_joint_commit_count": 0, "joint_commit_count": 1,
                             "file_a_commit_count": 1, "file_b_commit_count": 1, "union_commit_count": 1,
                             "cochange_jaccard": 1.0})
            pq.write_table(pa.Table.from_pylist(rows, schema=COCHANGE_SCHEMA), cp, row_group_size=1)
            self.assertEqual(validate_shard_pair("o/r", "h", TEST_BASE_COMMIT, fp, cp, validation_partitions=partitions)["status"], "COMPLETE")

    def test_validator_never_uses_full_table_materialization_and_metadata_is_content_bound(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            fp, cp = self._validation_shards(root)
            with patch("pyarrow.parquet.read_table", side_effect=AssertionError("full materialization")):
                record = validate_shard_pair("o/r", "h", TEST_BASE_COMMIT, fp, cp, validation_partitions=4)
            self.assertTrue(metadata_matches(record, "o/r", "h", TEST_BASE_COMMIT, fp, cp))
            self.assertFalse(
                metadata_matches(
                    record,
                    "o/r",
                    "h",
                    "b" * 40,
                    fp,
                    cp,
                )
            )
            with cp.open("ab") as handle:
                handle.write(b"changed")
            self.assertFalse(metadata_matches(record, "o/r", "h", TEST_BASE_COMMIT, fp, cp))

    def test_validator_rejects_wrong_schema_hash_conservation_and_corrupt_parquet(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            fp, cp = self._validation_shards(root / "hash", population_hash="wrong")
            with self.assertRaisesRegex(ValueError, "file-stat invariant"):
                validate_shard_pair("o/r", "h", TEST_BASE_COMMIT, fp, cp, validation_partitions=4)

            fp, cp = self._validation_shards(root / "conservation")
            table = pq.read_table(cp).set_column(6, "joint_commit_count", pa.array([2, 1, 1], type=pa.int64()))
            pq.write_table(table, cp)
            with self.assertRaisesRegex(ValueError, "scalar invariant"):
                validate_shard_pair("o/r", "h", TEST_BASE_COMMIT, fp, cp, validation_partitions=4)

            fp, cp = self._validation_shards(root / "schema")
            pq.write_table(pa.table({"repository": ["o/r"]}), cp)
            with self.assertRaisesRegex(ValueError, "missing columns"):
                validate_shard_pair("o/r", "h", TEST_BASE_COMMIT, fp, cp, validation_partitions=4)

            fp, cp = self._validation_shards(root / "corrupt")
            cp.write_bytes(b"not parquet")
            with self.assertRaisesRegex(ValueError, "unreadable Parquet"):
                validate_shard_pair("o/r", "h", TEST_BASE_COMMIT, fp, cp, validation_partitions=4)


if __name__ == "__main__":
    unittest.main()
