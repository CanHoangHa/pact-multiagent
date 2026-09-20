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
    assert ":/workspace:rw" not in compose
    assert ":/workspace/artifact/data/runtime-inputs:ro" in compose
    assert ":/workspace/artifact/data/runtime-outputs:rw" in compose
    assert ":/inputs:ro" in compose
    assert ":/outputs:rw" in compose


def test_development_test_stage_does_not_replace_image_baked_source():
    compose = (ROOT / "docker" / "docker-compose.dev.yml").read_text(encoding="utf-8")
    assert "../:/workspace:rw" not in compose
    assert "target: test" in compose
    assert "benchmark-highs-v2-test" in compose
