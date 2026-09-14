"""Repository-scoped Git replay with bounded worktrees and exact evidence."""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import time
from collections import Counter, defaultdict
from contextlib import nullcontext
from dataclasses import dataclass
from dataclasses import replace
from pathlib import Path
from typing import Iterable

from .hunks import parse_conflict_hunks
from .hydration import ensure_required_blob, read_blob
from .runtime import repository_uid as runtime_repository_uid
from .runtime import cleanup_orphan_worktrees
from .runtime import resolve_runtime_repository, worktree_path
from .streaming import BuilderConflictBlock, BuilderMerge, StreamingBuilderAdapter


@dataclass(frozen=True)
class MergeRef:
    commit: str
    parents: tuple[str, str]
    branch_ref: str = ""
    refs: tuple[str, ...] = ()


@dataclass(frozen=True)
class ReplayConfig:
    worktree_root: Path
    max_merges: int = 50
    command_timeout_seconds: int = 300
    max_blob_bytes: int = 64 * 1024 * 1024
    allow_unfiltered_fallback: bool = False
    fetch_pr_refs: bool = False
    git_user_name: str = "PACT Merge Replay"
    git_user_email: str = "pact-merge-replay@example.invalid"
    git_root: Path | None = None
    expected_snapshot_identity: str | None = None
    repository_uid: str | None = None
    run_id: str = "replay"

    def __post_init__(self) -> None:
        object.__setattr__(self, "worktree_root", Path(self.worktree_root).expanduser().resolve())
        if self.git_root is not None:
            object.__setattr__(self, "git_root", Path(self.git_root).expanduser().resolve())
        if self.max_merges <= 0:
            raise ValueError("max_merges must be positive")
        if self.command_timeout_seconds <= 0 or self.max_blob_bytes <= 0:
            raise ValueError("replay limits must be positive")


class ReplayCommandError(RuntimeError):
    pass


def _run_git(
    repo: Path,
    args: list[str],
    timeout: int,
    *,
    env: dict[str, str] | None = None,
) -> tuple[int, str, float]:
    started = time.monotonic()
    try:
        completed = subprocess.run(
            ["git", *args],
            cwd=repo,
            text=True,
            encoding="utf-8",
            errors="replace",
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            timeout=timeout,
            check=False,
            env=env,
        )
    except subprocess.TimeoutExpired as exc:
        output = str(exc.stdout or "")[-20_000:]
        return 124, output, time.monotonic() - started
    return completed.returncode, completed.stdout[-20_000:], time.monotonic() - started


def _slot(resource_slots, name: str):
    return resource_slots.held(name) if resource_slots is not None else nullcontext()


def discover_merges(repo: Path, *, max_merges: int) -> list[MergeRef]:
    if max_merges <= 0:
        raise ValueError("max_merges must be positive")
    code, output, _ = _run_git(repo, ["rev-list", "--all", "--merges", "--parents"], 300)
    if code != 0:
        raise ReplayCommandError(f"merge discovery failed: {output[-1_000:]}")
    merge_commits = []
    for line in output.splitlines():
        fields = line.split()
        if len(fields) == 3:
            merge_commits.append((fields[0], fields[1], fields[2]))
    merges = []
    for commit, parent_1, parent_2 in sorted(merge_commits)[:max_merges]:
            code, ref_output, _ = _run_git(
                repo,
                [
                    "for-each-ref",
                    "--contains",
                    commit,
                    "--format=%(refname)",
                    "refs/heads",
                    "refs/remotes",
                    "refs/pull",
                ],
                300,
            )
            refs = tuple(sorted(set(ref_output.splitlines()))) if code == 0 else ()
            branch_ref = _preferred_branch_ref(refs)
            merges.append(MergeRef(commit, (parent_1, parent_2), branch_ref, refs))
    return merges


def _preferred_branch_ref(refs: tuple[str, ...]) -> str:
    """Prefer a PR head ref, then local branch, then another remote ref."""
    priority = ("refs/remotes/origin/pull/", "refs/pull/", "refs/heads/", "refs/remotes/")
    for prefix in priority:
        matches = [ref for ref in refs if ref.startswith(prefix)]
        if matches:
            return sorted(matches)[0]
    return ""


