from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest


REPO_ROOT = Path(__file__).resolve().parents[3]
COMPOSE_FILE = REPO_ROOT / "docker" / "docker-compose.benchmark.yml"
PROTOCOL = "artifact/configs/runtime_protocol.yaml"
SAMPLE_MANIFEST = next(
    (
        path
        for path in (
            REPO_ROOT
            / "artifact"
            / "interaction_graph_v3"
            / "workload_revision_v3"
            / "episode_manifests_candidate_v3_20260916"
        ).rglob("*.json")
        if path.name not in {
            "candidate_release_binding_report.json",
            "manifest_release_validation_report.json",
        }
    ),
    None,
)


def _docker_executable() -> str | None:
    found = shutil.which("docker")
    if found:
        return found
    candidates = (
        Path(os.environ.get("ProgramFiles", "C:/Program Files"))
        / "Docker"
        / "Docker"
        / "resources"
        / "bin"
        / "docker.exe",
        Path(os.environ.get("LOCALAPPDATA", ""))
        / "Programs"
        / "DockerDesktop"
        / "resources"
        / "bin"
        / "docker.exe",
    )
    return next((str(path) for path in candidates if path.exists()), None)


@pytest.mark.integration
def test_docker_check_setup_passes_real_linux_highs_identity():
    if os.environ.get("PACT_RUN_DOCKER_INTEGRATION") != "1":
        pytest.skip("set PACT_RUN_DOCKER_INTEGRATION=1 to run Docker integration")
    docker = _docker_executable()
    if docker is None or SAMPLE_MANIFEST is None:
        pytest.skip("Docker CLI or external candidate manifest is unavailable")
    daemon = subprocess.run(
        [docker, "info"], cwd=REPO_ROOT, capture_output=True, text=True
    )
    if daemon.returncode != 0:
        pytest.skip("Docker daemon is unavailable")

    command = [
        docker,
        "compose",
        "-f",
        str(COMPOSE_FILE),
        "run",
        "--rm",
        "benchmark",
        "artifact/scripts/check_setup.py",
        "--protocol",
        PROTOCOL,
        "--parameters",
        "artifact/configs/parameters.yaml",
        "--require-solver",
        "--manifest",
        SAMPLE_MANIFEST.relative_to(REPO_ROOT).as_posix(),
    ]
    result = subprocess.run(
        command, cwd=REPO_ROOT, capture_output=True, text=True, timeout=180
    )
    assert result.returncode == 0, result.stdout + "\n" + result.stderr
    report = json.loads(result.stdout)
    assert report["solver"]["backend"] == "highs"
    assert report["solver"]["identity_status"] == "pass"
    assert report["solver"]["measured_identity"]["highspy_native_sha256"]
    assert report["manifests"][0]["evidence_class"] == "candidate"
