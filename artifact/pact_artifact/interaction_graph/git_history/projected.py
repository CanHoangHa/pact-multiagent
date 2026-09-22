"""Build candidate Git co-change G over a frozen workload resource projection.

The primary graph uses a preregistered 12-month ordinary-commit lookback, follows Git
renames at 50% similarity, and excludes commits changing more than 100 files.  Two
blinded sensitivity variants are emitted alongside it: a 24-month lookback and a
12-month graph retaining large commits.  Every variant is projected to the frozen
target-file universe before pairs are enumerated.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
from collections import Counter, defaultdict
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from itertools import combinations
from pathlib import Path
from typing import Any, Mapping

import pyarrow as pa
import pyarrow.parquet as pq

from pact_artifact.data.confirmatory.decision_identity import (
    decision_semantic_sha256,
)
from pact_artifact.data.confirmatory.selection import (
    load_candidate_g40_manifest,
)

REPORT_SCHEMA = "pact.projected-cochange-report/v1"
INTERACTION_SCHEMA = "pact.confirmatory-interaction/v1"
CANDIDATE_STATUS = "CANDIDATE_NOT_FROZEN"
RAW_ANCESTRY_SCHEMA = "pact.raw-ancestry-set/v1"
RAW_ANCESTRY_ALGORITHM_VERSION = "raw-ancestry-set/v1"
EDGE_TABLE_SCHEMA = pa.schema(
    [
        ("file_a", pa.string()),
        ("file_b", pa.string()),
        ("ordinary_joint_commit_count", pa.int64()),
        ("file_a_ordinary_commit_count", pa.int64()),
        ("file_b_ordinary_commit_count", pa.int64()),
        ("union_ordinary_commit_count", pa.int64()),
        ("cochange_jaccard", pa.float64()),
        ("latest_evidence_commit", pa.string()),
        ("latest_evidence_timestamp", pa.string()),
        ("cutoff_timestamp", pa.string()),
        ("repository_id", pa.string()),
        ("base_commit_full", pa.string()),
        ("evidence_type", pa.string()),
        ("sensitivity_variant", pa.string()),
    ]
)


class ProjectedHistoryError(ValueError):
    """Projected Git evidence cannot satisfy its declared contract."""


@dataclass(frozen=True)
class ProjectedCommit:
    sha: str
    timestamp: str
    changed_files: tuple[str, ...]
    total_changed_files: int | None = None
    renamed_paths: int = 0


def _sha256(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _timestamp(value: str) -> datetime:
    try:
        return datetime.fromisoformat(value)
    except ValueError as exc:
        raise ProjectedHistoryError(f"invalid Git timestamp: {value!r}") from exc


def _run_git(repo: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    environment = os.environ.copy()
    # This is intentionally set for every scientific read.  A local refs/replace
    # must not change the candidate graph or provenance of identical raw objects.
    environment["GIT_NO_REPLACE_OBJECTS"] = "1"
    try:
        return subprocess.run(
            ["git", "--no-replace-objects", "-c", "core.quotepath=false", *args],
            cwd=repo,
            check=check,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=environment,
        )
    except (OSError, subprocess.CalledProcessError) as exc:
        detail = getattr(exc, "stderr", "") or str(exc)
        raise ProjectedHistoryError(f"git {' '.join(args)} failed in {repo}: {detail}") from exc


def _git(repo: Path, *args: str) -> str:
    return _run_git(repo, *args).stdout


def _git_optional(repo: Path, *args: str) -> str:
    completed = _run_git(repo, *args, check=False)
    if completed.returncode not in {0, 1}:
        raise ProjectedHistoryError(
            f"git {' '.join(args)} failed in {repo}: {completed.stderr}"
        )
    return completed.stdout if completed.returncode == 0 else ""


def parse_name_status_history(
    output: str,
    resources: Iterable[str],
    *,
    exclude_commit_ids: Iterable[str] = (),
    initial_aliases: Mapping[str, str] | None = None,
) -> Iterator[ProjectedCommit]:
    """Parse newest-first ``git log --name-status`` output and follow renames.

    The alias map walks backwards through history.  When ``new.py`` was renamed from
    ``old.py``, changes to ``old.py`` in older commits remain evidence for the frozen
    resource ``new.py``.
    """

    aliases = {resource: resource for resource in resources}
    if initial_aliases:
        for old_path, canonical in initial_aliases.items():
            existing = aliases.get(old_path)
            if existing is not None and existing != canonical:
                raise ProjectedHistoryError(
                    "conflicting initial projected history aliases"
                )
            aliases[old_path] = canonical
    excluded = frozenset(exclude_commit_ids)
    for block in output.split("\x00"):
        lines = [line.rstrip("\r") for line in block.splitlines() if line.strip()]
        if not lines:
            continue
        header = lines[0].split("\t", 1)
        if len(header) != 2 or len(header[0]) != 40:
            raise ProjectedHistoryError("malformed projected Git history header")
        changed: set[str] = set()
        changed_entries = renamed_paths = 0
        for line in lines[1:]:
            fields = line.split("\t")
            status = fields[0]
            if status.startswith("R") and len(fields) == 3:
                old_path, new_path = fields[1].replace("\\", "/"), fields[2].replace("\\", "/")
                changed_entries += 1
                old_alias = aliases.get(old_path)
                new_alias = aliases.get(new_path)
                if old_alias is not None and new_alias is None:
                    raise ProjectedHistoryError(
                        "ambiguous multi-lineage rename order for projected resource; "
                        f"commit={header[0]}, old_path={old_path}, new_path={new_path}, "
                        f"old_alias={old_alias}, new_alias={new_alias}"
                    )
                if old_alias is not None and new_alias is not None and old_alias != new_alias:
                    raise ProjectedHistoryError(
                        "conflicting multi-lineage rename aliases for projected resource; "
                        f"commit={header[0]}, old_path={old_path}, new_path={new_path}, "
                        f"old_alias={old_alias}, new_alias={new_alias}"
                    )
                canonical = new_alias
                if canonical is not None:
                    renamed_paths += 1
                    changed.add(canonical)
                    aliases[old_path] = canonical
                    aliases.pop(new_path, None)
                continue
            if len(fields) != 2:
                raise ProjectedHistoryError("malformed projected Git name-status row")
            path = fields[1].replace("\\", "/")
            changed_entries += 1
            canonical = aliases.get(path)
            if canonical is not None:
                changed.add(canonical)
                if status == "A":
                    # Walking backwards, an add is the beginning of this path's
                    # current lifetime.  Older commits with the same path belong
                    # to a different lineage unless a rename explicitly reconnects
                    # them.  Keeping the alias here conflates delete/re-create and
                    # copy/re-create histories.
                    aliases.pop(path, None)
        # The base commit is not evidence, but its rename information is useful
        # when mapping a frozen resource name back through its history.
        if header[0] not in excluded:
            yield ProjectedCommit(
                sha=header[0],
                timestamp=header[1],
                changed_files=tuple(sorted(changed)),
                total_changed_files=changed_entries,
                renamed_paths=renamed_paths,
            )


def _canonical_commit(repo: Path, revision: str) -> str:
    value = _git(repo, "rev-parse", "--verify", f"{revision}^{{commit}}").strip()
    if len(value) != 40 or any(character not in "0123456789abcdef" for character in value):
        raise ProjectedHistoryError("scientific Git history requires SHA-1 commit IDs")
    return value


def _object_format(repo: Path) -> str:
    value = _git(repo, "rev-parse", "--show-object-format").strip()
    if value != "sha1":
        raise ProjectedHistoryError(
            f"scientific Git history requires object format sha1, found {value!r}"
        )
    return value


def git_repository_metadata(repo: Path) -> dict[str, Any]:
    """Measure cache properties that can change scientific history visibility."""

    partial_extension = _git_optional(
        repo, "config", "--get", "extensions.partialClone"
    ).strip()
    promisor_remotes = sorted(
        line.strip()
        for line in _git_optional(
            repo,
            "config",
            "--name-only",
            "--get-regexp",
            r"^remote\..*\.promisor$",
        ).splitlines()
        if line.strip()
    )
    return {
        "git_version": _git(repo, "--version").strip(),
        "object_format": _object_format(repo),
        "partial_clone_extension": partial_extension or None,
        "promisor_remote_keys": promisor_remotes,
        "is_partial_clone": bool(partial_extension or promisor_remotes),
    }


def _raw_ancestry_digest(commit_ids: Iterable[str]) -> str:
    canonical = sorted(set(commit_ids))
    if any(len(value) != 40 or any(character not in "0123456789abcdef" for character in value) for value in canonical):
        raise ProjectedHistoryError("raw ancestry contains a non-SHA-1 commit ID")
    payload = ("\n".join(canonical) + "\n").encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def raw_ancestry_metadata(
    repo: Path,
    base_commit: str,
    *,
    lookback_days: int,
) -> dict[str, Any]:
    """Return the canonical all-parent, base-exclusive raw ancestry contract."""

    if lookback_days <= 0:
        raise ProjectedHistoryError("lookback days must be positive")
    object_format = _object_format(repo)
    base = _canonical_commit(repo, base_commit)
    base_timestamp = _base_timestamp(repo, base)
    raw_id_set = set(_git(repo, "rev-list", base).splitlines()) - {base}
    raw_ids = sorted(raw_id_set)
    digest = _raw_ancestry_digest(raw_ids)
    timestamps: dict[str, str] = {}
    for line in _git(repo, "log", base, "--format=%H%x09%cI").splitlines():
        commit, separator, timestamp = line.partition("\t")
        if separator and commit in raw_id_set:
            _timestamp(timestamp)
            timestamps[commit] = timestamp
    if set(timestamps) != raw_id_set:
        raise ProjectedHistoryError("raw ancestry timestamps are incomplete")
    observable_start = (
        min(timestamps.values(), key=_timestamp) if timestamps else base_timestamp
    )
    return {
        "schema": RAW_ANCESTRY_SCHEMA,
        "algorithm_version": RAW_ANCESTRY_ALGORITHM_VERSION,
        "object_format": object_format,
        "base_commit_full": base,
        "base_commit_included": False,
        "ordering": "commit_id_lexicographic_ascending",
        "encoding": "UTF-8",
        "line_ending": "LF",
        "trailing_newline": True,
        "raw_ancestry_commit_count": len(raw_ids),
        "raw_ancestry_commit_set_sha256": digest,
        "base_commit_committer_time": base_timestamp,
        "observable_history_start": observable_start,
        **history_window_metadata(
            base_timestamp,
            observable_start,
            lookback_days=lookback_days,
        ),
    }


def history_window_metadata(
    base_commit_committer_time: str,
    observable_history_start: str,
    *,
    lookback_days: int,
) -> dict[str, Any]:
    """Derive one declared window from already-measured raw ancestry metadata."""

    if lookback_days <= 0:
        raise ProjectedHistoryError("lookback days must be positive")
    nominal_start = _timestamp(base_commit_committer_time) - timedelta(days=lookback_days)
    observed_start = _timestamp(observable_history_start)
    return {
        "lookback_days": lookback_days,
        "effective_start": max(nominal_start, observed_start).isoformat(),
        "history_left_truncated": observed_start > nominal_start,
    }


def _merge_lineage_aliases(
    repo: Path,
    merge: str,
    parents: Sequence[str],
    resources: set[str],
    *,
    rename_similarity_percent: int,
) -> dict[str, str]:
    """Resolve only unique parent-lineage renames into frozen resources.

    Merge commits remain excluded from evidence.  This resolver only supplies
    aliases for older ordinary commits.  Every non-renaming parent must prove the
    same old-to-new lineage from its unique merge base; path existence alone is
    insufficient.
    """

    candidates: list[tuple[str, str, str]] = []
    all_rows: list[tuple[str, ...]] = []
    relevant_rows: list[tuple[str, str, str, str]] = []
    for parent in parents:
        diff = _git(
            repo,
            "diff",
            "--name-status",
            f"--find-renames={rename_similarity_percent}%",
            f"--find-copies={rename_similarity_percent}%",
            parent,
            merge,
        )
        for line in diff.splitlines():
            fields = line.split("\t")
            status = fields[0]
            paths = [field.replace("\\", "/") for field in fields[1:]]
            all_rows.append((parent, status, *paths))
            touched = sorted(set(paths) & resources)
            if not touched:
                continue
            relevant_rows.append((parent, status, *paths))
            if status.startswith("R") and len(paths) == 2 and paths[1] in resources:
                candidates.append((parent, paths[0], paths[1]))

    if not candidates:
        return {}
    candidates_by_target: dict[str, set[tuple[str, str]]] = defaultdict(set)
    for parent, old_path, new_path in candidates:
        candidates_by_target[new_path].add((parent, old_path))
    ambiguous = {
        target: sorted(mappings)
        for target, mappings in candidates_by_target.items()
        if len(mappings) != 1
    }
    if ambiguous:
        raise ProjectedHistoryError(
            "ambiguous merge-lineage rename mapping; "
            f"repository={repo.name}, merge={merge}, "
            f"ambiguous_targets={ambiguous}, relevant_rows={relevant_rows}"
        )

    def prove_parent_lineage(
        candidate_parent: str,
        other_parent: str,
        old_path: str,
        new_path: str,
    ) -> None:
        merge_bases = _git(
            repo, "merge-base", "--all", candidate_parent, other_parent
        ).splitlines()
        if not merge_bases:
            raise ProjectedHistoryError(
                "merge-lineage rename has no merge-base proof; "
                f"repository={repo.name}, merge={merge}, "
                f"parents={(candidate_parent, other_parent)}, "
                f"merge_bases={merge_bases}"
            )

        for merge_base in merge_bases:
            lineage_diff = _git(
                repo,
                "diff",
                "--name-status",
                f"--find-renames={rename_similarity_percent}%",
                f"--find-copies={rename_similarity_percent}%",
                merge_base,
                other_parent,
            )
            relevant: list[tuple[str, ...]] = []
            exact_renames: list[tuple[str, ...]] = []
            for line in lineage_diff.splitlines():
                fields = tuple(field.replace("\\", "/") for field in line.split("\t"))
                if len(fields) < 2:
                    continue
                status, paths = fields[0], fields[1:]
                if not (set(paths) & {old_path, new_path}):
                    continue
                relevant.append(fields)
                if status.startswith("R") and paths == (old_path, new_path):
                    exact_renames.append(fields)

            if len(exact_renames) != 1 or relevant != exact_renames:
                raise ProjectedHistoryError(
                    "merge-lineage rename lacks unique parent lineage proof; "
                    f"repository={repo.name}, merge={merge}, "
                    f"parent={other_parent}, merge_base={merge_base}, "
                    f"expected={(old_path, new_path)}, relevant_rows={relevant}"
                )

    aliases: dict[str, str] = {}
    for new_path, mappings in candidates_by_target.items():
        candidate_parent, old_path = next(iter(mappings))
        candidate_row = (candidate_parent, next(
            row[1] for row in relevant_rows
            if row[0] == candidate_parent and row[2:] == (old_path, new_path)
        ), old_path, new_path)
        for row in all_rows:
            row_paths = set(row[2:])
            if row == candidate_row or row[1].startswith("M"):
                continue
            if row_paths & {old_path, new_path}:
                raise ProjectedHistoryError(
                    "ambiguous merge-lineage rename mapping; "
                    f"repository={repo.name}, merge={merge}, "
                    f"candidate={(candidate_parent, old_path, new_path)}, "
                    f"competing_row={row}"
                )

        source_check = _run_git(
            repo, "cat-file", "-e", f"{candidate_parent}:{old_path}", check=False
        )
        if source_check.returncode != 0:
            raise ProjectedHistoryError(
                "merge-lineage rename source is missing; "
                f"repository={repo.name}, merge={merge}, source={old_path}"
            )
        for parent in parents:
            if parent == candidate_parent:
                continue
            target_check = _run_git(
                repo, "cat-file", "-e", f"{parent}:{new_path}", check=False
            )
            if target_check.returncode != 0:
                raise ProjectedHistoryError(
                    "merge-lineage rename lacks unique parent proof; "
                    f"repository={repo.name}, merge={merge}, parent={parent}, "
                    f"target={new_path}"
                )
            prove_parent_lineage(candidate_parent, parent, old_path, new_path)
        aliases[old_path] = new_path
    return aliases


def stream_ordinary_ancestors(
    repo: Path,
    base_commit: str,
    resources: Iterable[str],
    *,
    rename_similarity_percent: int,
    minimum_timestamp: str | None = None,
) -> Iterator[ProjectedCommit]:
    """Yield all-parent projected non-merge ancestors, excluding the base evidence."""

    if not 0 < rename_similarity_percent <= 100:
        raise ProjectedHistoryError("rename similarity must be in 1..100")
    if minimum_timestamp is not None:
        _timestamp(minimum_timestamp)

    base = _canonical_commit(repo, base_commit)
    resource_set = set(resources)
    initial_aliases: dict[str, str] = {}
    merge_args = ["rev-list", "--merges"]
    if minimum_timestamp is not None:
        merge_args.append(f"--since-as-filter={minimum_timestamp}")
    merge_args.append(base)
    for merge in _git(repo, *merge_args).splitlines():
        parent_line = _git(repo, "rev-list", "--parents", "-n", "1", merge).split()
        aliases = _merge_lineage_aliases(
            repo,
            merge,
            parent_line[1:],
            resource_set,
            rename_similarity_percent=rename_similarity_percent,
        )
        for old_path, new_path in aliases.items():
            previous = initial_aliases.get(old_path)
            if previous is not None and previous != new_path:
                raise ProjectedHistoryError("conflicting merge-lineage rename aliases")
            initial_aliases[old_path] = new_path
    log_args = ["log", "--no-merges"]
    if minimum_timestamp is not None:
        log_args.append(f"--since-as-filter={minimum_timestamp}")
    log_args.extend(
        [
            f"--find-renames={rename_similarity_percent}%",
            "--date=iso-strict",
            "--format=%x00%H%x09%cI",
            "--name-status",
            base,
        ]
    )
    output = _git(repo, *log_args)
    yield from parse_name_status_history(
        output,
        resource_set,
        exclude_commit_ids=(base,),
        initial_aliases=initial_aliases,
    )


def aggregate_projected_history(
    commits: Iterable[ProjectedCommit],
    resources: Iterable[str],
    *,
    cutoff_timestamp: str,
    lookback_days: int | None = None,
    max_changed_files: int | None = None,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Compute exact Jaccard weights after projection to relevant resources."""

    universe = set(resources)
    if not universe or any(not resource or "\\" in resource for resource in universe):
        raise ProjectedHistoryError("resource projection must contain normalized POSIX paths")
    cutoff = _timestamp(cutoff_timestamp)
    if lookback_days is not None and lookback_days <= 0:
        raise ProjectedHistoryError("lookback days must be positive")
    if max_changed_files is not None and max_changed_files <= 1:
        raise ProjectedHistoryError("large-commit threshold must be greater than one")
    lower_bound = cutoff - timedelta(days=lookback_days) if lookback_days else None
    file_counts: Counter[str] = Counter()
    pair_counts: Counter[tuple[str, str]] = Counter()
    pair_latest: dict[tuple[str, str], tuple[datetime, str, str]] = {}
    ordinary_commits = projected_commits = excluded_by_time = pair_events = 0
    excluded_by_lookback = excluded_as_large = 0
    large_seen = large_included = renamed_paths_followed = 0
    largest_commit_files = 0
    for commit in commits:
        ordinary_commits += 1
        changed_count = (
            commit.total_changed_files
            if commit.total_changed_files is not None
            else len(commit.changed_files)
        )
        largest_commit_files = max(largest_commit_files, changed_count)
        large_seen += int(changed_count > 100)
        renamed_paths_followed += commit.renamed_paths
        commit_time = _timestamp(commit.timestamp)
        # The stream is already strictly base-exclusive by commit identity.  An
        # ancestor may share the base commit's second-level committer timestamp;
        # it is still historical evidence, not future leakage.
        if commit_time > cutoff:
            excluded_by_time += 1
            continue
        if lower_bound is not None and commit_time < lower_bound:
            excluded_by_lookback += 1
            continue
        if max_changed_files is not None and changed_count > max_changed_files:
            excluded_as_large += 1
            continue
        large_included += int(changed_count > 100)
        present = sorted(universe.intersection(commit.changed_files))
        if not present:
            continue
        projected_commits += 1
        file_counts.update(present)
        for pair in combinations(present, 2):
            pair_counts[pair] += 1
            pair_events += 1
            old = pair_latest.get(pair)
            current = (commit_time, commit.timestamp, commit.sha)
            if old is None or current[0] > old[0]:
                pair_latest[pair] = current
    rows = []
    for left, right in sorted(pair_counts):
        joint = pair_counts[(left, right)]
        union = file_counts[left] + file_counts[right] - joint
        if union <= 0:
            raise ProjectedHistoryError("co-change union must be positive")
        latest = pair_latest[(left, right)]
        rows.append(
            {
                "file_a": left,
                "file_b": right,
                "ordinary_joint_commit_count": joint,
                "file_a_ordinary_commit_count": file_counts[left],
                "file_b_ordinary_commit_count": file_counts[right],
                "union_ordinary_commit_count": union,
                "cochange_jaccard": joint / union,
                "latest_evidence_commit": latest[2],
                "latest_evidence_timestamp": latest[1],
                "cutoff_timestamp": cutoff_timestamp,
            }
        )
    diagnostics = {
        "ordinary_commits_scanned": ordinary_commits,
        "ordinary_commits_with_projected_resources": projected_commits,
        "commits_excluded_by_timestamp": excluded_by_time,
        "commits_excluded_by_lookback": excluded_by_lookback,
        "commits_excluded_as_large": excluded_as_large,
        "projected_resources_observed": len(file_counts),
        "cochange_edges": len(rows),
        "pair_events": pair_events,
        "large_commits_over_100_files_seen": large_seen,
        "large_commits_over_100_files_included": large_included,
        "largest_commit_file_count": largest_commit_files,
        "renamed_paths_followed": renamed_paths_followed,
        "lookback_days": lookback_days,
        "max_changed_files": max_changed_files,
        "truncation_applied": max_changed_files is not None,
    }
    return rows, diagnostics