def fetch_historical_pr_refs(repo: Path, *, timeout_seconds: int, resource_slots=None) -> dict:
    """Fetch PR head refs explicitly and return auditable command evidence."""
    with _slot(resource_slots, "git_network"):
        code, output, duration = _run_git(
            repo,
            ["fetch", "--no-tags", "origin", "+refs/pull/*/head:refs/remotes/origin/pull/*"],
            timeout_seconds,
        )
    return {
        "requested": True,
        "returncode": code,
        "duration_seconds": duration,
        "detail": output[-2_000:],
        "refspec": "+refs/pull/*/head:refs/remotes/origin/pull/*",
    }


def _commit_timestamp(repo: Path, commit: str, timeout_seconds: int) -> str | None:
    code, output, _ = _run_git(repo, ["show", "-s", "--format=%cI", commit], timeout_seconds)
    value = output.strip()
    return value if code == 0 and value else None


def ensure_replay_objects(
    repo: Path,
    merge: MergeRef,
    *,
    timeout_seconds: int,
    allow_unfiltered_fallback: bool = False,
    resource_slots=None,
) -> dict:
    """Verify commit/tree objects without triggering implicit lazy fetches."""
    no_lazy_env = {**os.environ, "GIT_NO_LAZY_FETCH": "1"}
    required = [merge.commit, *merge.parents]
    missing_before = []
    fetches = []
    for sha in required:
        for object_kind in ("commit", "tree"):
            if _run_git(repo, ["cat-file", "-e", f"{sha}^{{{object_kind}}}"], timeout_seconds, env=no_lazy_env)[0] != 0:
                missing_before.append(f"{sha}:{object_kind}")
        if any(item.startswith(f"{sha}:") for item in missing_before):
            with _slot(resource_slots, "git_network"):
                code, output, duration = _run_git(
                    repo,
                    ["fetch", "--no-tags", "origin", sha],
                    timeout_seconds,
                )
            fetches.append({"object": sha, "returncode": code, "duration_seconds": duration, "detail": output[-1_000:]})
    missing_blobs_before = []
    for parent in merge.parents:
        code, output, _ = _run_git(
            repo,
            ["rev-list", "--objects", "--missing=print", parent],
            timeout_seconds,
            env=no_lazy_env,
        )
        if code == 0:
            missing_blobs_before.extend(
                line[1:].strip() for line in output.splitlines() if line.startswith("?")
            )
    full_fetch = None
    if missing_blobs_before and allow_unfiltered_fallback:
        with _slot(resource_slots, "git_network"):
            code, output, duration = _run_git(
                repo,
                ["fetch", "--no-tags", "--no-filter", "origin", *merge.parents],
                timeout_seconds,
            )
        full_fetch = {"returncode": code, "duration_seconds": duration, "detail": output[-1_000:]}

    missing_after = []
    for sha in required:
        for object_kind in ("commit", "tree"):
            if _run_git(repo, ["cat-file", "-e", f"{sha}^{{{object_kind}}}"], timeout_seconds, env=no_lazy_env)[0] != 0:
                missing_after.append(f"{sha}:{object_kind}")
    missing_blobs_after = []
    for parent in merge.parents:
        code, output, _ = _run_git(
            repo,
            ["rev-list", "--objects", "--missing=print", parent],
            timeout_seconds,
            env=no_lazy_env,
        )
        if code == 0:
            missing_blobs_after.extend(
                line[1:].strip() for line in output.splitlines() if line.startswith("?")
            )
    return {
        "verified": not missing_after and not missing_blobs_after,
        "required_objects": required,
        "missing_before": missing_before,
        "missing_after": missing_after,
        "missing_blobs_before": sorted(set(missing_blobs_before)),
        "missing_blobs_after": sorted(set(missing_blobs_after)),
        "fetches": fetches,
        "full_fetch": full_fetch,
    }


def _marker_blocks(text: str) -> list[str]:
    lines = text.splitlines(keepends=True)
    blocks: list[str] = []
    index = 0
    while index < len(lines):
        if not lines[index].startswith("<<<<<<<"):
            index += 1
            continue
        start = index
        separator = -1
        end = -1
        cursor = index + 1
        while cursor < len(lines) and separator < 0:
            if lines[cursor].startswith("======="):
                separator = cursor
            cursor += 1
        while cursor < len(lines) and end < 0:
            if lines[cursor].startswith(">>>>>>>"):
                end = cursor
            cursor += 1
        if separator < 0 or end < 0:
            break
        blocks.append("".join(lines[start : end + 1]))
        index = end + 1
    return blocks


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _worktree_is_registered(repo: Path, worktree: Path, timeout: int) -> bool:
    code, output, _ = _run_git(repo, ["worktree", "list", "--porcelain"], timeout)
    if code != 0:
        return False
    return any(
        line.startswith("worktree ") and Path(line[9:]).resolve() == worktree.resolve()
        for line in output.splitlines()
    )


