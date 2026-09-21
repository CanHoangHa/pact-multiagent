"""Audit the exact pre-pilot Candidate-G40 Git cache without writing a graph."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from pact_artifact.data.confirmatory.decision_identity import decision_semantic_sha256
from pact_artifact.interaction_graph.git_history.projected import (
    ProjectedHistoryError,
    _git,
    git_repository_metadata,
    history_window_metadata,
    raw_ancestry_metadata,
)


CACHE_AUDIT_SCHEMA = "pact.candidate-g40-cache-audit/v1"
G40_MANIFEST_SCHEMA = "pact.confirmatory-g40-manifest/v1"


class CandidateCacheAuditError(ValueError):
    """The local cache cannot prove the frozen Candidate-G40 inputs."""


def _sha256(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _load_json(path: Path, label: str) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, json.JSONDecodeError) as error:
        raise CandidateCacheAuditError(f"cannot read {label}: {path}") from error
    if not isinstance(value, dict):
        raise CandidateCacheAuditError(f"{label} must be a JSON object")
    return value


def _cache_path(cache_root: Path, repository_id: str) -> Path:
    if repository_id.count("/") != 1:
        raise CandidateCacheAuditError(f"invalid repository ID: {repository_id!r}")
    owner, name = repository_id.split("/", 1)
    return cache_root / "repos" / f"{owner}__{name}.git"


def _replace_refs(repo: Path) -> list[str]:
    output = _git(repo, "for-each-ref", "refs/replace", "--format=%(refname):%(objectname)")
    return sorted(line for line in output.splitlines() if line)


def _require_exact_g40(manifest: dict[str, Any], decision: dict[str, Any]) -> list[dict[str, Any]]:
    if (
        manifest.get("schema") != G40_MANIFEST_SCHEMA
        or manifest.get("status") != "CANDIDATE_NOT_FROZEN"
        or manifest.get("decision_semantic_sha256") != decision_semantic_sha256(decision)
    ):
        raise CandidateCacheAuditError("Candidate-G40 manifest is not bound to the frozen policy")
    rows = manifest.get("repositories")
    if not isinstance(rows, list):
        raise CandidateCacheAuditError("Candidate-G40 manifest has no repository rows")
    policy = decision["repository_protocol"]
    initial = int(policy["initial_confirmatory_repositories"])
    maximum = int(policy["maximum_confirmatory_repositories"])
    if len(rows) != maximum:
        raise CandidateCacheAuditError("Candidate-G40 repository count differs from policy")
    seen: set[str] = set()
    for expected_rank, row in enumerate(rows, start=1):
        if not isinstance(row, dict):
            raise CandidateCacheAuditError("Candidate-G40 repository row is invalid")
        repository = str(row.get("repository_id", ""))
        partition = str(row.get("source_partition", ""))
        if repository in seen or int(row.get("candidate_rank", 0)) != expected_rank:
            raise CandidateCacheAuditError("Candidate-G40 ranks are not unique and contiguous")
        seen.add(repository)
        expected_partition = (
            "confirmatory_initial" if expected_rank <= initial else "confirmatory_expansion"
        )
        if partition != expected_partition:
            raise CandidateCacheAuditError("Candidate-G40 partition ordering differs from policy")
        if expected_rank > initial and int(row.get("reserve_rank", 0)) != expected_rank - initial:
            raise CandidateCacheAuditError("Candidate-G40 expansion is not the frozen reserve prefix")
    return rows


def audit_candidate_g40_cache(
    *,
    decision_record: str | Path,
    manifest_path: str | Path,
    cache_root: str | Path,
    output: str | Path | None = None,
) -> dict[str, Any]:
    """Fail closed unless each frozen Candidate-G40 repository is auditable."""

    decision_path = Path(decision_record).resolve()
    manifest_file = Path(manifest_path).resolve()
    cache = Path(cache_root).resolve()
    decision = _load_json(decision_path, "decision record")
    if (
        decision.get("status") != "FROZEN"
        or decision.get("interaction_graph_v1", {}).get("status") != "FROZEN"
    ):
        raise CandidateCacheAuditError("decision policy must be FROZEN")
    manifest = _load_json(manifest_file, "Candidate-G40 manifest")
    rows = _require_exact_g40(manifest, decision)
    policy = decision["interaction_graph_v1"]
    primary_days = int(policy["lookback_days"])
    sensitivity_days = int(policy["sensitivity_lookback_days"])
    audited = []
    try:
        for row in rows:
            repository = str(row["repository_id"])
            base = str(row["base_commit_full"])
            repo = _cache_path(cache, repository)
            if not repo.is_dir():
                raise CandidateCacheAuditError(f"repository cache is missing: {repo}")
            if _git(repo, "rev-parse", "--is-bare-repository").strip() != "true":
                raise CandidateCacheAuditError(f"repository cache is not bare: {repository}")
            if _git(repo, "rev-parse", "--is-shallow-repository").strip() != "false":
                raise CandidateCacheAuditError(f"repository cache is shallow: {repository}")
            repository_metadata = git_repository_metadata(repo)
            if repository_metadata["is_partial_clone"]:
                raise CandidateCacheAuditError(
                    f"repository cache is a partial/promisor clone: {repository}"
                )
            _git(repo, "cat-file", "-e", f"{base}^{{commit}}")
            _git(repo, "fsck", "--connectivity-only", "--no-dangling")
            ancestry = raw_ancestry_metadata(repo, base, lookback_days=primary_days)
            sensitivity = history_window_metadata(
                ancestry["base_commit_committer_time"],
                ancestry["observable_history_start"],
                lookback_days=sensitivity_days,
            )
            audited.append(
                {
                    "candidate_rank": int(row["candidate_rank"]),
                    "repository_id": repository,
                    "base_commit_full": ancestry["base_commit_full"],
                    "source_partition": row["source_partition"],
                    "reserve_rank": row.get("reserve_rank"),
                    "portable_cache_path": (Path("repos") / repo.name).as_posix(),
                    "repository_metadata": repository_metadata,
                    "raw_ancestry": ancestry,
                    "sensitivity_730d": sensitivity,
                    "replacement_refs_detected": _replace_refs(repo),
                }
            )
    except ProjectedHistoryError as error:
        raise CandidateCacheAuditError(str(error)) from error

    result = {
        "schema": CACHE_AUDIT_SCHEMA,
        "status": "PASS",
        "decision_semantic_sha256": decision_semantic_sha256(decision),
        "decision_record_sha256": _sha256(decision_path),
        "candidate_g40_manifest_sha256": _sha256(manifest_file),
        "cache_root_layout": "repos/{owner}__{repo}.git",
        "git_versions": sorted(
            {row["repository_metadata"]["git_version"] for row in audited}
        ),
        "repositories": audited,
    }
    if output is not None:
        destination = Path(output).resolve()
        if destination.exists():
            raise FileExistsError(f"refusing to overwrite cache audit: {destination}")
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_text(
            json.dumps(result, indent=2, sort_keys=True, ensure_ascii=False) + "\n",
            encoding="utf-8",
            newline="\n",
        )
    return result


__all__ = [
    "CACHE_AUDIT_SCHEMA",
    "CandidateCacheAuditError",
    "audit_candidate_g40_cache",
]