def _read_rows(path: Path, columns: Sequence[str]) -> list[dict[str, Any]]:
    available = set(pq.read_schema(path).names)
    missing = set(columns) - available
    if missing:
        raise ProjectedHistoryError(f"{path} is missing columns: {sorted(missing)}")
    return [
        row
        for batch in pq.ParquetFile(path).iter_batches(columns=list(columns), batch_size=4096)
        for row in batch.to_pylist()
    ]


def _write_edges(path: Path, rows: list[dict[str, Any]]) -> None:
    """Persist empty G evidence as a typed table, never as a missing artifact."""

    pq.write_table(
        pa.Table.from_pylist(rows, schema=EDGE_TABLE_SCHEMA),
        path,
        compression="zstd",
    )


def _base_timestamp(repo: Path, revision: str) -> str:
    value = _git(repo, "show", "-s", "--format=%cI", revision).strip()
    _timestamp(value)
    return value


def _merge_count(repo: Path, revision: str) -> int:
    base = _canonical_commit(repo, revision)
    merges = set(_git(repo, "rev-list", "--merges", base).splitlines())
    merges.discard(base)
    return len(merges)


def _cache_repository_path(cache_root: Path, repository_id: str) -> Path:
    if repository_id.count("/") != 1:
        raise ProjectedHistoryError(f"invalid repository ID: {repository_id!r}")
    owner, name = repository_id.split("/", 1)
    return cache_root / "repos" / f"{owner}__{name}.git"


