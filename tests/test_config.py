from pathlib import Path

import pytest

from src.config import CONFIG_PATH, load_config


def test_project_config_uses_the_spec_ports_and_time_limits() -> None:
    config = load_config()
    assert config.postgres.port == 5434
    assert (config.neo4j.http_port, config.neo4j.bolt_port) == (7474, 7687)
    assert config.postgres.arms_timeout_seconds == config.neo4j.arms_timeout_seconds == 30


def test_project_config_uses_the_spec_model_and_call_limit() -> None:
    llm = load_config().llm
    assert (llm.arm_model, llm.max_tool_calls) == ("claude-haiku-5-5", 3)
    assert (llm.effort, llm.max_result_characters) == ("medium", 12_000)
    assert "at most 3 tool calls" in llm.answer_prompt
    assert "Give only the ID for each company or insider, with no name." in llm.answer_prompt


@pytest.mark.parametrize("port", [5432, 5433])
@pytest.mark.parametrize("setting", ["port: 5434", "http_port: 7474", "bolt_port: 7687"])
def test_ports_of_the_other_project_are_refused(tmp_path: Path, setting: str, port: int) -> None:
    changed = tmp_path / "config.yaml"
    changed.write_text(CONFIG_PATH.read_text().replace(setting, f"{setting.split(':')[0]}: {port}"))
    with pytest.raises(ValueError, match=str(port)):
        load_config(changed)