def _replay_merge(
    repo: Path,
    repository: str,
    language: str,
    merge_index: int,
    merge: MergeRef,
    config: ReplayConfig,
    resource_slots=None,
) -> dict:
    uid = config.repository_uid or runtime_repository_uid(repository)
    worktree = worktree_path(config.worktree_root, uid, merge_index, merge.commit)
    result = {
        "repository": repository,
        "merge_commit": merge.commit,
        "parent_1": merge.parents[0],
        "parent_2": merge.parents[1],
        "branch_ref": merge.branch_ref,
        "branch_refs": list(merge.refs),
        "cutoff_commit": merge.parents[0],
        "cutoff_timestamp": _commit_timestamp(repo, merge.parents[0], config.command_timeout_seconds),
        "resolution_commit": merge.commit,
        "merge_exit_code": None,
        "replay_verified": False,
        "replay_verification_scope": "NOT_VERIFIED",
        "merge_index": merge_index,
        "merge_status": "WORKTREE_FAILED",
        "conflict_files": 0,
        "blocks": [],
        "hunks": [],
        "file_events": [],
    }
    worktree.parent.mkdir(parents=True, exist_ok=True)
    try:
        object_evidence = ensure_replay_objects(
            repo,
            merge,
            timeout_seconds=config.command_timeout_seconds,
            allow_unfiltered_fallback=config.allow_unfiltered_fallback,
            resource_slots=resource_slots,
        )
        result["git_object_evidence"] = object_evidence
        if not object_evidence["verified"]:
            result["merge_status"] = "MISSING_GIT_OBJECT"
            result["failure_class"] = "MISSING_GIT_OBJECT"
            return result
        with _slot(resource_slots, "heavy_filesystem"):
            code, output, duration = _run_git(
                repo,
                ["worktree", "add", "--detach", str(worktree), merge.parents[0]],
                config.command_timeout_seconds,
            )
        result["worktree_add_seconds"] = duration
        if code != 0 or not _worktree_is_registered(repo, worktree, config.command_timeout_seconds):
            result["failure_class"] = "WORKTREE_FAILED"
            result["detail"] = output[-1_000:]
            return result

        merge_code, merge_output, merge_duration = _run_git(
            worktree,
            ["merge", "--no-commit", "--no-ff", "--no-verify", merge.parents[1]],
            config.command_timeout_seconds,
            env={
                **os.environ,
                "GIT_AUTHOR_NAME": config.git_user_name,
                "GIT_AUTHOR_EMAIL": config.git_user_email,
                "GIT_COMMITTER_NAME": config.git_user_name,
                "GIT_COMMITTER_EMAIL": config.git_user_email,
            },
        )
        result["merge_duration_seconds"] = merge_duration
        result["merge_exit_code"] = merge_code
        files_code, files_output, _ = _run_git(
            worktree,
            ["diff", "--name-only", "--diff-filter=U"],
            config.command_timeout_seconds,
        )
        files = sorted(line.strip() for line in files_output.splitlines() if line.strip()) if files_code == 0 else []
        result["conflict_files"] = len(files)
        if not files:
            result["merge_status"] = "CLEAN" if merge_code == 0 else "REPLAY_FAILED"
            result["failure_class"] = None if merge_code == 0 else "REPLAY_FAILED"
            result["detail"] = merge_output[-1_000:]
            return result

        for file_index, file_name in enumerate(files):
            file_path = worktree / file_name
            event = {"conflicted_file": file_name, "file_index": file_index}
            if not file_path.is_file():
                event["failure_class"] = "REPRODUCED_CONFLICT_FILE_MISSING"
                result["file_events"].append(event)
                continue
            conflict_content = file_path.read_text(encoding="utf-8", errors="replace")
            hydrated = ensure_required_blob(
                repo,
                merge.commit,
                file_name,
                allow_unfiltered_fallback=config.allow_unfiltered_fallback,
                max_bytes=config.max_blob_bytes,
                resource_slots=resource_slots,
            )
            event["hydration"] = hydrated.__dict__
            if not hydrated.retrieved:
                event["failure_class"] = "HYDRATION_FAILED"
                result["file_events"].append(event)
                continue
            try:
                resolved_content = read_blob(repo, hydrated.oid or "", max_bytes=config.max_blob_bytes).decode(
                    "utf-8", "replace"
                )
            except RuntimeError as exc:
                event["failure_class"] = "RESOLUTION_EXTRACTION_FAILED"
                event["detail"] = str(exc)
                result["file_events"].append(event)
                continue
            markers = _marker_blocks(conflict_content)
            if not markers:
                event["failure_class"] = "NO_VALID_CONFLICT_MARKERS"
                result["file_events"].append(event)
                continue
            parsed_hunks = parse_conflict_hunks(
                conflict_content,
                repository=repository,
                merge_commit=merge.commit,
                conflicted_file=file_name,
                resolved_content=resolved_content,
            )
            for block_index, (block_content, hunk) in enumerate(zip(markers, parsed_hunks)):
                common = {
                    "repository": repository,
                    "language": language,
                    "merge_commit": merge.commit,
                    "parent_1": merge.parents[0],
                    "parent_2": merge.parents[1],
                    "branch_ref": merge.branch_ref,
                    "branch_refs": list(merge.refs),
                    "cutoff_commit": result["cutoff_commit"],
                    "cutoff_timestamp": result["cutoff_timestamp"],
                    "resolution_commit": merge.commit,
                    "merge_exit_code": merge_code,
                    "replay_verified": bool(merge_code != 0 and hunk["raw_conflict_content"] == block_content),
                    "replay_verification_scope": "CANDIDATE_REPRODUCTION",
                    "provenance_verified": False,
                    "mapping_status": "NO_OFFICIAL_MATCH",
                    "conflicted_file": file_name,
                    "file_index": file_index,
                    "block_index": block_index,
                }
                result["blocks"].append(
                    {
                        **common,
                        "candidate_key": hunk["candidate_key"],
                        "conflict_content": block_content,
                        "resolved_content": resolved_content,
                        "conflict_sha256": _sha(block_content),
                        "resolved_sha256": _sha(resolved_content),
                        "replay_status": "REPLAYED",
                    }
                )
                result["hunks"].append({**hunk, **common})
            event["markers"] = len(markers)
            event["failure_class"] = "BLOCKS_EXTRACTED"
            result["file_events"].append(event)
        result["merge_status"] = "CONFLICT" if result["blocks"] else "REPLAY_PARTIAL"
        result["failure_class"] = None if result["blocks"] else "REPLAY_PARTIAL"
        result["replay_verified"] = bool(result["blocks"] and result["merge_exit_code"] != 0)
        if result["replay_verified"]:
            result["replay_verification_scope"] = "CANDIDATE_REPRODUCTION"
        return result
    finally:
        if worktree.exists() or _worktree_is_registered(repo, worktree, config.command_timeout_seconds):
            _run_git(worktree, ["merge", "--abort"], config.command_timeout_seconds)
            with _slot(resource_slots, "heavy_filesystem"):
                _run_git(repo, ["worktree", "remove", "--force", str(worktree)], config.command_timeout_seconds)
                if worktree.exists():
                    shutil.rmtree(worktree, ignore_errors=True)


