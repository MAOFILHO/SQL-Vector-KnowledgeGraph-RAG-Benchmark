from pathlib import Path

import pytest

from src.config import CONFIG_PATH, load_config


def test_project_config_uses_the_spec_port() -> None:
    assert load_config().postgres.port == 5434


@pytest.mark.parametrize("port", [5432, 5433])
def test_ports_of_the_other_project_are_refused(tmp_path: Path, port: int) -> None:
    changed = tmp_path / "config.yaml"
    changed.write_text(CONFIG_PATH.read_text().replace("port: 5434", f"port: {port}"))
    with pytest.raises(ValueError, match=str(port)):
        load_config(changed)
