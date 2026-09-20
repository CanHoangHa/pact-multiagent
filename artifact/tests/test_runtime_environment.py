from __future__ import annotations

import pytest

from pact_artifact.runtime_environment import (
    assert_image_dependency_boundary,
    assert_runtime_python_identity,
    runtime_python_version,
    runtime_python_identity,
)


def test_rejects_windows_wheel_origin():
    with pytest.raises(RuntimeError, match="Windows"):
        assert_image_dependency_boundary(
            {
                "python": "/workspace/.venv/bin/python",
                "platform": "linux",
                "sys_path": ["/workspace/artifact"],
                "package_origins": {"pyarrow": "C:/repo/.venv/Lib/site-packages/pyarrow"},
            }
        )


def test_accepts_image_baked_linux_origins():
    assert_image_dependency_boundary(
        {
            "python": "/workspace/.venv/bin/python",
            "platform": "linux",
            "sys_path": ["/workspace/artifact", "/workspace/.venv/lib/python3.12/site-packages"],
            "package_origins": {"pyarrow": "/workspace/.venv/lib/python3.12/site-packages/pyarrow"},
        }
    )


def test_runtime_python_identity_rejects_stale_recording():
    stale = {"implementation": "cpython", "version": "0.0.0"}
    with pytest.raises(ValueError, match="Python identity mismatch"):
        assert_runtime_python_identity(stale)


def test_runtime_python_identity_accepts_actual_interpreter():
    assert_runtime_python_identity(runtime_python_identity())


def test_runtime_python_identity_rejects_same_version_different_implementation():
    with pytest.raises(ValueError, match="Python identity mismatch"):
        assert_runtime_python_identity(
            {"implementation": "pypy", "version": runtime_python_version()}
        )


def test_runtime_report_observes_implementation():
    from pact_artifact.runtime_environment import runtime_report

    assert runtime_report()["python_implementation"] == runtime_python_identity()[
        "implementation"
    ]
