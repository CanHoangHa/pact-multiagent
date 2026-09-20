from __future__ import annotations

from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]


def test_canonical_docker_path_is_image_baked_and_lock_driven():
    dockerfile = (ROOT / "docker" / "Dockerfile.benchmark").read_text(encoding="utf-8")
    compose = (ROOT / "docker" / "docker-compose.benchmark.yml").read_text(encoding="utf-8")
    assert "uv.lock" in dockerfile
    assert "uv sync --frozen" in dockerfile
    assert "COPY --from=uv" in dockerfile
    assert "- ../:/workspace" not in compose
    assert ":/workspace" not in compose
    assert ":/inputs:ro" in compose
    assert ":/outputs:rw" in compose


def test_development_source_mount_is_explicitly_separate():
    compose = (ROOT / "docker" / "docker-compose.dev.yml").read_text(encoding="utf-8")
    assert "../:/workspace:rw" in compose