def _episode_g_coverage(
    episodes: list[dict[str, Any]],
    task_resources: dict[str, set[str]],
    edge_pairs: dict[str, set[tuple[str, str]]],
) -> list[dict[str, Any]]:
    rows = []
    for episode in episodes:
        resources = set().union(*(task_resources[task] for task in episode["task_ids"]))
        present = sum(left in resources and right in resources for left, right in edge_pairs[episode["repository_id"]])
        rows.append(
            {
                "episode_id": episode["episode_id"],
                "workload_id": episode["workload_id"],
                "repository_id": episode["repository_id"],
                "partition": episode["partition"],
                "N": episode["N"],
                "independent_g_edges": present,
                "compiler_g_edge_gate": "PASS" if present > 0 else "DECLARED_CONTROL",
            }
        )
    return rows


def build_candidate_g(
    config_path: str | Path,
    *,
    candidate_manifest_path: str | Path | None = None,
    cache_root: str | Path | None = None,
) -> dict[str, Any]:
    config_path = Path(config_path)
    config = json.loads(config_path.read_text(encoding="utf-8-sig"))
    candidate_root = Path(config["output_root"])
    output = Path(config["g_output_root"])
    if output.exists():
        raise FileExistsError(f"refusing to overwrite candidate G output: {output}")
    decision_path = Path(config["decision_record"])
    decision = json.loads(decision_path.read_text(encoding="utf-8-sig"))
    policy = decision["interaction_graph_v1"]
    if decision.get("status") != "FROZEN":
        raise ProjectedHistoryError("decision record must be FROZEN")
    if policy.get("status") != "FROZEN":
        raise ProjectedHistoryError("interaction policy must be FROZEN")
    required_policy = {
        "name": "cochange_jaccard",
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
    }
    if any(policy.get(key) != value for key, value in required_policy.items()):
        raise ProjectedHistoryError("decision record does not match projected G v1 contract")
    required_contract = {
        "candidate_graph_timing": "PRE_PILOT_EXACT_MAXIMUM_COHORT",
        "post_gate_graph_operation": "SLICE_ONLY_NO_EXTRACTION",
        "git_history_view": "RAW_ANCESTRY",
        "git_replace_policy": "IGNORE_REPLACE_REFS",
        "git_invocation_requirement": "NO_REPLACE_OBJECTS_FOR_ALL_SCIENTIFIC_READS",
        "history_window_policy": "CLAMP_TO_OBSERVABLE_RAW_ANCESTRY",
    }
    if any(decision.get(key) != value for key, value in required_contract.items()):
        raise ProjectedHistoryError("decision record lacks the frozen Candidate-G40 contract")
    if candidate_manifest_path is None or cache_root is None:
        raise ProjectedHistoryError(
            "pre-pilot Candidate-G40 build requires --candidate-manifest and --cache-root"
        )
    resolved_manifest_path = Path(candidate_manifest_path)
    selected_rows = load_candidate_g40_manifest(resolved_manifest_path, decision)
    selected_ids = {str(row["repository_id"]) for row in selected_rows}
    resolved_cache_root = Path(cache_root)
    split = _read_rows(
        candidate_root / "repository_split.parquet",
        [
            "repository_id",
            "base_commit_full",
            "repository_local_path",
            "partition",
            "reserve_rank",
        ],
    )
    split_by_repository = {str(row["repository_id"]): row for row in split}
    active = []
    for selected in selected_rows:
        repository = str(selected["repository_id"])
        split_row = split_by_repository.get(repository)
        if split_row is None or (
            split_row["partition"] != selected["source_partition"]
            or str(split_row["base_commit_full"]) != selected["base_commit_full"]
        ):
            raise ProjectedHistoryError("Candidate-G40 manifest differs from frozen split")
        active.append({**split_row, "candidate_rank": selected["candidate_rank"]})
    if len(active) != int(decision["repository_protocol"]["maximum_confirmatory_repositories"]):
        raise ProjectedHistoryError("Candidate-G40 cohort is incomplete")
    projection = _read_rows(
        candidate_root / "resource_projection.parquet",
        ["repository_id", "base_commit_full", "resource"],
    )
    projection = [
        row for row in projection if str(row["repository_id"]) in selected_ids
    ]
    selected_tasks = _read_rows(
        candidate_root / "selected_tasks.parquet",
        ["instance_id", "repository_id", "target_files"],
    )
    selected_tasks = [
        row for row in selected_tasks if str(row["repository_id"]) in selected_ids
    ]
    episodes = _read_rows(
        candidate_root / "episodes_all_candidate.parquet",
        ["episode_id", "workload_id", "repository_id", "partition", "task_ids", "N"],
    )
    episodes = [
        row for row in episodes if str(row["repository_id"]) in selected_ids
    ]
    resources_by_repo: dict[str, set[str]] = defaultdict(set)
    for row in projection:
        resources_by_repo[row["repository_id"]].add(row["resource"])
    task_resources = {
        row["instance_id"]: set(row["target_files"] or []) for row in selected_tasks
    }

    output.mkdir(parents=True)
    membership_path = output / "confirmatory_40_manifest.json"
    membership_path.write_text(
        json.dumps(
            {
                "schema": "pact.confirmatory-g40-manifest/v1",
                "status": CANDIDATE_STATUS,
                "decision_semantic_sha256": decision_semantic_sha256(decision),
                "repositories": selected_rows,
            },
            indent=2,
            sort_keys=True,
            ensure_ascii=False,
        )
        + "\n",
        encoding="utf-8",
        newline="\n",
    )
    all_edges: list[dict[str, Any]] = []
    all_sensitivity_24m_edges: list[dict[str, Any]] = []
    all_sensitivity_include_large_edges: list[dict[str, Any]] = []
    repository_reports = []
    repository_payloads: dict[str, list[dict[str, Any]]] = defaultdict(list)
    edge_pairs: dict[str, set[tuple[str, str]]] = defaultdict(set)
    sensitivity_24m_edge_pairs: dict[str, set[tuple[str, str]]] = defaultdict(set)
    sensitivity_include_large_edge_pairs: dict[str, set[tuple[str, str]]] = defaultdict(set)
    for row in sorted(active, key=lambda value: value["repository_id"]):
        repository = row["repository_id"]
        revision = row["base_commit_full"]
        repo_path = _cache_repository_path(resolved_cache_root, repository)
        if not repo_path.is_dir():
            raise ProjectedHistoryError(f"repository cache is missing: {repo_path}")
        cutoff = _base_timestamp(repo_path, revision)
        ancestry = raw_ancestry_metadata(
            repo_path,
            revision,
            lookback_days=int(policy["lookback_days"]),
        )
        sensitivity_window = history_window_metadata(
            ancestry["base_commit_committer_time"],
            ancestry["observable_history_start"],
            lookback_days=int(policy["sensitivity_lookback_days"]),
        )
        commits = list(
            stream_ordinary_ancestors(
                repo_path,
                revision,
                resources_by_repo[repository],
                rename_similarity_percent=int(policy["rename_similarity_percent"]),
                minimum_timestamp=sensitivity_window["effective_start"],
            )
        )
        edges, diagnostics = aggregate_projected_history(
            commits,
            resources_by_repo[repository],
            cutoff_timestamp=cutoff,
            lookback_days=int(policy["lookback_days"]),
            max_changed_files=int(policy["large_commit_max_files"]),
        )
        sensitivity_24m, sensitivity_24m_diagnostics = aggregate_projected_history(
            commits,
            resources_by_repo[repository],
            cutoff_timestamp=cutoff,
            lookback_days=int(policy["sensitivity_lookback_days"]),
            max_changed_files=int(policy["large_commit_max_files"]),
        )
        sensitivity_include_large, sensitivity_include_large_diagnostics = (
            aggregate_projected_history(
                commits,
                resources_by_repo[repository],
                cutoff_timestamp=cutoff,
                lookback_days=int(policy["lookback_days"]),
                max_changed_files=None,
            )
        )
        for edge in edges:
            edge["repository_id"] = repository
            edge["base_commit_full"] = revision
            edge["evidence_type"] = "COCHANGE"
            edge_pairs[repository].add((edge["file_a"], edge["file_b"]))
        for variant_name, variant_edges, sink in (
            ("lookback_24m", sensitivity_24m, all_sensitivity_24m_edges),
            (
                "include_large_commits",
                sensitivity_include_large,
                all_sensitivity_include_large_edges,
            ),
        ):
            for edge in variant_edges:
                edge["repository_id"] = repository
                edge["base_commit_full"] = revision
                edge["evidence_type"] = "COCHANGE"
                edge["sensitivity_variant"] = variant_name
                pair = (edge["file_a"], edge["file_b"])
                if variant_name == "lookback_24m":
                    sensitivity_24m_edge_pairs[repository].add(pair)
                else:
                    sensitivity_include_large_edge_pairs[repository].add(pair)
            sink.extend(variant_edges)
        all_edges.extend(edges)
        merge_count = _merge_count(repo_path, revision)
        repository_reports.append(
            {
                "repository_id": repository,
                "partition": row["partition"],
                "candidate_rank": row["candidate_rank"],
                "base_commit_full": revision,
                "projected_resource_count": len(resources_by_repo[repository]),
                "raw_ancestry": ancestry,
                "sensitivity_730d_window": sensitivity_window,
                "projected_history_effective_start": sensitivity_window["effective_start"],
                "merge_commits_excluded_primary": merge_count,
                "sensitivity_24m_edges": len(sensitivity_24m),
                "sensitivity_24m_projected_commits": sensitivity_24m_diagnostics[
                    "ordinary_commits_with_projected_resources"
                ],
                "sensitivity_include_large_edges": len(sensitivity_include_large),
                "sensitivity_include_large_projected_commits": (
                    sensitivity_include_large_diagnostics[
                        "ordinary_commits_with_projected_resources"
                    ]
                ),
                **diagnostics,
            }
        )
        for variant, variant_edges, evidence_name, window in (
            ("primary", edges, "projected_cochange_edges.parquet", ancestry),
            (
                "sensitivity_730d",
                sensitivity_24m,
                "projected_cochange_edges_sensitivity_24m.parquet",
                {**ancestry, **sensitivity_window},
            ),
            (
                "sensitivity_include_large",
                sensitivity_include_large,
                "projected_cochange_edges_sensitivity_include_large.parquet",
                ancestry,
            ),
        ):
            repository_payloads[variant].append(
                {
                    "repository_id": repository,
                    "revision": revision,
                    "candidate_rank": row["candidate_rank"],
                    "default_collision": 1.0,
                    "collision": {},
                    "windows_disjoint": True,
                    "raw_ancestry": window,
                    "edges": [
                        {
                            "left": edge["file_a"],
                            "right": edge["file_b"],
                            "weight": edge["cochange_jaccard"],
                            "evidence_types": ["COCHANGE"],
                            "evidence_refs": [
                                f"{evidence_name}:{repository}:{edge['file_a']}|{edge['file_b']}"
                            ],
                            "evidence_timestamp": edge["latest_evidence_timestamp"],
                            "cutoff_timestamp": edge["cutoff_timestamp"],
                            "future_leakage": False,
                        }
                        for edge in variant_edges
                    ],
                }
            )

    _write_edges(output / "projected_cochange_edges.parquet", all_edges)
    for path, rows in (
        (
            output / "projected_cochange_edges_sensitivity_24m.parquet",
            all_sensitivity_24m_edges,
        ),
        (
            output / "projected_cochange_edges_sensitivity_include_large.parquet",
            all_sensitivity_include_large_edges,
        ),
    ):
        _write_edges(path, rows)
    pq.write_table(
        pa.Table.from_pylist(repository_reports),
        output / "repository_extraction_report.parquet",
        compression="zstd",
    )
    coverage = _episode_g_coverage(episodes, task_resources, edge_pairs)
    pq.write_table(
        pa.Table.from_pylist(coverage),
        output / "episode_g_coverage.parquet",
        compression="zstd",
    )
    sensitivity_24m_coverage = _episode_g_coverage(
        episodes, task_resources, sensitivity_24m_edge_pairs
    )
    sensitivity_include_large_coverage = _episode_g_coverage(
        episodes, task_resources, sensitivity_include_large_edge_pairs
    )
    pq.write_table(
        pa.Table.from_pylist(sensitivity_24m_coverage),
        output / "episode_g_coverage_sensitivity_24m.parquet",
        compression="zstd",
    )
    pq.write_table(
        pa.Table.from_pylist(sensitivity_include_large_coverage),
        output / "episode_g_coverage_sensitivity_include_large.parquet",
        compression="zstd",
    )
    variants = (
        (
            "primary",
            output / "interaction_weights_primary.json",
            output / "projected_cochange_edges.parquet",
            int(policy["lookback_days"]),
            int(policy["large_commit_max_files"]),
        ),
        (
            "sensitivity_730d",
            output / "interaction_weights_sensitivity_730d.json",
            output / "projected_cochange_edges_sensitivity_24m.parquet",
            int(policy["sensitivity_lookback_days"]),
            int(policy["large_commit_max_files"]),
        ),
        (
            "sensitivity_include_large",
            output / "interaction_weights_sensitivity_include_large.json",
            output / "projected_cochange_edges_sensitivity_include_large.parquet",
            int(policy["lookback_days"]),
            None,
        ),
    )
    for variant, interaction_path, evidence_path, lookback_days, max_changed_files in variants:
        interaction = {
            "schema": INTERACTION_SCHEMA,
            "status": "CANDIDATE",
            "variant": variant,
            "weight_policy": {
                "name": policy["name"],
                "version": int(policy["version"]),
                "normalization": policy["normalization"],
                "truncation": policy["truncation"] if max_changed_files is not None else "include_all_commits",
                "lookback_days": lookback_days,
                "large_commit_max_files": max_changed_files,
                "rename_similarity_percent": int(policy["rename_similarity_percent"]),
                "collision_policy": policy["collision_policy"],
                "independent_of_h": True,
                "zero_independent_edge_policy": policy["zero_independent_edge_policy"],
            },
            "source_artifacts": [
                {"path": evidence_path.name, "sha256": _sha256(evidence_path)}
            ],
            "repositories": repository_payloads[variant],
        }
        interaction_path.write_text(
            json.dumps(
                interaction,
                indent=2,
                sort_keys=True,
                ensure_ascii=False,
                allow_nan=False,
            )
            + "\n",
            encoding="utf-8",
            newline="\n",
        )
    controls = [row for row in coverage if row["compiler_g_edge_gate"] == "DECLARED_CONTROL"]
    sensitivity_24m_controls = [
        row
        for row in sensitivity_24m_coverage
        if row["compiler_g_edge_gate"] == "DECLARED_CONTROL"
    ]
    sensitivity_include_large_controls = [
        row
        for row in sensitivity_include_large_coverage
        if row["compiler_g_edge_gate"] == "DECLARED_CONTROL"
    ]
    report = {
        "schema": REPORT_SCHEMA,
        "status": CANDIDATE_STATUS,
        "promotion_allowed": False,
        "repositories": len(active),
        "selected_cohort_partitions": dict(
            sorted(Counter(row["partition"] for row in active).items())
        ),
        "projected_resources": sum(len(value) for value in resources_by_repo.values()),
        "cochange_edges": len(all_edges),
        "sensitivity_24m_cochange_edges": len(all_sensitivity_24m_edges),
        "sensitivity_24m_episode_rows_with_independent_g_edge": len(episodes)
        - len(sensitivity_24m_controls),
        "sensitivity_24m_declared_control_workloads": len(
            {row["workload_id"] for row in sensitivity_24m_controls}
        ),
        "sensitivity_include_large_cochange_edges": len(
            all_sensitivity_include_large_edges
        ),
        "sensitivity_include_large_episode_rows_with_independent_g_edge": len(
            episodes
        )
        - len(sensitivity_include_large_controls),
        "sensitivity_include_large_declared_control_workloads": len(
            {row["workload_id"] for row in sensitivity_include_large_controls}
        ),
        "episode_rows": len(episodes),
        "episode_rows_with_independent_g_edge": len(coverage) - len(controls),
        "declared_control_episode_rows": len(controls),
        "declared_control_workloads": len({row["workload_id"] for row in controls}),
        "ordinary_commits_scanned": sum(row["ordinary_commits_scanned"] for row in repository_reports),
        "merge_commits_excluded_primary": sum(row["merge_commits_excluded_primary"] for row in repository_reports),
        "large_commits_over_100_files_seen": sum(row["large_commits_over_100_files_seen"] for row in repository_reports),
        "large_commits_over_100_files_excluded": sum(row["commits_excluded_as_large"] for row in repository_reports),
        "renamed_paths_followed": sum(row["renamed_paths_followed"] for row in repository_reports),
        "primary_lookback_days": int(policy["lookback_days"]),
        "sensitivity_lookback_days": int(policy["sensitivity_lookback_days"]),
        "decision_record": {
            "path": str(decision_path),
            "sha256": _sha256(decision_path),
            "semantic_sha256": decision_semantic_sha256(decision),
        },
        "candidate_g40_manifest": {
            "path": str(resolved_manifest_path),
            "sha256": _sha256(resolved_manifest_path),
        },
        "inputs": {
            name: _sha256(candidate_root / name)
            for name in (
                "repository_split.parquet",
                "resource_projection.parquet",
                "selected_tasks.parquet",
                "episodes_all_candidate.parquet",
                "confirmatory_40_manifest.json",
            )
        },
        "outputs": {
            path.name: _sha256(path)
            for path in sorted(output.iterdir())
            if path.is_file()
        },
    }
    report_path = output / "projected_g_report.json"
    report_path.write_text(
        json.dumps(report, indent=2, sort_keys=True, ensure_ascii=False, allow_nan=False) + "\n",
        encoding="utf-8",
    )
    return report


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", default="artifact/configs/confirmatory_data_v1.json")
    parser.add_argument("--candidate-manifest", required=True)
    parser.add_argument("--cache-root", required=True)
    args = parser.parse_args(argv)
    print(
        json.dumps(
            build_candidate_g(
                args.config,
                candidate_manifest_path=args.candidate_manifest,
                cache_root=args.cache_root,
            ),
            indent=2,
            sort_keys=True,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