def _builder_records(merges: Iterable[MergeRef], blocks: Iterable[dict]) -> list[dict]:
    merge_rows = [
        BuilderMerge("", merge.commit, merge.parents[0], merge.parents[1], merge.branch_ref)
        for merge in merges
    ]
    block_rows = [
        BuilderConflictBlock(
            block["repository"],
            block["merge_commit"],
            block["parent_1"],
            block["parent_2"],
            block["conflicted_file"],
            block["language"],
            block["conflict_content"],
            block["resolved_content"],
            block.get("cutoff_commit"),
            block.get("cutoff_timestamp"),
            block.get("branch_ref", ""),
            block.get("resolution_commit"),
            block.get("merge_exit_code"),
            block.get("replay_verified", False),
            block.get("candidate_key"),
        )
        for block in blocks
    ]
    # The adapter's merge key includes repository, so use the repository from
    # the first block for the synthetic merge rows below.
    repositories = {block.repository for block in block_rows}
    if len(repositories) != 1:
        return []
    repository = next(iter(repositories), "")
    merge_rows = [
        BuilderMerge(repository, merge.commit, merge.parents[0], merge.parents[1], merge.branch_ref)
        for merge in merges
    ]
    return StreamingBuilderAdapter().process_repository(merge_rows, block_rows)


