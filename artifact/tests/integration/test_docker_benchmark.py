from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[3]
COMPOSE = ROOT / "docker" / "docker-compose.benchmark.yml"
CANDIDATE_TARGET = ROOT / "artifact/data/manifests/main/episode_manifests_candidate_v3_20260916"


def test_compose_uses_baked_code_and_read_only_canonical_payload_mounts():
    compose = COMPOSE.read_text(encoding="utf-8")
    dockerfile = (ROOT / "docker" / "Dockerfile.benchmark").read_text(encoding="utf-8")
    dockerignore = (ROOT / ".dockerignore").read_text(encoding="utf-8")
    assert "- ../:/workspace" not in compose
    assert ":ro" in compose
    assert "/workspace/artifact/data/manifests/main/episode_manifests_candidate_v3_20260916:ro" in compose
    assert "/workspace/artifact/interaction_graph_v3/workload_revision_v3/runtime_ilp_pilot_highs_v3_20260917:ro" in compose
    assert "/workspace/artifact/data/manifests/main/benchmark_package_highs_v1_20260917:ro" in compose
    assert "runlists/shard-01.txt" in compose
    assert "--require-solver" in compose
    assert dockerfile.startswith("FROM python:3.13-slim-bookworm")
    assert "pyproject.toml uv.lock" in dockerfile
    assert "COPY artifact ." not in dockerfile
    assert "COPY artifact/pact_artifact" in dockerfile
    assert "COPY artifact/scripts" in dockerfile
    assert "package_manifest.json" in dockerfile
    assert "uv sync --locked --all-extras" in dockerfile
    assert "artifact/*" in dockerignore
    assert "!artifact/pact_artifact/**" in dockerignore
    assert "!artifact/configs/**" in dockerignore
    assert "!artifact/data/manifests/main/benchmark_package_highs_v1_20260917/runlists/**" in dockerignore
    for forbidden in (
        "interaction_graph_v2",
        "interaction_graph_v3",
        "physical_shards",
        "pilot",
        "results",
        "runs",
    ):
        assert f"!artifact/{forbidden}" not in dockerignore
    copy_lines = [line for line in dockerfile.splitlines() if line.startswith("COPY ")]
    assert all(
        line.startswith((
            "COPY --from=",
            "COPY pyproject.toml uv.lock README.md",
            "COPY artifact/pact_artifact",
            "COPY artifact/scripts",
            "COPY artifact/configs",
            "COPY artifact/data/manifests/main/benchmark_package_highs_v1_20260917/",
        ))
        for line in copy_lines
    )


@pytest.mark.integration
def test_docker_benchmark_build_and_preflight_when_enabled():
    if os.environ.get("PACT_RUN_DOCKER_INTEGRATION") != "1":
        pytest.skip("set PACT_RUN_DOCKER_INTEGRATION=1 to run Docker integration")
    if shutil.which("docker") is None:
        pytest.fail("Docker integration requested but docker executable is unavailable")
    candidate = Path(
        os.environ.get("PACT_CANDIDATE_RELEASE_ROOT", str(CANDIDATE_TARGET))
    ).expanduser()
    if not candidate.is_dir():
        pytest.fail(f"Docker integration requested but candidate payload is missing: {candidate}")
    subprocess.run(["docker", "info"], check=True, capture_output=True, text=True)
    subprocess.run(
        ["docker", "compose", "-f", str(COMPOSE), "config"],
        check=True,
        capture_output=True,
        text=True,
    )
    subprocess.run(
        ["docker", "compose", "-f", str(COMPOSE), "build", "--no-cache", "benchmark"],
        check=True,
        text=True,
    )
