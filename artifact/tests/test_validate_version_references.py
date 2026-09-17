from __future__ import annotations

from pathlib import Path

from scripts.validate_version_references import validate


def _write_operational_docs(root: Path, release: str) -> None:
    for relative in (
        Path("docs/HANDOFF.md"),
        Path("docs/PLAN.md"),
        Path("artifact/DATA.md"),
    ):
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"Operational release: `{release}`\n", encoding="utf-8")


def test_validator_accepts_current_operational_release(tmp_path):
    _write_operational_docs(
        tmp_path, "artifact/interaction_graph_v3/workload_revision_v3"
    )

    assert validate(tmp_path) == []


def test_validator_reports_v2_operational_pointer(tmp_path):
    _write_operational_docs(
        tmp_path, "artifact/interaction_graph_v2/workload_revision_v2"
    )

    findings = validate(tmp_path)

    assert any("interaction_graph_v2/workload_revision_v2" in item for item in findings)


def test_validator_allows_historical_v2_evidence(tmp_path):
    _write_operational_docs(
        tmp_path, "artifact/interaction_graph_v3/workload_revision_v3"
    )
    path = tmp_path / "artifact/DATA.md"
    path.write_text(
        "The v2 release remains blocked and is preserved as audit evidence.\n"
        "Current release: artifact/interaction_graph_v3/workload_revision_v3\n",
        encoding="utf-8",
    )

    assert validate(tmp_path) == []
