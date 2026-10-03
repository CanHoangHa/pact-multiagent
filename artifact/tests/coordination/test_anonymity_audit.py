from __future__ import annotations

import importlib.util
import zipfile
from pathlib import Path


def _module():
    path = Path(__file__).parents[3] / "reproduce" / "audit_anonymity.py"
    spec = importlib.util.spec_from_file_location("audit_anonymity", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_anonymity_audit_finds_host_paths_without_echoing_identity(tmp_path: Path):
    module = _module()
    private_path = "/" + "home/private-person/results.csv"
    (tmp_path / "report.json").write_text('{"path":"' + private_path + '"}')
    result = module.audit(tmp_path)
    assert result["status"] == "FAIL"
    assert result["findings"] == [{"path": "report.json", "finding": "posix_home"}]
    assert "private-person" not in str(result)


def test_anonymity_audit_recurses_into_zip(tmp_path: Path):
    module = _module()
    archive = tmp_path / "source.zip"
    with zipfile.ZipFile(archive, "w") as bundle:
        bundle.writestr("safe.json", '{"path":"artifact/results/rows.csv"}')
        bundle.writestr("nested.txt", "C:\\Users\\submitter\\work")
    result = module.audit(tmp_path)
    assert result["status"] == "FAIL"
    assert result["findings"] == [
        {"path": "source.zip!nested.txt", "finding": "windows_user_profile"}
    ]


def test_anonymity_audit_accepts_portable_placeholders(tmp_path: Path):
    module = _module()
    (tmp_path / "report.json").write_text(
        '{"source":"<HOST_PATH>","root":"${SOURCE_ROOT}","input":"artifact/results/rows.csv"}'
    )
    assert module.audit(tmp_path)["status"] == "PASS"
