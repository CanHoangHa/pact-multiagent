from __future__ import annotations

import json
import subprocess

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from pact_artifact.data.confirmatory.decision_identity import decision_semantic_sha256
from pact_artifact.interaction_graph.git_history import projected
from pact_artifact.interaction_graph.git_history.projected import (
    ProjectedCommit,
    ProjectedHistoryError,
    _merge_lineage_aliases,
    aggregate_projected_history,
    build_candidate_g,
    _write_edges,
    parse_name_status_history,
    raw_ancestry_metadata,
    stream_ordinary_ancestors,
)


def _git(repo, *args: str) -> str:
    completed = subprocess.run(
        ["git", *args],
        cwd=repo,
        check=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    return completed.stdout.strip()


def _commit(repo, path: str, content: str, message: str) -> str:
    (repo / path).write_text(content, encoding="utf-8")
    _git(repo, "add", path)
    _git(repo, "commit", "-q", "-m", message)
    return _git(repo, "rev-parse", "HEAD")


def _merge_history(repo):
    _git(repo, "init", "-q")
    _git(repo, "config", "user.email", "test@example.com")
    _git(repo, "config", "user.name", "PACT Test")
    root = _commit(repo, "root.txt", "root\n", "root")
    primary = _git(repo, "branch", "--show-current")
    _git(repo, "checkout", "-q", "-b", "side")
    side = _commit(repo, "side.py", "side\n", "side")
    _git(repo, "checkout", "-q", primary)
    main = _commit(repo, "main.py", "main\n", "main")
    _git(repo, "merge", "--no-ff", "-q", "side", "-m", "merge side")
    return root, side, main, _git(repo, "rev-parse", "HEAD")


def test_projected_history_uses_relevant_files_and_exact_jaccard():
    commits = [
        ProjectedCommit(
            sha="a" * 40,
            timestamp="2024-01-01T00:00:00+00:00",
            changed_files=("src/a.py", "src/b.py", "unrelated.py"),
        ),
        ProjectedCommit(
            sha="b" * 40,
            timestamp="2024-01-02T00:00:00+00:00",
            changed_files=("src/a.py",),
        ),
        ProjectedCommit(
            sha="c" * 40,
            timestamp="2024-02-01T00:00:00+00:00",
            changed_files=("src/a.py", "src/b.py"),
        ),
    ]
    rows, report = aggregate_projected_history(
        commits,
        {"src/a.py", "src/b.py"},
        cutoff_timestamp="2024-01-10T00:00:00+00:00",
    )

    assert len(rows) == 1
    assert rows[0]["ordinary_joint_commit_count"] == 1
    assert rows[0]["file_a_ordinary_commit_count"] == 2
    assert rows[0]["file_b_ordinary_commit_count"] == 1
    assert rows[0]["union_ordinary_commit_count"] == 2
    assert rows[0]["cochange_jaccard"] == 0.5
    assert rows[0]["latest_evidence_commit"] == "a" * 40
    assert report["commits_excluded_by_timestamp"] == 1
    assert report["truncation_applied"] is False


def test_projected_history_excludes_large_commits_from_primary():
    changed = tuple(
        ["src/a.py", "src/b.py"] + [f"other/{index}.txt" for index in range(101)]
    )
    rows, report = aggregate_projected_history(
        [
            ProjectedCommit(
                sha="d" * 40,
                timestamp="2023-01-01T00:00:00Z",
                changed_files=changed,
            )
        ],
        {"src/a.py", "src/b.py"},
        cutoff_timestamp="2024-01-01T00:00:00Z",
        lookback_days=365,
        max_changed_files=100,
    )
    assert rows == []
    assert report["large_commits_over_100_files_seen"] == 1
    assert report["commits_excluded_as_large"] == 1
    assert report["large_commits_over_100_files_included"] == 0
    assert report["largest_commit_file_count"] == 103


def test_projected_history_sensitivities_change_one_policy_at_a_time():
    commits = [
        ProjectedCommit(
            sha="a" * 40,
            timestamp="2022-06-01T00:00:00+00:00",
            changed_files=("src/a.py", "src/b.py"),
        ),
        ProjectedCommit(
            sha="b" * 40,
            timestamp="2023-08-01T00:00:00+00:00",
            changed_files=("src/a.py", "src/b.py"),
            total_changed_files=101,
        ),
    ]
    resources = {"src/a.py", "src/b.py"}
    cutoff = "2024-01-01T00:00:00+00:00"

    primary, _ = aggregate_projected_history(
        commits,
        resources,
        cutoff_timestamp=cutoff,
        lookback_days=365,
        max_changed_files=100,
    )
    lookback, _ = aggregate_projected_history(
        commits,
        resources,
        cutoff_timestamp=cutoff,
        lookback_days=730,
        max_changed_files=100,
    )
    include_large, _ = aggregate_projected_history(
        commits,
        resources,
        cutoff_timestamp=cutoff,
        lookback_days=365,
        max_changed_files=None,
    )

    assert primary == []
    assert lookback[0]["ordinary_joint_commit_count"] == 1
    assert include_large[0]["ordinary_joint_commit_count"] == 1


def test_name_status_parser_maps_pre_rename_history_to_frozen_resource():
    output = (
        "\x00" + "a" * 40 + "\t2024-01-02T00:00:00+00:00\n"
        "R100\tsrc/old.py\tsrc/new.py\n"
        "\x00" + "b" * 40 + "\t2024-01-01T00:00:00+00:00\n"
        "M\tsrc/old.py\n"
    )

    commits = list(parse_name_status_history(output, {"src/new.py"}))

    assert commits[0].changed_files == ("src/new.py",)
    assert commits[0].renamed_paths == 1
    assert commits[1].changed_files == ("src/new.py",)


def test_name_status_parser_fails_closed_on_ambiguous_lineage_rename():
    output = (
        "\x00" + "a" * 40 + "\t2024-01-02T00:00:00+00:00\n"
        "R100\tsrc/new.py\tsrc/branch.py\n"
    )

    with pytest.raises(ProjectedHistoryError, match="ambiguous multi-lineage rename"):
        list(parse_name_status_history(output, {"src/new.py"}))


def test_name_status_parser_stops_lineage_at_add_before_older_rename():
    output = (
        "\x00" + "a" * 40 + "\t2013-01-25T04:50:53+00:00\n"
        "A\tcharade/cp949prober.py\n"
        "\x00" + "b" * 40 + "\t2013-01-24T14:23:01+00:00\n"
        "R081\tcharade/cp949prober.py\tcharade/euckrprober.py\n"
        "\x00" + "c" * 40 + "\t2013-01-23T00:00:00+00:00\n"
        "M\tcharade/cp949prober.py\n"
    )

    commits = list(
        parse_name_status_history(
            output,
            {"chardet/cp949prober.py", "chardet/euckrprober.py"},
            initial_aliases={
                "charade/cp949prober.py": "chardet/cp949prober.py",
                "charade/euckrprober.py": "chardet/euckrprober.py",
            },
        )
    )

    assert commits[0].changed_files == ("chardet/cp949prober.py",)
    assert commits[1].changed_files == ("chardet/euckrprober.py",)
    assert commits[2].changed_files == ("chardet/euckrprober.py",)


def test_merge_lineage_unique_parent_mapping_is_accepted(tmp_path):
    _git(tmp_path, "init", "-q")
    _git(tmp_path, "config", "user.email", "test@example.com")
    _git(tmp_path, "config", "user.name", "PACT Test")
    _commit(tmp_path, "models.py", "models\n", "root")
    primary = _git(tmp_path, "branch", "--show-current")
    _git(tmp_path, "checkout", "-q", "-b", "split")
    _git(tmp_path, "mv", "models.py", "worksheet.py")
    _git(tmp_path, "commit", "-q", "-m", "rename worksheet")
    split = _git(tmp_path, "rev-parse", "HEAD")
    _git(tmp_path, "checkout", "-q", primary)
    _commit(tmp_path, "models.py", "models updated\n", "primary update")
    _git(tmp_path, "merge", "--no-ff", "-q", "split", "-m", "merge split")
    merge = _git(tmp_path, "rev-parse", "HEAD")
    primary_parent, split_parent = _git(
        tmp_path, "rev-list", "--parents", "-n", "1", merge
    ).split()[1:]

    aliases = _merge_lineage_aliases(
        tmp_path,
        merge,
        (primary_parent, split_parent),
        {"worksheet.py"},
        rename_similarity_percent=50,
    )

    assert aliases == {"models.py": "worksheet.py"}


def test_merge_lineage_accepts_multiple_independent_target_mappings(tmp_path):
    _git(tmp_path, "init", "-q")
    _git(tmp_path, "config", "user.email", "test@example.com")
    _git(tmp_path, "config", "user.name", "PACT Test")
    _commit(tmp_path, "old_one.py", "one\n", "root one")
    _commit(tmp_path, "old_two.py", "two\n", "root two")
    primary = _git(tmp_path, "branch", "--show-current")
    _git(tmp_path, "checkout", "-q", "-b", "split")
    _git(tmp_path, "mv", "old_one.py", "new_one.py")
    _git(tmp_path, "mv", "old_two.py", "new_two.py")
    _git(tmp_path, "commit", "-q", "-m", "rename both files")
    _git(tmp_path, "checkout", "-q", primary)
    _git(tmp_path, "merge", "--no-ff", "-q", "split", "-m", "merge split")
    merge = _git(tmp_path, "rev-parse", "HEAD")
    parents = tuple(_git(tmp_path, "rev-list", "--parents", "-n", "1", merge).split()[1:])

    aliases = _merge_lineage_aliases(
        tmp_path,
        merge,
        parents,
        {"new_one.py", "new_two.py"},
        rename_similarity_percent=50,
    )

    assert aliases == {
        "old_one.py": "new_one.py",
        "old_two.py": "new_two.py",
    }


def test_merge_lineage_competing_parent_mappings_fail_closed(monkeypatch, tmp_path):
    import pact_artifact.interaction_graph.git_history.projected as projected

    parent_one = "1" * 40
    parent_two = "2" * 40
    merge = "3" * 40

    def fake_git(_repo, *args):
        if args[0] == "diff":
            return (
                "R100\tmodels.py\tworksheet.py\n"
                if args[-2] == parent_one
                else "R100\tlegacy.py\tworksheet.py\n"
            )
        raise AssertionError(args)

    monkeypatch.setattr(projected, "_git", fake_git)

    with pytest.raises(ProjectedHistoryError, match="ambiguous merge-lineage"):
        _merge_lineage_aliases(
            tmp_path,
            merge,
            (parent_one, parent_two),
            {"worksheet.py"},
            rename_similarity_percent=50,
        )


def test_merge_lineage_target_without_parent_proof_fails_closed(monkeypatch, tmp_path):
    import pact_artifact.interaction_graph.git_history.projected as projected

    parent_one = "1" * 40
    parent_two = "2" * 40
    merge = "3" * 40

    merge_base = "0" * 40

    def fake_git(_repo, *args):
        if args[0] == "merge-base":
            return merge_base + "\n"
        if args[0] == "diff":
            if args[-2] == parent_one:
                return "R100\tmodels.py\tworksheet.py\n"
            if args[-2] == parent_two:
                return ""
            if args[-2] == merge_base and args[-1] == parent_two:
                return "A\tworksheet.py\n"
        raise AssertionError(args)

    def fake_run_git(_repo, *args, check=True):
        return type("Completed", (), {"returncode": 0, "stdout": ""})()

    monkeypatch.setattr(projected, "_git", fake_git)
    monkeypatch.setattr(projected, "_run_git", fake_run_git)

    with pytest.raises(ProjectedHistoryError, match="lacks unique parent lineage proof"):
        _merge_lineage_aliases(
            tmp_path,
            merge,
            (parent_one, parent_two),
            {"worksheet.py"},
            rename_similarity_percent=50,
        )


def test_merge_lineage_multiple_merge_bases_must_all_prove_same_mapping(
    monkeypatch, tmp_path
):
    import pact_artifact.interaction_graph.git_history.projected as projected

    parent_one = "1" * 40
    parent_two = "2" * 40
    merge = "3" * 40
    merge_bases = ("a" * 40, "b" * 40)

    def fake_git(_repo, *args):
        if args[0] == "merge-base":
            return "\n".join(merge_bases) + "\n"
        if args[0] == "diff":
            if args[-2] == parent_one:
                return "R052\tdeps_builder.py\tgraph/graph_builder.py\n"
            if args[-2] == parent_two:
                return ""
            if args[-2] in merge_bases and args[-1] == parent_two:
                return "R052\tdeps_builder.py\tgraph/graph_builder.py\n"
        raise AssertionError(args)

    monkeypatch.setattr(projected, "_git", fake_git)
    monkeypatch.setattr(
        projected,
        "_run_git",
        lambda *_args, **_kwargs: type(
            "Completed", (), {"returncode": 0, "stdout": ""}
        )(),
    )

    assert _merge_lineage_aliases(
        tmp_path,
        merge,
        (parent_one, parent_two),
        {"graph/graph_builder.py"},
        rename_similarity_percent=50,
    ) == {"deps_builder.py": "graph/graph_builder.py"}


def test_merge_lineage_disagreeing_merge_base_fails_closed(monkeypatch, tmp_path):
    import pact_artifact.interaction_graph.git_history.projected as projected

    parent_one = "1" * 40
    parent_two = "2" * 40
    merge = "3" * 40
    base_one, base_two = "a" * 40, "b" * 40

    def fake_git(_repo, *args):
        if args[0] == "merge-base":
            return f"{base_one}\n{base_two}\n"
        if args[0] == "diff":
            if args[-2] == parent_one:
                return "R052\tdeps_builder.py\tgraph/graph_builder.py\n"
            if args[-2] == parent_two:
                return ""
            if args[-2] == base_one:
                return "R052\tdeps_builder.py\tgraph/graph_builder.py\n"
            if args[-2] == base_two:
                return "A\tgraph/graph_builder.py\n"
        raise AssertionError(args)

    monkeypatch.setattr(projected, "_git", fake_git)
    monkeypatch.setattr(
        projected,
        "_run_git",
        lambda *_args, **_kwargs: type(
            "Completed", (), {"returncode": 0, "stdout": ""}
        )(),
    )

    with pytest.raises(ProjectedHistoryError, match="lacks unique parent lineage proof"):
        _merge_lineage_aliases(
            tmp_path,
            merge,
            (parent_one, parent_two),
            {"graph/graph_builder.py"},
            rename_similarity_percent=50,
        )


@pytest.mark.parametrize(
    "competing_row",
    [
        "C100\tmodels.py\tworksheet.py\n",
        "A\tworksheet.py\n",
        "D\tmodels.py\n",
    ],
)
def test_merge_lineage_copy_add_delete_competition_fails_closed(
    monkeypatch, tmp_path, competing_row
):
    import pact_artifact.interaction_graph.git_history.projected as projected

    parent_one = "1" * 40
    parent_two = "2" * 40
    merge = "3" * 40

    def fake_git(_repo, *args):
        if args[0] == "diff":
            return (
                "R100\tmodels.py\tworksheet.py\n"
                if args[-2] == parent_one
                else competing_row
            )
        raise AssertionError(args)

    monkeypatch.setattr(projected, "_git", fake_git)

    with pytest.raises(ProjectedHistoryError, match="ambiguous merge-lineage"):
        _merge_lineage_aliases(
            tmp_path,
            merge,
            (parent_one, parent_two),
            {"worksheet.py"},
            rename_similarity_percent=50,
        )


def test_projected_history_rejects_non_normalized_resources():
    with pytest.raises(ProjectedHistoryError, match="normalized POSIX"):
        aggregate_projected_history(
            [], {"src\\a.py"}, cutoff_timestamp="2024-01-01T00:00:00Z"
        )


def test_empty_projected_evidence_is_a_typed_declared_control_table(tmp_path):
    path = tmp_path / "empty_edges.parquet"

    _write_edges(path, [])

    assert pq.read_table(path).num_rows == 0
    assert "file_a" in pq.read_schema(path).names


def test_raw_ancestry_includes_every_merge_parent_and_excludes_base(tmp_path):
    root, side, main, base = _merge_history(tmp_path)

    metadata = raw_ancestry_metadata(tmp_path, base, lookback_days=365)
    commits = list(
        stream_ordinary_ancestors(
            tmp_path,
            base,
            {"side.py", "main.py"},
            rename_similarity_percent=50,
        )
    )

    assert metadata["base_commit_full"] == base
    assert metadata["raw_ancestry_commit_count"] == 3
    assert base not in {commit.sha for commit in commits}
    assert {root, side, main}.issubset(
        set(_git(tmp_path, "rev-list", base).splitlines())
    )
    assert {side, main}.issubset({commit.sha for commit in commits})


def test_projected_history_applies_registered_minimum_timestamp(
    monkeypatch, tmp_path
):
    base = "f" * 40
    commit = "a" * 40
    minimum = "2023-01-01T00:00:00+00:00"
    observed_calls: list[tuple[str, ...]] = []

    def fake_git(_repo, *args):
        observed_calls.append(args)
        if args[:2] == ("rev-parse", "--verify"):
            return f"{base}\n"
        if args[0] == "rev-list":
            return ""
        if args[0] == "log":
            return f"\x00{commit}\t2023-02-01T00:00:00+00:00\nM\tsrc/current.py\n"
        raise AssertionError(args)

    monkeypatch.setattr(projected, "_git", fake_git)

    commits = list(
        stream_ordinary_ancestors(
            tmp_path,
            base,
            {"src/current.py"},
            rename_similarity_percent=50,
            minimum_timestamp=minimum,
        )
    )

    assert commits[0].changed_files == ("src/current.py",)
    assert sum(
        f"--since-as-filter={minimum}" in call for call in observed_calls
    ) == 2


def test_root_base_has_empty_raw_ancestry_and_is_truncated(tmp_path):
    _git(tmp_path, "init", "-q")
    _git(tmp_path, "config", "user.email", "test@example.com")
    _git(tmp_path, "config", "user.name", "PACT Test")
    base = _commit(tmp_path, "root.txt", "root\n", "root")

    metadata = raw_ancestry_metadata(tmp_path, base, lookback_days=365)

    assert metadata["raw_ancestry_commit_count"] == 0
    assert metadata["history_left_truncated"] is True
    assert metadata["observable_history_start"] == metadata["base_commit_committer_time"]


def test_replace_refs_do_not_change_raw_ancestry_contract(tmp_path):
    _root, side, main, base = _merge_history(tmp_path)
    before = raw_ancestry_metadata(tmp_path, base, lookback_days=365)

    _git(tmp_path, "replace", side, main)
    after = raw_ancestry_metadata(tmp_path, base, lookback_days=365)

    assert after["raw_ancestry_commit_set_sha256"] == before["raw_ancestry_commit_set_sha256"]
    assert after["object_format"] == "sha1"


def test_candidate_g_builds_three_variants_from_pre_pilot_manifest(tmp_path):
    working = tmp_path / "working"
    working.mkdir()
    _git(working, "init", "-q")
    _git(working, "config", "user.email", "test@example.com")
    _git(working, "config", "user.name", "PACT Test")
    (working / "a.py").write_text("a\n", encoding="utf-8")
    (working / "b.py").write_text("b\n", encoding="utf-8")
    _git(working, "add", "a.py", "b.py")
    _git(working, "commit", "-q", "-m", "add cochanged resources")
    base = _commit(working, "marker.txt", "base\n", "pin base")

    cache = tmp_path / "cache"
    cached_repo = cache / "repos" / "acme__repo.git"
    cached_repo.parent.mkdir(parents=True)
    _git(tmp_path, "clone", "--bare", str(working), str(cached_repo))

    inputs = tmp_path / "inputs"
    inputs.mkdir()
    graph = tmp_path / "graph"
    decision = {
        "schema": "pact.static-allocation-data-protocol/v1",
        "status": "FROZEN",
        "candidate_graph_timing": "PRE_PILOT_EXACT_MAXIMUM_COHORT",
        "post_gate_graph_operation": "SLICE_ONLY_NO_EXTRACTION",
        "git_history_view": "RAW_ANCESTRY",
        "git_replace_policy": "IGNORE_REPLACE_REFS",
        "git_invocation_requirement": "NO_REPLACE_OBJECTS_FOR_ALL_SCIENTIFIC_READS",
        "history_window_policy": "CLAMP_TO_OBSERVABLE_RAW_ANCESTRY",
        "repository_protocol": {
            "initial_confirmatory_repositories": 1,
            "maximum_confirmatory_repositories": 1,
        },
        "interaction_graph_v1": {
            "status": "FROZEN",
            "name": "cochange_jaccard",
            "version": 1,
            "normalization": "joint_commits/(left_commits+right_commits-joint_commits)",
            "truncation": "exclude_commits_over_100_files",
            "collision_policy": "unit_same_file",
            "independent_of_h": True,
            "ordinary_commits_only": True,
            "windows_disjoint": True,
            "zero_independent_edge_policy": "retain_as_declared_control",
            "lookback_days": 365,
            "large_commit_max_files": 100,
            "rename_similarity_percent": 50,
            "sensitivity_lookback_days": 730,
        },
    }
    decision_path = tmp_path / "decision.json"
    decision_path.write_text(json.dumps(decision), encoding="utf-8")
    pq.write_table(
        pa.Table.from_pylist(
            [{
                "repository_id": "acme/repo",
                "base_commit_full": base,
                "repository_local_path": "obsolete-portable-path",
                "partition": "confirmatory_initial",
                "reserve_rank": None,
            }]
        ),
        inputs / "repository_split.parquet",
    )
    pq.write_table(
        pa.Table.from_pylist(
            [
                {"repository_id": "acme/repo", "base_commit_full": base, "resource": "a.py"},
                {"repository_id": "acme/repo", "base_commit_full": base, "resource": "b.py"},
            ]
        ),
        inputs / "resource_projection.parquet",
    )
    pq.write_table(
        pa.Table.from_pylist(
            [
                {"instance_id": "task-a", "repository_id": "acme/repo", "target_files": ["a.py"]},
                {"instance_id": "task-b", "repository_id": "acme/repo", "target_files": ["b.py"]},
            ]
        ),
        inputs / "selected_tasks.parquet",
    )
    pq.write_table(
        pa.Table.from_pylist(
            [{
                "episode_id": "episode-1",
                "workload_id": "workload-1",
                "repository_id": "acme/repo",
                "partition": "confirmatory_initial",
                "task_ids": ["task-a", "task-b"],
                "N": 2,
            }]
        ),
        inputs / "episodes_all_candidate.parquet",
    )
    manifest = {
        "schema": "pact.confirmatory-g40-manifest/v1",
        "status": "CANDIDATE_NOT_FROZEN",
        "decision_semantic_sha256": decision_semantic_sha256(decision),
        "repositories": [{
            "candidate_rank": 1,
            "repository_id": "acme/repo",
            "base_commit_full": base,
            "source_partition": "confirmatory_initial",
            "reserve_rank": None,
        }],
    }
    manifest_path = inputs / "confirmatory_40_manifest.json"
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    config_path = tmp_path / "config.json"
    config_path.write_text(
        json.dumps(
            {
                "output_root": str(inputs),
                "g_output_root": str(graph),
                "decision_record": str(decision_path),
            }
        ),
        encoding="utf-8",
    )

    report = build_candidate_g(
        config_path,
        candidate_manifest_path=manifest_path,
        cache_root=cache,
    )

    assert report["repositories"] == 1
    assert not (graph / "interaction_weights_candidate.json").exists()
    for name in (
        "interaction_weights_primary.json",
        "interaction_weights_sensitivity_730d.json",
        "interaction_weights_sensitivity_include_large.json",
    ):
        assert (graph / name).is_file()
