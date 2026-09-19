from __future__ import annotations

import importlib.util
import json
from argparse import Namespace
from pathlib import Path

import pytest


REPO_ROOT = Path(__file__).resolve().parents[3]


def _load_run_slice():
    spec = importlib.util.spec_from_file_location(
        "run_slice_provenance_test", REPO_ROOT / "artifact" / "scripts" / "run_slice.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


run_slice = _load_run_slice()
CHECKSUM = "a" * 64


def _args(tmp_path: Path, **overrides):
    values = {
        "cell_plan_lock": None,
        "cell_plan_family": None,
        "provenance_ledger": None,
        "run_id": "primary-run",
        "output": str(tmp_path / "primary.csv"),
        "journal": str(tmp_path / "primary.journal.jsonl"),
    }
    values.update(overrides)
    return Namespace(**values)


def _lock(tmp_path: Path, **overrides):
    payload = {
        "schema_version": "cell-plan-lock-1",
        "cell_plan_id": "primary-v5",
        "cell_plan_family": "primary_gamma",
        "cell_plan_checksum": CHECKSUM,
        "run_id": "primary-run",
        "output": str(tmp_path / "primary.csv"),
        "journal": str(tmp_path / "primary.journal.jsonl"),
        "gamma_values": [1.0],
        "method_ids": ["independent_choice"],
        "manifest_ids": ["m-1"],
        "execution_revision": "exec-v5",
        "trace_schema_version": "2.0.0",
    }
    payload.update(overrides)
    path = tmp_path / "cell-plan-lock.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


def test_lock_requires_a_single_gamma_for_primary(tmp_path):
    path = _lock(tmp_path, gamma_values=[0.25, 1.0])
    with pytest.raises(ValueError, match="exactly one gamma"):
        run_slice._load_cell_plan_lock(_args(tmp_path, cell_plan_lock=str(path)))


def test_lock_binds_run_output_journal_and_family(tmp_path):
    path = _lock(tmp_path)
    args = _args(tmp_path, cell_plan_lock=str(path), cell_plan_family="primary_gamma")
    lock = run_slice._load_cell_plan_lock(args)
    assert run_slice._lock_binding(args, lock)["cell_plan_family"] == "primary_gamma"

    with pytest.raises(ValueError, match="run-id"):
        run_slice._lock_binding(
            _args(tmp_path, cell_plan_lock=str(path), run_id="old-run"), lock
        )
    with pytest.raises(ValueError, match="family"):
        run_slice._lock_binding(
            _args(tmp_path, cell_plan_lock=str(path), cell_plan_family="preregistered_sensitivity"),
            lock,
        )


def test_ledger_blocks_superseded_run_even_before_resume(tmp_path):
    ledger = tmp_path / "provenance.json"
    ledger.write_text(
        json.dumps(
            {
                "runs": [
                    {
                        "run_id": "old-run",
                        "artifact_status": "superseded",
                        "analysis_eligibility": "audit_only",
                        "resume_eligible": False,
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="blocked by provenance ledger"):
        run_slice._reject_ledger_run(
            _args(tmp_path, run_id="old-run", provenance_ledger=str(ledger))
        )


def test_duplicate_cell_fails_before_any_runner_call(monkeypatch, tmp_path):
    manifest = type("Manifest", (), {"episode_id": "m-1", "checksum": lambda self: CHECKSUM})()
    episode = object()
    spec = type("Spec", (), {"gamma": 1.0, "seed_slot": 0, "repetition_index": 0})()
    planned = [
        (manifest, episode, "independent_choice", tmp_path / "one.jsonl", spec),
        (manifest, episode, "independent_choice", tmp_path / "two.jsonl", spec),
    ]
    monkeypatch.setattr(run_slice, "iter_execution_plan", lambda args: iter(planned))
    args = _args(tmp_path)
    args.runs_root = str(tmp_path / "runs")
    with pytest.raises(ValueError, match="duplicate execution cell"):
        run_slice._preflight_streaming_plan(args)


def test_locked_resume_rejects_trace_without_new_identity():
    first = type("Event", (), {"schema_version": "1.1.0", "metadata": {}})()
    lock = {
        "trace_schema_version": "2.0.0",
        "execution_revision": "exec-v5",
    }
    with pytest.raises(ValueError, match="schema_version"):
        run_slice._validate_trace_lock_identity(first, lock)


def test_cli_exposes_lock_family_and_ledger(tmp_path):
    manifest = tmp_path / "manifest.json"
    manifest.write_text("{}", encoding="utf-8")
    args = run_slice.parse_args(
        [
            "--manifest",
            str(manifest),
            "--protocol",
            "runtime_protocol_v5.yaml",
            "--cell-plan-lock",
            "primary.lock.json",
            "--cell-plan-family",
            "primary_gamma",
            "--provenance-ledger",
            "supersession.json",
        ]
    )
    assert args.cell_plan_lock == "primary.lock.json"
    assert args.cell_plan_family == "primary_gamma"
    assert args.provenance_ledger == "supersession.json"


def test_nested_official_lock_schema_is_normalized(tmp_path):
    flat_path = _lock(tmp_path)
    flat = json.loads(flat_path.read_text(encoding="utf-8"))
    nested = {
        "schema": "pact.cell-plan-lock/v1",
        "lock_version": 1,
        "evidence_class": "pilot",
        "cell_plan": {
            key: flat[key]
            for key in (
                "cell_plan_id",
                "cell_plan_family",
                "cell_plan_checksum",
                "gamma_values",
                "method_ids",
                "manifest_ids",
            )
        },
        "execution": {
            key: flat[key]
            for key in (
                "run_id",
                "output",
                "journal",
                "execution_revision",
                "trace_schema_version",
            )
        },
    }
    path = tmp_path / "nested-lock.json"
    path.write_text(json.dumps(nested), encoding="utf-8")
    loaded = run_slice._load_cell_plan_lock(
        _args(tmp_path, cell_plan_lock=str(path))
    )
    assert loaded["schema_version"] == "pact.cell-plan-lock/v1"
    assert loaded["cell_plan_family"] == "primary_gamma"


def test_schema_2_runner_identity_requires_complete_environment():
    with pytest.raises(ValueError, match="environment identity"):
        run_slice._runner_identity(
            {
                "trace_schema_version": "2.0.0",
                "execution_revision": "exec",
            }
        )
