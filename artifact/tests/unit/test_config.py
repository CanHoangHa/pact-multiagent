from pathlib import Path

import pytest

from pact_artifact.pact.config import load_config


def test_load_config_reads_yaml_mapping() -> None:
    config = load_config(Path("artifact/configs/experiments/pilot.yaml"))

    assert config["experiment"]["name"] == "pilot"
    assert config["agent_counts"] == [4, 8]


def test_load_config_rejects_non_mapping_root(tmp_path) -> None:
    path = tmp_path / "invalid.yaml"
    path.write_text("- not\n- a\n- mapping\n")

    with pytest.raises(ValueError, match="root must be a mapping"):
        load_config(path)
