"""Checks for the image/host dependency boundary."""

from __future__ import annotations

from importlib import metadata
from pathlib import Path
import sys
import sysconfig
from typing import Any, Mapping


def runtime_python_version() -> str:
    """Return the interpreter version that is actually executing this process."""

    return sys.version.split()[0]


def runtime_python_identity() -> dict[str, str]:
    """Return interpreter identity observed from this running process."""

    return {
        "implementation": str(sys.implementation.name),
        "version": runtime_python_version(),
    }


def assert_runtime_python_identity(expected: Mapping[str, Any]) -> None:
    """Reject execution metadata that differs from the running interpreter.

    The expected values are release requirements; the observed values always
    come from ``sys.implementation`` and ``sys.version`` in this process.
    """

    if not isinstance(expected, Mapping):
        raise ValueError("execution identity requires implementation and version")
    expected_implementation = expected.get("implementation")
    expected_version = expected.get("version")
    if (
        not isinstance(expected_implementation, str)
        or not expected_implementation.strip()
        or not isinstance(expected_version, str)
        or not expected_version.strip()
    ):
        raise ValueError("execution identity requires implementation and version")
    actual = runtime_python_identity()
    if (
        expected_implementation != actual["implementation"]
        or expected_version != actual["version"]
    ):
        raise ValueError(
            "runtime Python identity mismatch: "
            f"recorded={dict(expected)!r}, actual={actual!r}"
        )


def runtime_report() -> dict[str, Any]:
    """Describe dependency origins without adding them to scientific identity."""

    origins: dict[str, str | None] = {}
    for package in ("pact-multiagent", "PyYAML", "highspy", "pyarrow"):
        try:
            distribution = metadata.distribution(package)
            origins[package] = str(distribution.locate_file(""))
        except metadata.PackageNotFoundError:
            origins[package] = None
    return {
        "python": sys.executable,
        "python_version": runtime_python_version(),
        "python_implementation": str(sys.implementation.name),
        "platform": sys.platform,
        "purelib": sysconfig.get_paths().get("purelib"),
        "platlib": sysconfig.get_paths().get("platlib"),
        "package_origins": origins,
        "sys_path": [str(path) for path in sys.path],
    }


def assert_image_dependency_boundary(report: dict[str, Any] | None = None) -> None:
    """Reject visible Windows wheels or host virtualenv sources."""

    report = report or runtime_report()
    values = [str(report.get("python", "")), *report.get("sys_path", [])]
    values.extend(value or "" for value in report.get("package_origins", {}).values())
    lowered = "\n".join(values).lower().replace("\\", "/")
    if (
        "/scripts/" in lowered
        or "win_amd64" in lowered
        or ".pyd" in lowered
        or "c:/" in lowered
        or "d:/" in lowered
    ):
        raise RuntimeError("host Windows virtualenv/wheel is visible in Linux runtime")
    if "/.venv/" in lowered and str(report.get("platform", "")).startswith("linux"):
        # The image's own /workspace/.venv is valid; host checkout venvs are not.
        for value in values:
            normalized = value.lower().replace("\\", "/")
            if "/.venv/" in normalized and not normalized.startswith("/workspace/.venv/"):
                raise RuntimeError("host .venv is visible in Linux runtime")


__all__ = [
    "assert_image_dependency_boundary",
    "assert_runtime_python_identity",
    "runtime_python_identity",
    "runtime_python_version",
    "runtime_report",
]
