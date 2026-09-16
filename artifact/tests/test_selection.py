from __future__ import annotations

import unittest
import json
import tempfile
from pathlib import Path

from pact_artifact.data.mergebench_v2.selection import (
    FROZEN_QUOTAS,
    SELECTION_SEED,
    rank_candidate,
    generate_selection_v1,
    generate_selection_800,
    select_candidates,
)


class SelectionTests(unittest.TestCase):
    def test_release_derived_csharp_source_is_reconstructed_deterministically(self):
        from pact_artifact.data.mergebench_v2.candidate_index import recover_csharp_source

        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            scope = root / "scope"
            scope.mkdir()
            import pyarrow as pa
            import pyarrow.parquet as pq
            pq.write_table(pa.table({
                "language": ["csharp", "csharp", "python"],
                "repository": ["B/Repo", "A/Repo", "ignored/x"],
                "normalized_repository": ["b/repo", "a/repo", "ignored/x"],
                "source_csv": [
                    "builder_input_repos_reaper_C#_0_1000.csv",
                    "builder_input_repos_reaper_C#_0_1000.csv",
                    "other.csv",
                ],
                "selection_rank": [1, 0, 0],
            }), scope / "selected_repositories_by_language.parquet")
            destination = root / "builder_input_repos_reaper_C#_0_1000.csv"
            metadata = recover_csharp_source(scope, destination, expected_rows=2)
            self.assertEqual(metadata["rows_written"], 2)
            self.assertEqual(destination.read_text(encoding="utf-8").splitlines()[1:], [
                "0,A/Repo,CSharp",
                "1,B/Repo,CSharp",
            ])

    def test_ranking_is_stable_and_does_not_use_builtin_hash(self):
        row = {"partition_id": "python/test", "repository": "Owner/Repo"}
        first = rank_candidate(row)
        second = rank_candidate(dict(row))
        self.assertEqual(first, second)
        self.assertEqual(len(first), 64)
        self.assertEqual(SELECTION_SEED, "PACT_MERGEBENCH_SELECTION_V1")

    def test_selection_is_deterministic_nested_and_quota_exact(self):
        rows = []
        for partition, quota in FROZEN_QUOTAS.items():
            for index in range(max(max(value.values()) for value in FROZEN_QUOTAS.values()) + 3):
                rows.append({
                    "partition_id": partition,
                    "repository": f"owner-{partition.replace('/', '-')}/{index}",
                    "language": partition.split("/", 1)[0],
                })
        first = select_candidates(rows, target="target_020")
        second = select_candidates(list(reversed(rows)), target="target_020")
        self.assertEqual(first, second)
        self.assertEqual(len(first), 20)
        self.assertEqual(
            {partition: sum(row["partition_id"] == partition for row in first) for partition in FROZEN_QUOTAS},
            {partition: quotas["target_020"] for partition, quotas in FROZEN_QUOTAS.items()},
        )
        hundred = select_candidates(rows, target="target_100")
        two_hundred = select_candidates(rows, target="target_200")
        four_hundred = select_candidates(rows, target="target_400")
        eight_hundred = select_candidates(rows, target="target_800")
        self.assertEqual(len(hundred), 100)
        self.assertEqual(len(two_hundred), 200)
        self.assertEqual(len(four_hundred), 400)
        self.assertEqual(len(eight_hundred), 800)
        ids20 = {row["canonical_repository_identity"] for row in first}
        ids100 = {row["canonical_repository_identity"] for row in hundred}
        self.assertTrue(ids20 < ids100)
        ids200 = {row["canonical_repository_identity"] for row in two_hundred}
        ids400 = {row["canonical_repository_identity"] for row in four_hundred}
        ids800 = {row["canonical_repository_identity"] for row in eight_hundred}
        self.assertTrue(ids100 < ids200 < ids400 < ids800)
        self.assertEqual(len(ids800 - ids400), 400)

    def test_duplicate_identity_is_rejected_or_reserved_without_silent_drop(self):
        rows = [
            {"partition_id": "c/test", "repository": "owner/repo", "language": "c"},
            {"partition_id": "c/test", "repository": "https://github.com/owner/repo.git", "language": "c"},
        ]
        rows.extend(
            {"partition_id": partition, "repository": f"other/{partition.replace('/', '-')}-{index}", "language": partition.split("/", 1)[0]}
            for partition, quotas in FROZEN_QUOTAS.items()
            if partition != "c/test"
            for index in range(quotas["target_020"])
        )
        selected, reserve = select_candidates(rows, target="target_020", include_reserve=True)
        self.assertEqual(sum(row["partition_id"] == "c/test" for row in selected), 1)
        duplicate = next(row for row in reserve if row.get("exclusion_reason") == "duplicate_canonical_repository_identity")
        self.assertEqual(duplicate["eligibility_status"], "PRE_REPLAY_INELIGIBLE")

    def test_frozen_source_generation_is_deterministic_and_nested(self):
        root = Path(__file__).parents[1] / "mergebench_v2"
        candidate = root / "01_candidate_provenance" / "candidate_repository_index.parquet"
        official = root / "00_source" / "official_cases.parquet"
        if not candidate.is_file() or not official.is_file():
            self.skipTest("requires local MergeBench candidate and official Parquet inputs")
        with tempfile.TemporaryDirectory() as first_dir, tempfile.TemporaryDirectory() as second_dir:
            generate_selection_v1(candidate, official, Path(first_dir))
            generate_selection_800(candidate, official, Path(first_dir))
            generate_selection_v1(candidate, official, Path(second_dir))
            generate_selection_800(candidate, official, Path(second_dir))
            first = {target: json.loads((Path(first_dir) / f"{target}.json").read_text()) for target in ("target_020", "target_100", "target_200", "target_400", "target_800")}
            second = {target: json.loads((Path(second_dir) / f"{target}.json").read_text()) for target in first}
            for target in first:
                self.assertEqual(first[target]["repositories"], second[target]["repositories"])
                self.assertEqual(len(first[target]["repositories"]), int(target.removeprefix("target_")))
            ids20 = {row["repository_uid"] for row in first["target_020"]["repositories"]}
            ids100 = {row["repository_uid"] for row in first["target_100"]["repositories"]}
            ids200 = {row["repository_uid"] for row in first["target_200"]["repositories"]}
            ids400 = {row["repository_uid"] for row in first["target_400"]["repositories"]}
            ids800 = {row["repository_uid"] for row in first["target_800"]["repositories"]}
            self.assertTrue(ids20 < ids100 < ids200 < ids400 < ids800)
            for target, expected in (("target_020", 2), ("target_100", 7), ("target_200", 14), ("target_400", 28), ("target_800", 56)):
                self.assertEqual(sum(row["partition_id"] == "csharp/test" for row in first[target]["repositories"]), expected)
