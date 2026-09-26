from __future__ import annotations

import os
from pathlib import Path
import subprocess
import sys
import tempfile

from pact_artifact.analysis import analyze, read_episode_rows
from pact_artifact.coordination.execution_context import (
    create_verified_execution_context,
    load_active_release,
)
from pact_artifact.golden import create_golden_vertical_slice


REPO_ROOT = Path(__file__).resolve().parents[3]
SMOKE_RELEASE = REPO_ROOT / "artifact" / "configs" / "golden_active_v5" / "release.json"


def test_golden_wiring_smoke_is_explicitly_one_registered_cell():
    binding = load_active_release(SMOKE_RELEASE, repo_root=REPO_ROOT)
    keys = binding.lock.payload["cell_plan"]["cell_keys"]
    assert len(keys) == 1
    assert keys[0]["method_id"] == "independent_choice"
    assert binding.release.payload["release_lifecycle"] == "development_rehearsal"


def test_golden_vertical_slice_runs_active_path_through_primary_analysis():
    with tempfile.TemporaryDirectory(
        prefix=".golden-vertical-", dir=REPO_ROOT / "artifact" / "results"
    ) as temporary:
        root = Path(temporary)
        materialized = create_golden_vertical_slice(root, repo_root=REPO_ROOT)
        release_path = Path(materialized["release_path"])
        manifest_path = root / "manifests" / "golden-active-v5-0001.json"
        binding = load_active_release(release_path, repo_root=REPO_ROOT)
        context = create_verified_execution_context(binding, [manifest_path])
        expected_methods = set(binding.protocol.primary_methods)
        assert len(context.authorized_cells) > 1
        assert {cell.method_id for cell in context.authorized_cells} == expected_methods

        output = root / "episode.csv"
        runs_root = root / "runs"
        pythonpath = os.environ.get("PYTHONPATH", "")
        subprocess_env = {
            **os.environ,
            "PYTHONPATH": os.pathsep.join(
                item for item in (str(REPO_ROOT / "artifact"), pythonpath) if item
            ),
        }
        completed = subprocess.run(
            [
                sys.executable,
                str(REPO_ROOT / "artifact" / "scripts" / "run_slice.py"),
                "--release",
                str(release_path),
                "--manifest",
                str(manifest_path),
                "--methods",
                "primary",
                "--pilot-blinded",
                "--resume",
                "--run-id",
                "golden-vertical-active-v5-test",
                "--runs-root",
                str(runs_root),
                "--output",
                str(output),
            ],
            cwd=REPO_ROOT,
            env=subprocess_env,
            capture_output=True,
            text=True,
            check=False,
        )
        assert completed.returncode == 0, completed.stderr
        rows = read_episode_rows([output])
        assert {row["method"] for row in rows} == expected_methods
        assert {row["protocol_checksum"] for row in rows} == {
            binding.protocol.checksum
        }
        assert {row["method_registry_checksum"] for row in rows} == {
            binding.lock.payload["cell_plan"]["provenance"]["method_registry_checksum"]
        }
        ilp_rows = [row for row in rows if row["method"] == "ilp"]
        assert ilp_rows
        assert all(
            str(row["solver_is_exact"]).lower() == "true"
            and str(row["solver_solution_verified"]).lower() == "true"
            and str(row["solver_optimality_proven"]).lower() == "true"
            for row in ilp_rows
        )

        summary = analyze(
            rows,
            protocol=binding.protocol,
            analysis_scope="PRIMARY",
            allow_nonconfirmatory=True,
        )
        assert summary["provenance"]["expected_methods"] == list(
            binding.protocol.primary_methods
        )
        assert summary["provenance"]["observed_methods"] == sorted(expected_methods)
        assert summary["primary"]["reference"] == "independent_choice"
        assert summary["primary"]["episode_count"] > 0
        assert {row["method"] for row in rows} >= {"pact", "ilp", "independent_choice"}
        assert summary["analysis_scope"] == "PRIMARY"
