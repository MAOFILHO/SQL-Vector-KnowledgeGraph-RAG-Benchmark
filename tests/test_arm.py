"""The rules that every arm shares, with a fake LLM and a fake database tool."""

import time
from collections.abc import Iterator
from dataclasses import replace
from typing import Any

import pytest

from src.arms.arm import Arm, QueryFailed, Result, Tool, finish, format_rows
from src.arms.llm import FakeLLM, Step, call_tool, stopped_at_the_limit
from src.config import LLMConfig, load_config

CONFIG = load_config().llm
GOOD = {"answer": ["12"], "evidence_ids": ["company:12"], "abstained": False}


class FakeDatabase:
    def __init__(self) -> None:
        self.queries: list[str] = []

    def run(self, arguments: dict[str, Any]) -> Result:
        self.queries.append(arguments["query"])
        if arguments["query"] == "bad":
            raise QueryFailed('relation "bad" does not exist')
        return Result("rows of " + arguments["query"], cut=arguments["query"] == "long", length=99)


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


@pytest.mark.parametrize(
    "unfinished",
    [
        [{"type": "thinking", "thinking": "Hmm", "signature": ""}],
        [{"type": "text", "text": "It is 1"}],
        [{"type": "tool_use", "id": "1", "name": "query", "input": {}}],
    ],
)
def test_a_reply_that_hit_the_token_limit_is_recorded_and_not_used(
    unfinished: list[dict[str, Any]],
) -> None:
    arm, _, database = make(query("a"), stopped_at_the_limit(unfinished))
    answer = arm.answer("Which one?")
    assert answer.reply_cut_off
    assert answer.answer == [] and not answer.abstained
    assert database.queries == ["a"]
    assert answer.tokens.output > 0


def test_a_normal_answer_is_not_marked_as_cut_off() -> None:
    arm, _, _ = make(call_tool("answer", GOOD))
    assert not arm.answer("Which one?").reply_cut_off


def test_each_call_records_if_its_result_was_cut_and_the_original_length() -> None:
    arm, _, _ = make(query("long"), query("a"), query("bad"), call_tool("answer", GOOD))
    calls = arm.answer("Which one?").calls
    assert [(c.result_cut, c.original_length) for c in calls[:2]] == [(True, 99), (False, 99)]
    assert not calls[2].result_cut and calls[2].original_length == len(calls[2].result)


def test_the_original_length_counts_the_rows_that_were_cut() -> None:
    rows = [["aaaa"], ["bbbb"], ["cccc"]]  # 5, then 9 for each row
    whole, cut = format_rows(["x"], rows, 32, 100), format_rows(["x"], rows, 31, 100)
    assert (whole.cut, whole.length, whole.length_at_least) == (False, 32, False)
    assert (cut.cut, cut.length, cut.length_at_least) == (True, 32, False)
    assert "cccc" in whole.text and "bbbb" in cut.text and "cccc" not in cut.text


def test_the_original_length_of_one_long_row_is_its_full_length() -> None:
    result = format_rows(["x"], [["a" * 100]], 50, 1_000)
    assert (result.cut, result.length, result.length_at_least) == (True, 5 + 1 + 104, False)


def test_measuring_stops_at_its_own_limit() -> None:
    def endless() -> Iterator[list[str]]:
        while True:
            yield ["aaaa"]

    result = format_rows(["x"], endless(), 32, 1_000)
    assert (result.cut, result.length, result.length_at_least) == (True, 1_000, True)


def failing_after(count: int) -> Iterator[list[str]]:
    yield from [["aaaa"]] * count
    raise QueryFailed("time limit")


def test_an_error_while_measuring_keeps_the_result() -> None:
    result = format_rows(["x"], failing_after(4), 32, 1_000)
    assert (result.cut, result.length, result.length_at_least) == (True, 41, True)
    assert result.text.count("aaaa") == 3


def test_an_error_before_the_cut_is_a_failed_query() -> None:
    with pytest.raises(QueryFailed):
        format_rows(["x"], failing_after(2), 32, 1_000)


def test_dropping_the_rest_of_a_cut_result_is_left_out_of_the_time() -> None:
    def slow() -> None:
        time.sleep(0.05)

    whole, cut = Result("a", cut=False, length=1), Result("a", cut=True, length=9)
    assert finish(whole, slow).measuring_ms == 0
    assert finish(cut, slow).measuring_ms >= 50


def test_time_spent_measuring_is_left_out_of_both_times() -> None:
    def slow_after_the_cut() -> Iterator[list[str]]:
        yield ["a" * 50]
        time.sleep(0.3)
        yield ["b"]

    tool = Tool("query", "", {}, lambda _: format_rows(["x"], slow_after_the_cut(), 32, 1_000))
    llm = FakeLLM([query("a"), call_tool("answer", GOOD)])
    answer = Arm("test", "", [tool], llm, CONFIG).answer("Which one?")
    assert answer.calls[0].measuring_ms >= 300
    assert answer.db_ms <= answer.total_ms < 200
