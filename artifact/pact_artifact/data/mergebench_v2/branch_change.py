"""Offline branch-change footprint extraction from immutable Git caches.

The extractor deliberately operates on the two recorded parent commits and a
unique merge-base.  It never checks out a worktree, fetches objects, reads the
merge result, or edits the Git cache.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import subprocess
import threading
import time
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Mapping

from .runtime import canonical_remote_identity, repository_uid as runtime_repository_uid


POLICY_VERSION = "branch-change-v3/1"
EXTRACTOR_VERSION = "branch-change-v3/0.1.0"
OUTPUT_SCHEMA = "pact.mergebench-v3-branch-change/1"
FEATURE_SCHEMA = "pact.mergebench-v3-graph-feature-table/3"
FEATURE_NAME = "branch_change_file_jaccard"


@dataclass(frozen=True)
class ExtractionPolicy:
    """Pinned semantics for every repository and split."""

    version: str = POLICY_VERSION
    git_timeout_seconds: int = 120
    workers: int = 4
    path_encoding: str = "utf-8-surrogateescape"
    rename_detection: str = "disabled"
    diff_mode: str = "name-status-nul"
    lazy_fetch: str = "disabled"
    external_diff: str = "disabled"
    cutoff_definition: str = "recorded cutoff_commit (parent_1); inputs are parent_1,parent_2,unique_merge_base"

    def __post_init__(self) -> None:
        if self.git_timeout_seconds <= 0 or self.workers <= 0:
            raise ValueError("git_timeout_seconds and workers must be positive")

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)

    @property
    def policy_hash(self) -> str:
        return _sha256_bytes(_canonical_json(self.as_dict()).encode("utf-8"))


def _canonical_json(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str)


def _sha256_bytes(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def resource_id_for_path(repository_uid: str, path_bytes: bytes) -> str:
    """Stable resource identity; absolute cache paths never participate."""
    return "resource:" + _sha256_bytes(b"PACT_BRANCH_CHANGE_RESOURCE_V3\0" + repository_uid.encode("ascii") + b"\0" + path_bytes)


def _decode_path(path_bytes: bytes) -> str:
    return path_bytes.decode("utf-8", errors="surrogateescape")


def _path_record(repository_uid: str, path_bytes: bytes, change_type: str) -> dict[str, Any]:
    return {
        "resource_id": resource_id_for_path(repository_uid, path_bytes),
        "path": _decode_path(path_bytes),
        "path_bytes_base64": base64.b64encode(path_bytes).decode("ascii"),
        "change_type": change_type,
        "path_encoding": "utf-8-surrogateescape",
    }


def _git(repo: Path, args: list[str], timeout_seconds: int) -> tuple[int, bytes, bytes, float]:
    env = os.environ.copy()
    env.update({"GIT_NO_LAZY_FETCH": "1", "GIT_TERMINAL_PROMPT": "0", "GIT_OPTIONAL_LOCKS": "0"})
    started = time.monotonic()
    try:
        completed = subprocess.run(
            ["git", *args], cwd=repo, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            timeout=timeout_seconds, check=False,
        )
        return completed.returncode, completed.stdout, completed.stderr, time.monotonic() - started
    except subprocess.TimeoutExpired as exc:
        stdout = exc.stdout if isinstance(exc.stdout, bytes) else str(exc.stdout or "").encode()
        stderr = exc.stderr if isinstance(exc.stderr, bytes) else str(exc.stderr or "").encode()
        return 124, stdout, stderr, time.monotonic() - started
    except OSError as exc:
        return 127, b"", str(exc).encode("utf-8", errors="replace"), time.monotonic() - started


def _git_text(data: bytes) -> str:
    return data.decode("utf-8", errors="replace")


def _object_exists(repo: Path, sha: str, kind: str, timeout: int) -> bool:
    if not sha or any(char not in "0123456789abcdefABCDEF" for char in sha):
        return False
    code, _out, _err, _duration = _git(repo, ["cat-file", "-e", f"{sha}^{{{kind}}}"], timeout)
    return code == 0


def _tree_id(repo: Path, sha: str, timeout: int) -> str | None:
    code, out, _err, _duration = _git(repo, ["rev-parse", f"{sha}^{{tree}}"], timeout)
    value = _git_text(out).strip()
    return value if code == 0 and value else None


def _validate_runtime_repo(repo: Path, uid: str, repository: str, timeout: int) -> tuple[bool, str, dict[str, Any]]:
    evidence: dict[str, Any] = {"runtime_path": str(repo.resolve()), "repository_uid": uid}
    code, out, err, _duration = _git(repo, ["rev-parse", "--git-dir"], timeout)
    if code != 0:
        return False, "INVALID_GIT_REPOSITORY", {**evidence, "detail": _git_text(err or out)[-1000:]}
    code, out, err, _duration = _git(repo, ["config", "--get", "remote.origin.url"], timeout)
    remote = _git_text(out).strip() if code == 0 else ""
    if not remote:
        return False, "RUNTIME_REMOTE_IDENTITY_MISSING", evidence
    try:
        canonical = canonical_remote_identity(remote)
    except ValueError:
        return False, "RUNTIME_REMOTE_IDENTITY_INVALID", {**evidence, "remote": remote}
    actual_uid = runtime_repository_uid(repository, canonical)
    evidence.update({"remote_identity": canonical, "expected_repository_uid": uid, "actual_repository_uid": actual_uid})
    if actual_uid != uid:
        return False, "RUNTIME_REPOSITORY_IDENTITY_MISMATCH", evidence
    code, out, _err, _duration = _git(repo, ["rev-parse", "--is-shallow-repository"], timeout)
    if code != 0:
        return False, "SHALLOW_STATE_UNKNOWN", evidence
    shallow = _git_text(out).strip().lower()
    evidence["is_shallow_repository"] = shallow
    if shallow == "true":
        return False, "INCOMPLETE_HISTORY_SHALLOW_REPOSITORY", evidence
    if shallow != "false":
        return False, "SHALLOW_STATE_INVALID", evidence
    return True, "OK", evidence


def _parse_name_status_nul(payload: bytes) -> list[tuple[str, bytes]]:
    tokens = payload.split(b"\0")
    if tokens and tokens[-1] == b"":
        tokens.pop()
    if len(tokens) % 2:
        raise ValueError("malformed NUL-delimited name-status output")
    records: list[tuple[str, bytes]] = []
    for index in range(0, len(tokens), 2):
        status = tokens[index].decode("ascii", errors="strict")
        path = tokens[index + 1]
        if not status or status[0] in {"R", "C"}:
            raise ValueError(f"rename/copy status emitted despite disabled detection: {status!r}")
        records.append((status[0], path))
    return records


def _extract_footprint(repo: Path, base: str, parent: str, uid: str, policy: ExtractionPolicy) -> tuple[dict[str, Any] | None, str | None]:
    code, out, err, duration = _git(
        repo,
        ["diff", "--no-ext-diff", "--no-textconv", "--no-renames", "--name-status", "-z", base, parent],
        policy.git_timeout_seconds,
    )
    if code != 0:
        detail = _git_text(err or out)[-1000:]
        return None, f"GIT_DIFF_FAILED:{detail}"
    try:
        changes = [_path_record(uid, path, change_type) for change_type, path in _parse_name_status_nul(out)]
    except (UnicodeError, ValueError) as exc:
        return None, f"PARSE_FAILED:{exc}"
    changes.sort(key=lambda item: (item["path_bytes_base64"], item["change_type"]))
    resource_ids = sorted({str(item["resource_id"]) for item in changes})
    content_hash = _sha256_bytes(_canonical_json({"resources": resource_ids, "changes": changes}).encode("utf-8"))
    return {
        "schema": OUTPUT_SCHEMA,
        "repository_uid": uid,
        "parent_side": "P1" if parent == "__P1__" else "P2",
        "parent_commit": parent,
        "merge_base": base,
        "resource_ids": resource_ids,
        "changes": changes,
        "resource_count": len(resource_ids),
        "footprint_sha256": content_hash,
        "extraction": {"git_command": "diff --no-ext-diff --no-textconv --no-renames --name-status -z", "duration_seconds": duration},
    }, None


def _footprint(repo: Path, base: str, parent: str, side: str, uid: str, policy: ExtractionPolicy) -> tuple[dict[str, Any] | None, str | None]:
    result, reason = _extract_footprint(repo, base, parent, uid, policy)
    if result is not None:
        result["parent_side"] = side
    return result, reason


def _failure_ledger(row: Mapping[str, Any], status: str, reason: str, evidence: Mapping[str, Any] | None = None) -> dict[str, Any]:
    return {
        "schema": OUTPUT_SCHEMA,
        "merge_id": row.get("merge_id"),
        "repository_uid": row.get("repository_uid"),
        "merge_commit": row.get("merge_commit"),
        "parent_1": row.get("parent_1"),
        "parent_2": row.get("parent_2"),
        "status": status,
        "reason": reason,
        "source_artifact_path": row.get("source_artifact_path"),
        "source_artifact_sha256": row.get("source_artifact_sha256"),
        "evidence": dict(evidence or {}),
    }


def _success_ledger(row: Mapping[str, Any], overlap: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "schema": OUTPUT_SCHEMA,
        "merge_id": row.get("merge_id"),
        "repository_uid": row.get("repository_uid"),
        "merge_commit": row.get("merge_commit"),
        "parent_1": row.get("parent_1"),
        "parent_2": row.get("parent_2"),
        "status": "SUCCESS",
        "reason": None,
        "source_artifact_path": row.get("source_artifact_path"),
        "source_artifact_sha256": row.get("source_artifact_sha256"),
        "footprint_sha256": overlap.get("footprint_sha256"),
    }


def extract_repository(repo: Path, rows: list[Mapping[str, Any]], policy: ExtractionPolicy) -> dict[str, Any]:
    """Extract all eligible merge rows for one repository UID."""
    if not rows:
        return {"status": "MISSING_INPUT", "reason": "NO_ROWS", "repository_uid": None, "ledger": [], "footprints": [], "overlaps": [], "resources": []}
    uid = str(rows[0].get("repository_uid", ""))
    repository = str(rows[0].get("repository", ""))
    if any(str(row.get("repository_uid", "")) != uid for row in rows):
        return {"status": "MISSING_INPUT", "reason": "MULTIPLE_REPOSITORY_UIDS", "repository_uid": uid, "ledger": [_failure_ledger(row, "EXCLUDED", "MULTIPLE_REPOSITORY_UIDS") for row in rows], "footprints": [], "overlaps": [], "resources": []}
    valid, reason, runtime_evidence = _validate_runtime_repo(Path(repo), uid, repository, policy.git_timeout_seconds)
    if not valid:
        return {"status": "MISSING_INPUT", "reason": reason, "repository_uid": uid, "runtime_evidence": runtime_evidence,
                "ledger": [_failure_ledger(row, "MISSING_INPUT", reason, runtime_evidence) for row in rows], "footprints": [], "overlaps": [], "resources": []}

    footprints: list[dict[str, Any]] = []
    overlaps: list[dict[str, Any]] = []
    ledger: list[dict[str, Any]] = []
    resources: dict[str, dict[str, Any]] = {}
    for row in sorted(rows, key=lambda item: str(item.get("merge_id", ""))):
        merge_id = str(row.get("merge_id", ""))
        p1, p2 = str(row.get("parent_1", "")), str(row.get("parent_2", ""))
        cutoff = str(row.get("cutoff_commit", ""))
        if cutoff != p1:
            ledger.append(_failure_ledger(row, "EXCLUDED", "CUTOFF_COMMIT_NOT_PARENT_1"))
            continue
        missing = [f"{sha}:{kind}" for sha in (p1, p2, str(row.get("merge_commit", ""))) for kind in ("commit", "tree") if not _object_exists(Path(repo), sha, kind, policy.git_timeout_seconds)]
        if missing:
            ledger.append(_failure_ledger(row, "MISSING_INPUT", "MISSING_REQUIRED_GIT_OBJECT", {"missing_objects": missing}))
            continue
        code, out, err, _duration = _git(Path(repo), ["merge-base", "--all", p1, p2], policy.git_timeout_seconds)
        bases = [line for line in _git_text(out).splitlines() if line.strip()] if code == 0 else []
        if len(bases) != 1:
            reason_code = "NO_MERGE_BASE" if not bases else "MULTIPLE_MERGE_BASES"
            ledger.append(_failure_ledger(row, "EXCLUDED", reason_code, {"merge_bases": bases, "git_error": _git_text(err)[-1000:]}))
            continue
        base = bases[0]
        if not _object_exists(Path(repo), base, "commit", policy.git_timeout_seconds) or not _object_exists(Path(repo), base, "tree", policy.git_timeout_seconds):
            ledger.append(_failure_ledger(row, "MISSING_INPUT", "MISSING_MERGE_BASE_OBJECT", {"merge_base": base}))
            continue
        ancestry = []
        for parent in (p1, p2):
            code, _out, _err, _duration = _git(Path(repo), ["merge-base", "--is-ancestor", base, parent], policy.git_timeout_seconds)
            ancestry.append(code == 0)
        if ancestry != [True, True]:
            ledger.append(_failure_ledger(row, "EXCLUDED", "MERGE_BASE_NOT_ANCESTOR_OF_BOTH_PARENTS", {"merge_base": base, "ancestry": ancestry}))
            continue
        left, left_reason = _footprint(Path(repo), base, p1, "P1", uid, policy)
        right, right_reason = _footprint(Path(repo), base, p2, "P2", uid, policy)
        if left is None or right is None:
            ledger.append(_failure_ledger(row, "EXCLUDED", left_reason or right_reason or "FOOTPRINT_EXTRACTION_FAILED", {"merge_base": base}))
            continue
        for footprint in (left, right):
            footprint.update({"merge_id": merge_id, "merge_commit": row.get("merge_commit"), "parent_1": p1, "parent_2": p2,
                              "cutoff_commit": cutoff, "cutoff_timestamp": row.get("cutoff_timestamp"),
                              "source_artifact_path": row.get("source_artifact_path"), "source_artifact_sha256": row.get("source_artifact_sha256"),
                              "cutoff_evidence": {"definition": policy.cutoff_definition, "post_merge_content_used": False, "inputs": [p1, p2, base]}})
            footprints.append(footprint)
            for change in footprint["changes"]:
                resources[change["resource_id"]] = {"schema": OUTPUT_SCHEMA, "repository_uid": uid, "resource_id": change["resource_id"],
                    "path": change["path"], "path_bytes_base64": change["path_bytes_base64"], "path_encoding": change["path_encoding"],
                    "identity_basis": "repository_uid+canonical_git_relative_path_bytes"}
        left_ids, right_ids = set(left["resource_ids"]), set(right["resource_ids"])
        intersection, union = sorted(left_ids & right_ids), sorted(left_ids | right_ids)
        jaccard = len(intersection) / len(union) if union else None
        overlap = {
            "schema": OUTPUT_SCHEMA, "merge_id": merge_id, "repository_uid": uid,
            "merge_commit": row.get("merge_commit"), "parent_1": p1, "parent_2": p2, "merge_base": base,
            "cutoff_commit": cutoff, "cutoff_timestamp": row.get("cutoff_timestamp"),
            "p1_resource_ids": sorted(left_ids), "p2_resource_ids": sorted(right_ids),
            "intersection_resource_ids": intersection, "union_resource_ids": union,
            "p1_count": len(left_ids), "p2_count": len(right_ids), "intersection_count": len(intersection), "union_count": len(union),
            "branch_change_file_jaccard": jaccard,
            "status": "AVAILABLE" if union else "NOT_APPLICABLE", "reason": None if union else "EMPTY_UNION",
            "footprint_sha256": _sha256_bytes(_canonical_json({"p1": sorted(left_ids), "p2": sorted(right_ids), "base": base}).encode("utf-8")),
            "source_artifact_path": row.get("source_artifact_path"), "source_artifact_sha256": row.get("source_artifact_sha256"),
            "cutoff_evidence": {"definition": policy.cutoff_definition, "post_merge_content_used": False, "merge_base": base},
        }
        overlaps.append(overlap)
        ledger.append(_success_ledger(row, overlap))
    successes = sum(item["status"] == "SUCCESS" for item in ledger)
    status = "SUCCESS" if successes == len(rows) else ("PARTIAL" if successes else "MISSING_INPUT")
    overall_reason = None if status == "SUCCESS" else (str(ledger[0].get("reason")) if ledger else "ONE_OR_MORE_MERGES_EXCLUDED")
    return {"status": status, "reason": overall_reason, "repository_uid": uid,
            "repository": repository, "runtime_evidence": runtime_evidence, "ledger": ledger, "footprints": footprints,
            "overlaps": overlaps, "resources": [resources[key] for key in sorted(resources)]}


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    with Path(path).open(encoding="utf-8") as stream:
        return [json.loads(line) for line in stream if line.strip()]


def _write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True, default=str) + "\n", encoding="utf-8")
    os.replace(temporary, path)


def _write_jsonl(path: Path, rows: Iterable[Mapping[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    with temporary.open("w", encoding="utf-8", newline="\n") as stream:
        for row in rows:
            stream.write(_canonical_json(dict(row)) + "\n")
    os.replace(temporary, path)


def _read_policy(path: Path | None, workers: int, timeout_seconds: int) -> ExtractionPolicy:
    if path is None:
        return ExtractionPolicy(workers=workers, git_timeout_seconds=timeout_seconds)
    value = json.loads(Path(path).read_text(encoding="utf-8"))
    allowed = {field for field in ExtractionPolicy.__dataclass_fields__}
    data = {key: item for key, item in value.items() if key in allowed}
    data["workers"] = workers if workers else int(data.get("workers", 4))
    data["git_timeout_seconds"] = timeout_seconds if timeout_seconds else int(data.get("git_timeout_seconds", 120))
    return ExtractionPolicy(**data)


def _atomic_shard(path: Path, value: Mapping[str, Any]) -> None:
    _write_json(path, value)


def _feature_status(value: Any) -> str:
    if not isinstance(value, Mapping):
        return "MISSING_INPUT"
    return str(value.get("status", "MISSING_INPUT"))


def _feature_v3(row: Mapping[str, Any], overlap: Mapping[str, Any] | None) -> dict[str, Any]:
    output = dict(row)
    features = {key: dict(value) for key, value in (row.get("features") or {}).items()}
    if overlap is None:
        feature = {"value": None, "status": "MISSING_INPUT", "missing_reason": "no branch-change result for stable merge_id",
                   "evidence_source": "branch_change_v3/merge_overlap.jsonl", "cutoff_verified": False, "extractor_version": EXTRACTOR_VERSION}
    else:
        status = str(overlap.get("status"))
        feature = {"value": overlap.get("branch_change_file_jaccard"), "status": status,
                   "missing_reason": overlap.get("reason"), "evidence_source": "branch_change_v3/merge_overlap.jsonl",
                   "cutoff_verified": bool(overlap.get("cutoff_evidence", {}).get("post_merge_content_used") is False),
                   "extractor_version": EXTRACTOR_VERSION,
                   "source_footprint_sha256": overlap.get("footprint_sha256")}
    features[FEATURE_NAME] = feature
    output.update({"schema": FEATURE_SCHEMA, "features": features, "branch_change_policy_hash": overlap.get("policy_hash") if overlap else None})
    return output


def _repo_group(rows: Iterable[Mapping[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        if row.get("eligible_for_modeling") is True and row.get("label") in {"CLEAN", "CONFLICT"} and row.get("replay_verified") is True:
            grouped[str(row.get("repository_uid"))].append(dict(row))
    return dict(sorted(grouped.items()))


def _support_report(
    modeling_rows: list[dict[str, Any]],
    feature_rows: list[dict[str, Any]],
    ledger: list[dict[str, Any]],
    overlaps: list[dict[str, Any]],
) -> dict[str, Any]:
    by_merge = {str(row["merge_id"]): row for row in overlaps}
    feature_split = {str(row.get("merge_id")): str(row.get("split") or "NOT_IN_PILOT") for row in feature_rows}
    groups: dict[tuple[str, str, str], dict[str, int]] = defaultdict(lambda: Counter())
    for row in modeling_rows:
        if not (row.get("eligible_for_modeling") is True and row.get("label") in {"CLEAN", "CONFLICT"} and row.get("replay_verified") is True):
            continue
        key = (str(row.get("ecosystem")), feature_split.get(str(row.get("merge_id")), "NOT_IN_PILOT"), str(row.get("label")))
        group = groups[key]
        group["input_rows"] += 1
        result = by_merge.get(str(row.get("merge_id")))
        if result is None:
            group["missing_input"] += 1
        elif result.get("status") == "AVAILABLE":
            group["available"] += 1
        else:
            group["not_applicable"] += 1
    return {
        "schema": "pact.mergebench-v3-branch-change-support/1",
        "policy": POLICY_VERSION,
        "groups": [dict(ecosystem=key[0], split=key[1], label=key[2], **dict(sorted(value.items()))) for key, value in sorted(groups.items())],
        "overall": {"input_rows": len(modeling_rows), "eligible_rows": len(ledger), "successful_footprint_pairs": len(overlaps),
                    "available_jaccard": sum(row.get("status") == "AVAILABLE" for row in overlaps),
                    "empty_union_not_applicable": sum(row.get("status") == "NOT_APPLICABLE" for row in overlaps),
                    "failed_or_excluded": sum(row.get("status") != "SUCCESS" for row in ledger)},
    }


def run_branch_change_extraction(
    modeling_path: Path,
    feature_path: Path,
    git_root: Path,
    output_dir: Path,
    *,
    policy: ExtractionPolicy | None = None,
    workers: int | None = None,
    resume: bool = True,
    max_repositories: int | None = None,
) -> dict[str, Any]:
    """Run/resume deterministic extraction and materialize all v3 artifacts."""
    modeling_path, feature_path, git_root, output_dir = map(lambda item: Path(item).expanduser().resolve(), (modeling_path, feature_path, git_root, output_dir))
    policy = policy or ExtractionPolicy(workers=workers or 4)
    if workers is not None and workers != policy.workers:
        policy = ExtractionPolicy(**{**policy.as_dict(), "workers": workers})
    modeling_rows = _read_jsonl(modeling_path)
    feature_rows = _read_jsonl(feature_path)
    groups = _repo_group(modeling_rows)
    selected_uids = sorted(groups)
    if max_repositories is not None:
        selected_uids = selected_uids[:max_repositories]
        groups = {uid: groups[uid] for uid in selected_uids}
    input_identity = {"modeling_sha256": _sha256_file(modeling_path), "feature_sha256": _sha256_file(feature_path), "git_root": str(git_root), "policy_hash": policy.policy_hash, "scope_uids": selected_uids}
    checkpoint_path = output_dir / "checkpoint.json"
    shard_dir = output_dir / "_repository_shards"
    completed: set[str] = set()
    if resume and checkpoint_path.is_file():
        checkpoint = json.loads(checkpoint_path.read_text(encoding="utf-8"))
        if checkpoint.get("input_identity") != input_identity:
            raise ValueError("checkpoint identity mismatch; use a new output directory")
        completed = {str(uid) for uid in checkpoint.get("completed_repository_uids", []) if (shard_dir / f"{uid}.json").is_file()}
    output_dir.mkdir(parents=True, exist_ok=True)
    shard_dir.mkdir(parents=True, exist_ok=True)
    lock = threading.Lock()

    def persist_checkpoint(status: str) -> None:
        with lock:
            _write_json(checkpoint_path, {"schema": "pact.mergebench-v3-branch-change-checkpoint/1", "status": status,
                "input_identity": input_identity, "completed_repository_uids": sorted(completed), "updated_at": datetime.now(timezone.utc).isoformat()})

    pending = [uid for uid in selected_uids if uid not in completed]
    persist_checkpoint("RUNNING")
    with ThreadPoolExecutor(max_workers=policy.workers) as executor:
        futures = {executor.submit(extract_repository, git_root / uid, groups[uid], policy): uid for uid in pending}
        for future in as_completed(futures):
            uid = futures[future]
            try:
                result = future.result()
            except Exception as exc:  # isolate one repository and preserve its ledger
                result = {"status": "EXTRACTION_ERROR", "reason": str(exc), "repository_uid": uid, "ledger": [_failure_ledger(row, "EXTRACTION_ERROR", str(exc)) for row in groups[uid]], "footprints": [], "overlaps": [], "resources": []}
            _atomic_shard(shard_dir / f"{uid}.json", result)
            completed.add(uid)
            persist_checkpoint("RUNNING")

    if set(selected_uids) != completed:
        raise RuntimeError("repository extraction did not account for every selected UID")

    all_footprints: list[dict[str, Any]] = []
    all_overlaps: list[dict[str, Any]] = []
    all_ledger: list[dict[str, Any]] = []
    all_resources: dict[str, dict[str, Any]] = {}
    repo_results: list[dict[str, Any]] = []
    for uid in selected_uids:
        result = json.loads((shard_dir / f"{uid}.json").read_text(encoding="utf-8"))
        for row in result.get("footprints", []):
            row["policy_hash"] = policy.policy_hash
            all_footprints.append(row)
        for row in result.get("overlaps", []):
            row["policy_hash"] = policy.policy_hash
            all_overlaps.append(row)
        all_ledger.extend(result.get("ledger", []))
        for row in result.get("resources", []):
            all_resources[str(row["resource_id"])] = row
        repo_results.append({"repository_uid": uid, "status": result.get("status"), "reason": result.get("reason"), "footprint_pairs": len(result.get("overlaps", []))})
    all_footprints.sort(key=lambda row: (str(row.get("merge_id")), str(row.get("parent_side"))))
    all_overlaps.sort(key=lambda row: str(row.get("merge_id")))
    all_ledger.sort(key=lambda row: str(row.get("merge_id")))
    _write_jsonl(output_dir / "resource_index.jsonl", (all_resources[key] for key in sorted(all_resources)))
    _write_jsonl(output_dir / "branch_footprints.jsonl", all_footprints)
    _write_jsonl(output_dir / "merge_overlap.jsonl", all_overlaps)
    ineligible_ledger = [_failure_ledger(row, "EXCLUDED", str(row.get("exclusion_reason") or "NOT_ELIGIBLE_MODELING_ROW")) for row in modeling_rows if row.get("eligible_for_modeling") is not True or row.get("label") not in {"CLEAN", "CONFLICT"} or row.get("replay_verified") is not True]
    _write_jsonl(output_dir / "extraction_ledger.jsonl", sorted(all_ledger + ineligible_ledger, key=lambda row: (str(row.get("repository_uid")), str(row.get("merge_id")))))
    overlap_by_merge = {str(row["merge_id"]): row for row in all_overlaps}
    feature_v3 = []
    for row in sorted(feature_rows, key=lambda item: str(item.get("merge_id", ""))):
        feature_v3.append(_feature_v3(row, overlap_by_merge.get(str(row.get("merge_id")))))
    _write_jsonl(output_dir / "feature_table_v3.jsonl", feature_v3)
    support = _support_report(modeling_rows, feature_rows, all_ledger, all_overlaps)
    _write_json(output_dir / "support_report.json", support)
    resource_refs = {str(row["resource_id"]) for row in all_footprints for row in row.get("changes", [])}
    union_errors = [row["merge_id"] for row in all_overlaps if row["union_count"] != row["p1_count"] + row["p2_count"] - row["intersection_count"] or (row["status"] == "AVAILABLE" and not 0 <= row["branch_change_file_jaccard"] <= 1)]
    integrity = {"schema": "pact.mergebench-v3-branch-change-integrity/1", "input_modeling_rows": len(modeling_rows), "eligible_modeling_rows": len(_repo_group(modeling_rows) and [row for row in modeling_rows if row.get("eligible_for_modeling") is True and row.get("label") in {"CLEAN", "CONFLICT"} and row.get("replay_verified") is True] or []), "selected_repositories": len(selected_uids), "repository_results": repo_results, "footprint_rows": len(all_footprints), "overlap_rows": len(all_overlaps), "ledger_rows": len(all_ledger) + len(ineligible_ledger), "unique_merge_ids": len({str(row.get("merge_id")) for row in all_overlaps}), "resource_rows": len(all_resources), "unresolved_resource_references": sorted(resource_refs - set(all_resources)), "union_or_jaccard_errors": sorted(union_errors), "post_merge_content_used": False, "network_access_policy": "GIT_NO_LAZY_FETCH=1; no fetch/clone/hydrate"}
    _write_json(output_dir / "integrity_report.json", integrity)
    manifest = {"schema": "pact.mergebench-v3-branch-change-manifest/1", "extractor_version": EXTRACTOR_VERSION, "policy": policy.as_dict(), "policy_hash": policy.policy_hash, "inputs": {"modeling_table": str(modeling_path), "modeling_sha256": input_identity["modeling_sha256"], "feature_table": str(feature_path), "feature_sha256": input_identity["feature_sha256"], "git_root": str(git_root)}, "scope": {"repositories": len(selected_uids), "merge_rows": len(all_overlaps), "max_repositories": max_repositories}, "outputs": {"resource_index": str((output_dir / "resource_index.jsonl").resolve()), "branch_footprints": str((output_dir / "branch_footprints.jsonl").resolve()), "merge_overlap": str((output_dir / "merge_overlap.jsonl").resolve()), "extraction_ledger": str((output_dir / "extraction_ledger.jsonl").resolve()), "feature_table_v3": str((output_dir / "feature_table_v3.jsonl").resolve()), "support_report": str((output_dir / "support_report.json").resolve()), "integrity_report": str((output_dir / "integrity_report.json").resolve())}, "generated_at": datetime.now(timezone.utc).isoformat()}
    _write_json(output_dir / "policy_config.json", {**policy.as_dict(), "policy_hash": policy.policy_hash})
    _write_json(output_dir / "manifest.json", manifest)
    (output_dir / "README.md").write_text("""# Branch-change footprints v3\n\nThis derived namespace is reconstructed read-only from the existing Git cache. A footprint is `ChangedPaths(unique merge-base, parent)` using `git diff --no-renames --name-status -z`. Paths are repository-relative and lossless UTF-8 with surrogate escapes; rename detection is disabled, so a rename is represented as old-path deletion plus new-path addition.\n\nThe extraction uses only recorded parent commits, a unique merge-base, and their trees. It does not read resolved merge content, use post-merge features, fetch objects, or mutate the cache. `branch_change_file_jaccard` is an overlap signal, not a conflict probability or an Interaction Graph edge weight.\n\n`NOT_APPLICABLE/EMPTY_UNION` is distinct from extraction failure. See `extraction_ledger.jsonl`, `integrity_report.json`, and `support_report.json`.\n""", encoding="utf-8")
    persist_checkpoint("COMPLETE")
    return {"status": "COMPLETE", "repositories": len(selected_uids), "overlap_rows": len(all_overlaps), "footprint_rows": len(all_footprints), "available_jaccard": sum(row.get("status") == "AVAILABLE" for row in all_overlaps), "not_applicable_empty_union": sum(row.get("status") == "NOT_APPLICABLE" for row in all_overlaps), "failed_or_excluded": sum(row.get("status") != "SUCCESS" for row in all_ledger)}
