from __future__ import annotations

import json
from pathlib import Path
import subprocess

import pytest

from pact_artifact.data.confirmatory.cache_audit import (
    CandidateCacheAuditError,
    audit_candidate_g40_cache,
)
from pact_artifact.data.confirmatory.decision_identity import decision_semantic_sha256


def _git(repo: Path, *args: str) -> str:
    completed = subprocess.run(
        ["git", *args],
        cwd=repo,
        check=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    return completed.stdout.strip()


def _decision() -> dict:
    return {
        "schema": "pact.static-allocation-data-protocol/v1",
        "status": "FROZEN",
        "repository_protocol": {
            "initial_confirmatory_repositories": 1,
            "maximum_confirmatory_repositories": 1,
        },
        "interaction_graph_v1": {
            "status": "FROZEN",
            "lookback_days": 365,
            "sensitivity_lookback_days": 730,
        },
        "candidate_graph_timing": "PRE_PILOT_EXACT_MAXIMUM_COHORT",
    }


def _fixture(tmp_path: Path) -> tuple[Path, Path, Path, str]:
    source = tmp_path / "source"
    source.mkdir()
    _git(source, "init", "-q")
    _git(source, "config", "user.email", "test@example.com")
    _git(source, "config", "user.name", "PACT Test")
    (source / "file.py").write_text("x = 1\n", encoding="utf-8")
    _git(source, "add", "file.py")
    _git(source, "commit", "-q", "-m", "base")
    base = _git(source, "rev-parse", "HEAD")
    cache = tmp_path / "cache"
    (cache / "repos").mkdir(parents=True)
    subprocess.run(
        ["git", "clone", "--bare", str(source), str(cache / "repos" / "owner__repo.git")],
        check=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    decision = _decision()
    decision_path = tmp_path / "decision.json"
    decision_path.write_text(json.dumps(decision), encoding="utf-8")
    manifest_path = tmp_path / "confirmatory_40_manifest.json"
    manifest_path.write_text(
        json.dumps(
            {
                "schema": "pact.confirmatory-g40-manifest/v1",
                "status": "CANDIDATE_NOT_FROZEN",
                "decision_semantic_sha256": decision_semantic_sha256(decision),
                "repositories": [
                    {
                        "candidate_rank": 1,
                        "repository_id": "owner/repo",
                        "base_commit_full": base,
                        "source_partition": "confirmatory_initial",
                        "reserve_rank": None,
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    return decision_path, manifest_path, cache, base


def test_cache_audit_binds_portable_bare_cache_and_raw_ancestry(tmp_path):
    decision, manifest, cache, base = _fixture(tmp_path)

    report = audit_candidate_g40_cache(
        decision_record=decision,
        manifest_path=manifest,
        cache_root=cache,
    )

    assert report["status"] == "PASS"
    assert report["repositories"][0]["base_commit_full"] == base
    assert report["repositories"][0]["portable_cache_path"] == "repos/owner__repo.git"
    assert report["repositories"][0]["raw_ancestry"]["object_format"] == "sha1"
    assert report["git_versions"]
    assert report["repositories"][0]["repository_metadata"]["is_partial_clone"] is False


def test_cache_audit_rejects_noncontiguous_candidate_rank(tmp_path):
    decision, manifest, cache, _base = _fixture(tmp_path)
    payload = json.loads(manifest.read_text(encoding="utf-8"))
    payload["repositories"][0]["candidate_rank"] = 2
    manifest.write_text(json.dumps(payload), encoding="utf-8")

    with pytest.raises(CandidateCacheAuditError, match="ranks"):
        audit_candidate_g40_cache(
            decision_record=decision,
            manifest_path=manifest,
            cache_root=cache,
        )


def test_cache_audit_rejects_promisor_clone(tmp_path):
    decision, manifest, cache, _base = _fixture(tmp_path)
    repo = cache / "repos" / "owner__repo.git"
    _git(repo, "config", "remote.origin.promisor", "true")

    with pytest.raises(CandidateCacheAuditError, match="partial/promisor"):
        audit_candidate_g40_cache(
            decision_record=decision,
            manifest_path=manifest,
            cache_root=cache,
        )