def annotate_official_matches(records: Iterable[dict], official_rows: Iterable[dict]) -> list[dict]:
    """Attach an official case only for a unique exact content fingerprint."""
    official_by_fingerprint: dict[str, list[dict]] = defaultdict(list)
    for row in official_rows:
        fingerprint = row.get("content_hash") or row.get("question_answer_fingerprint")
        if fingerprint:
            official_by_fingerprint[fingerprint].append(dict(row))
    generated = [dict(row) for row in records]
    generated_counts = Counter(row.get("question_answer_fingerprint") for row in generated)
    annotated = []
    for row in generated:
        fingerprint = row.get("question_answer_fingerprint")
        matches = official_by_fingerprint.get(fingerprint, [])
        output = {
            **row,
            "official_multiplicity": len(matches),
            "generated_multiplicity": generated_counts[fingerprint],
            "case_id": None,
            "mapping_status": "NO_OFFICIAL_MATCH",
        }
        if len(matches) == 1 and generated_counts[fingerprint] == 1:
            output["case_id"] = matches[0].get("case_id")
            output["mapping_status"] = "VERIFIED"
        elif matches:
            output["mapping_status"] = "AMBIGUOUS"
        annotated.append(output)
    return annotated


def _apply_official_matches(
    blocks: list[dict],
    hunks: list[dict],
    records: list[dict],
) -> tuple[list[dict], list[dict], list[dict]]:
    """Promote only uniquely verified candidates; retain all other evidence."""
    verified = {
        row.get("candidate_key"): row.get("case_id")
        for row in records
        if row.get("mapping_status") == "VERIFIED" and row.get("case_id")
    }

    def update(row: dict) -> dict:
        candidate_key = row.get("candidate_key")
        case_id = verified.get(candidate_key)
        base = {
            **row,
            "case_id": None,
            "mapping_status": "NO_OFFICIAL_MATCH",
            "provenance_verified": False,
        }
        if case_id is None:
            return base
        return {**base, "case_id": case_id, "provenance_verified": True, "mapping_status": "VERIFIED"}

    updated_blocks = [update(row) for row in blocks]
    updated_hunks = [update(row) for row in hunks]
    return updated_blocks, updated_hunks, [update(row) for row in records]


def promote_replay_result(result: dict, official_rows: Iterable[dict]) -> dict:
    """Promote an existing replay artifact without opening Git.

    This is intentionally a pure artifact operation.  It can also backfill
    candidate hunk rows from older block-only results, but it never reruns
    merge discovery or replay.
    """
    promoted = dict(result)
    blocks = [dict(row) for row in result.get("blocks", [])]
    hunks = [dict(row) for row in result.get("hunks", [])]
    if not hunks:
        for block in blocks:
            parsed = parse_conflict_hunks(
                block.get("conflict_content", ""),
                repository=block.get("repository", result.get("repository", "")),
                merge_commit=block.get("merge_commit", ""),
                conflicted_file=block.get("conflicted_file", ""),
                resolved_content=block.get("resolved_content", ""),
            )
            for hunk in parsed:
                if block.get("candidate_key"):
                    hunk["candidate_key"] = block["candidate_key"]
                hunk.update({
                    key: block[key]
                    for key in (
                        "repository", "language", "merge_commit", "parent_1", "parent_2",
                        "branch_ref", "branch_refs", "cutoff_commit", "cutoff_timestamp",
                        "resolution_commit", "merge_exit_code", "replay_verified",
                        "replay_verification_scope",
                    )
                    if key in block
                })
                hunks.append(hunk)

    records = [dict(row) for row in result.get("builder_records", [])]
    official_matches = annotate_official_matches(records, official_rows)
    blocks, hunks, records = _apply_official_matches(blocks, hunks, official_matches)
    promoted["blocks"] = blocks
    promoted["hunks"] = hunks
    promoted["hunk_count"] = len(hunks)
    promoted["builder_records"] = records
    promoted["official_matches"] = official_matches
    promoted["verified_case_count"] = sum(1 for row in records if row.get("mapping_status") == "VERIFIED")
    promoted["schema"] = "pact.mergebench-v2-git-replay/2"
    merges = []
    for merge in result.get("merges", []):
        updated_merge = dict(merge)
        commit = merge.get("merge_commit")
        updated_merge["blocks"] = [row for row in blocks if row.get("merge_commit") == commit]
        updated_merge["hunks"] = [row for row in hunks if row.get("merge_commit") == commit]
        merges.append(updated_merge)
    if merges:
        promoted["merges"] = merges
    return promoted


