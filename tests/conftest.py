import subprocess
from pathlib import Path

import pytest


@pytest.fixture
def synthetic_repo(tmp_path: Path) -> tuple[Path, str]:
    root = tmp_path / "repo"
    root.mkdir()
    (root / "a.py").write_text("VALUE = 0\n", encoding="utf-8")
    (root / "b.py").write_text("VALUE = 0\n", encoding="utf-8")
    (root / "counter.txt").write_text("0", encoding="utf-8")
    subprocess.run(["git", "init", "-q"], cwd=root, check=True)
    subprocess.run(
        ["git", "config", "user.email", "tests@example.invalid"],
        cwd=root,
        check=True,
    )
    subprocess.run(
        ["git", "config", "user.name", "PACT Tests"], cwd=root, check=True
    )
    subprocess.run(
        ["git", "add", "a.py", "b.py", "counter.txt"], cwd=root, check=True
    )
    subprocess.run(
        ["git", "commit", "-q", "-m", "synthetic base"],
        cwd=root,
        check=True,
    )
    base_commit = subprocess.run(
        ["git", "rev-parse", "HEAD"],
        cwd=root,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    return root, base_commit
