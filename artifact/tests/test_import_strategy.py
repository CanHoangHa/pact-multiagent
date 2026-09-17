"""M0: one package/import strategy, documented and enforced.

`artifact/` is the single import root.  Every module is addressed as `pact_artifact.<package>`
and every test helper as `tests.<module>`; `pyproject.toml` puts exactly that one entry
on `pythonpath`.  The three styles this replaces (`artifact.pact_artifact.*`, bare `pact.*`, and
bare `game.*` resolved through the tests directory) each required a different sys.path
and silently produced duplicate module objects when mixed.

These tests fail on reintroduction rather than documenting the rule in prose only.
"""

from __future__ import annotations

import ast
import pathlib

import pytest

ARTIFACT = pathlib.Path(__file__).resolve().parents[1]
CURRENT_IMPORT_ROOTS = (ARTIFACT / "pact_artifact", ARTIFACT / "tests")

#: Top-level names that must never be imported directly; they live under `pact_artifact.`.
FORBIDDEN_ROOTS = {
    "pact",
    "game",
    "coordination",
    "interaction_graph",
    "pilot",
    "data",
}


def python_files() -> list[pathlib.Path]:
    # `artifact/` also stores immutable historical snapshots and external
    # repositories.  Those files can intentionally contain Python 2 code or
    # unresolved merge markers and are not part of the current import graph.
    return [
        path
        for root in CURRENT_IMPORT_ROOTS
        for path in sorted(root.rglob("*.py"))
        if "__pycache__" not in path.parts
    ]


def imported_roots(path: pathlib.Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    roots: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            roots.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            roots.add(node.module.split(".")[0])
    return roots


@pytest.mark.parametrize("path", python_files(), ids=lambda path: str(path.name))
def test_module_uses_the_single_import_root(path: pathlib.Path) -> None:
    roots = imported_roots(path)
    offending = roots & FORBIDDEN_ROOTS
    assert not offending, (
        f"{path.relative_to(ARTIFACT)} imports {sorted(offending)} directly; "
        "address artifact modules as `pact_artifact.<package>` and test helpers as `tests.<module>`"
    )


def test_no_module_reintroduces_the_repository_root_prefix() -> None:
    offenders = [
        str(path.relative_to(ARTIFACT))
        for path in python_files()
        if path != pathlib.Path(__file__).resolve()
        and "artifact" ".pact_artifact." in path.read_text(encoding="utf-8")
    ]
    assert not offenders, (
        f"{offenders} use the `artifact.pact_artifact.` prefix, which needs the repository root "
        "on sys.path; use `pact_artifact.<package>`"
    )


def test_pyproject_declares_exactly_one_import_root() -> None:
    text = (ARTIFACT.parent / "pyproject.toml").read_text(encoding="utf-8")
    assert 'pythonpath = ["artifact"]' in text, (
        "pyproject.toml must put exactly `artifact` on pythonpath; more entries "
        "reintroduce the ambiguity this test exists to prevent"
    )