def replay_repository(
    repo: Path,
    *,
    repository: str,
    language: str,
    config: ReplayConfig,
    official_rows: Iterable[dict] | None = None,
    resource_slots=None,
) -> dict:
    with _slot(resource_slots, "heavy_filesystem"):
        runtime = resolve_runtime_repository(
            Path(repo),
            repository,
            git_root=config.git_root,
            required_snapshot=config.expected_snapshot_identity,
            timeout_seconds=config.command_timeout_seconds,
        )
    repo = runtime.path
    config = replace(config, repository_uid=runtime.repository_uid)
    reference_fetch = (
        fetch_historical_pr_refs(
            repo,
            timeout_seconds=config.command_timeout_seconds,
            resource_slots=resource_slots,
        )
        if config.fetch_pr_refs
        else {"requested": False}
    )
    merges = discover_merges(repo, max_merges=config.max_merges)
    expected_worktrees = [
        worktree_path(config.worktree_root, runtime.repository_uid, index, merge.commit)
        for index, merge in enumerate(merges)
    ]
    with _slot(resource_slots, "heavy_filesystem"):
        orphan_cleanup = cleanup_orphan_worktrees(
            repo,
            config.worktree_root,
            runtime.repository_uid,
            run_id=config.run_id,
            timeout_seconds=config.command_timeout_seconds,
            expected_paths=expected_worktrees,
        )
    merge_results = [
        _replay_merge(repo, repository, language, index, merge, config, resource_slots)
        for index, merge in enumerate(merges)
    ]
    namespace = config.worktree_root / runtime.repository_uid
    if namespace.is_dir() and not any(namespace.iterdir()):
        namespace.rmdir()
    blocks = [block for result in merge_results for block in result["blocks"]]
    hunks = [hunk for result in merge_results for hunk in result["hunks"]]
    replayed = sum(result["merge_status"] in {"CLEAN", "CONFLICT"} for result in merge_results)
    failures = sum(result["merge_status"] not in {"CLEAN", "CONFLICT"} for result in merge_results)
    status = "NO_MERGES_FOUND" if not merges else ("REPLAY_COMPLETE" if failures == 0 else "REPLAY_PARTIAL")
    builder_records = _builder_records(merges, blocks)
    if official_rows is not None:
        official_matches = annotate_official_matches(builder_records, official_rows)
    else:
        official_matches = [
            {**row, "official_multiplicity": 0, "generated_multiplicity": 1,
             "case_id": None, "mapping_status": "NO_OFFICIAL_MATCH"}
            for row in builder_records
        ]
    blocks, hunks, builder_records = _apply_official_matches(blocks, hunks, official_matches)
    for result in merge_results:
        result["blocks"] = [row for row in blocks if row["merge_commit"] == result["merge_commit"]]
        result["hunks"] = [row for row in hunks if row["merge_commit"] == result["merge_commit"]]
        result["verified_case_count"] = sum(1 for row in result["blocks"] if row.get("case_id"))
    return {
        "schema": "pact.mergebench-v2-git-replay/2",
        "repository": repository,
        "repository_uid": runtime.repository_uid,
        "canonical_repository_identity": runtime.canonical_identity,
        "language": language,
        "reference_fetch": reference_fetch,
        "status": status,
        "merges_inspected": len(merges),
        "merges_replayed": replayed,
        "merge_failures": failures,
        "conflict_blocks": len(blocks),
        "hunk_count": len(hunks),
        "merges": merge_results,
        "blocks": blocks,
        "hunks": hunks,
        "builder_records": builder_records,
        "official_matches": official_matches,
        "verified_case_count": sum(row["mapping_status"] == "VERIFIED" for row in official_matches),
        "runtime_metadata": {
            "repository_path": str(runtime.path),
            "source_repository_path": str(runtime.source_path),
            "git_root": str(config.git_root) if config.git_root is not None else None,
            "worktree_root": str(config.worktree_root),
            "snapshot_identity": runtime.snapshot_identity,
            "hydrated": runtime.hydrated,
            "resource_telemetry": resource_slots.telemetry() if resource_slots is not None else {},
            "orphan_cleanup": orphan_cleanup,
        },
    }


def write_replay_result(path: Path, result: dict) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    os.replace(temporary, path)
    return path
