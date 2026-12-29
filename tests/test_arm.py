"""The rules that every arm shares, with a fake LLM and a fake database tool."""

from dataclasses import replace
from typing import Any

import pytest

from src.arms.arm import Arm, QueryFailed, Tool
from src.arms.llm import FakeLLM, Step, call_tool
from src.config import LLMConfig, load_config

CONFIG = load_config().llm
GOOD = {"answer": ["12"], "evidence_ids": ["company:12"], "abstained": False}


class FakeDatabase:
    def __init__(self) -> None:
        self.queries: list[str] = []

    def run(self, arguments: dict[str, Any]) -> str:
        self.queries.append(arguments["query"])
        if arguments["query"] == "bad":
            raise QueryFailed('relation "bad" does not exist')
        return "rows of " + str(arguments["query"])


def make(*steps: Step, config: LLMConfig = CONFIG) -> tuple[Arm, FakeLLM, FakeDatabase]:
    database, llm = FakeDatabase(), FakeLLM(steps)
    tool = Tool("query", "Run one query.", {"type": "object"}, database.run)
    return Arm("test", "The schema.", [tool], llm, config), llm, database


def query(text: str) -> Step:
    return call_tool("query", {"query": text})


def last_message(llm: FakeLLM) -> str:
    return str(llm.requests[-1].messages[-1]["content"])


def test_an_answer_has_every_field_in_the_spec() -> None:
    arm, llm, _ = make(query("a"), call_tool("answer", GOOD))
    answer = arm.answer("Which one?")
    assert answer.answer == ["12"]
    assert answer.evidence_ids == ["company:12"]
    assert answer.abstained is False
    assert answer.tokens.input > 0 and answer.tokens.output > 0
    assert 0 < answer.db_ms <= answer.total_ms
    assert "rows of a" in last_message(llm)


def test_model_effort_and_prompt_come_from_config() -> None:
    changed = replace(CONFIG, arm_model="m", effort="e", answer_prompt="Shared prompt.")
    arm, llm, _ = make(call_tool("answer", GOOD), config=changed)
    arm.answer("Which one?")
    request = llm.requests[0]
    assert (request.model, request.effort) == ("m", "e")
    assert request.max_output_tokens == CONFIG.max_output_tokens
    assert "Shared prompt." in request.system and "The schema." in request.system


def test_only_three_calls_reach_the_database() -> None:
    arm, llm, database = make(query("a"), query("b"), query("c"), query("d"))
    answer = arm.answer("Which one?")
    assert database.queries == ["a", "b", "c"]
    assert answer.answer == [] and not answer.abstained
    assert len(llm.requests) == 4


def test_calls_made_together_also_count() -> None:
    def four(request: Any) -> list[dict[str, Any]]:
        return [block for text in "abcd" for block in query(text)(request)]

    arm, llm, database = make(four, call_tool("answer", GOOD))
    assert arm.answer("Which one?").answer == ["12"]
    assert database.queries == ["a", "b", "c"]
    assert "No calls left" in last_message(llm)


def test_a_failed_query_returns_its_error_and_uses_one_call() -> None:
    arm, llm, database = make(query("bad"), query("a"), query("b"), query("c"))
    answer = arm.answer("Which one?")
    first_result = llm.requests[1].messages[-1]["content"][0]
    assert 'relation "bad" does not exist' in first_result["content"]
    assert first_result["is_error"] is True
    assert database.queries == ["bad", "a", "b"]
    assert [call.failed for call in answer.calls] == [True, False, False]


def test_an_unknown_tool_uses_one_call() -> None:
    arm, llm, _ = make(call_tool("guess", {}), call_tool("answer", GOOD))
    assert [call.failed for call in arm.answer("Which one?").calls] == [True]
    assert "guess" in last_message(llm)


def test_an_arm_can_say_not_in_the_data() -> None:
    arm, _, _ = make(call_tool("answer", {**GOOD, "answer": [], "abstained": True}))
    answer = arm.answer("Which one?")
    assert answer.abstained and answer.answer == []


@pytest.mark.parametrize("broken", [{}, {**GOOD, "answer": "12"}, {**GOOD, "abstained": "no"}])
def test_a_badly_formed_answer_can_be_corrected(broken: dict[str, Any]) -> None:
    arm, llm, _ = make(call_tool("answer", broken), call_tool("answer", GOOD))
    assert arm.answer("Which one?").answer == ["12"]
    assert "is_error" in last_message(llm)


def test_plain_text_is_kept_as_the_answer() -> None:
    arm, _, _ = make(lambda request: [{"type": "text", "text": "It is 12."}])
    assert arm.answer("Which one?").answer == ["It is 12."]
