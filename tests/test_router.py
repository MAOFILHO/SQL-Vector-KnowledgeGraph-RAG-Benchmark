"""The router arm, with a fake LLM and three fake engines. tests/test_arms.py has the real ones."""

import time
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pytest

from src.arms.arm import Arm, Result, Tokens, Tool
from src.arms.llm import (
    FakeLLM,
    Reply,
    Request,
    Step,
    call_tool,
    most_input_tokens,
    stopped_at_the_limit,
)
from src.arms.router import Router
from src.attempts import Attempts, Question, run_attempts
from src.config import load_config

CONFIG = load_config().llm
DONE = call_tool("answer", {"answer": ["12"], "evidence_ids": ["company:12"], "abstained": False})
LONG = Result("x" * CONFIG.max_result_characters, cut=True, length=99_999)
OWN_TOOLS = {"sql": "run_sql", "vector": "search", "kg": "run_cypher"}


def engines(llm: Any, used: list[str]) -> list[Arm]:
    def tool(engine: str, name: str) -> Tool:
        def run(_: dict[str, Any]) -> Result:
            used.append(f"{engine}: {name}")
            return LONG

        return Tool(name, f"What {name} does.", {"type": "object"}, run)

    return [
        Arm(
            engine,
            f"The {engine} schema.",
            [tool(engine, own)] + ([tool(engine, "find")] if engine != "vector" else []),
            llm,
            CONFIG,
        )
        for engine, own in OWN_TOOLS.items()
    ]


def make(*steps: Step) -> tuple[Router, FakeLLM, list[str]]:
    llm, used = FakeLLM(steps), list[str]()
    return Router(engines(llm, used), llm, CONFIG), llm, used


def choose(*names: Any) -> Step:
    return call_tool("choose_engines", {"engines": list(names)})


def tool_names(request: Request) -> list[str]:
    return [tool["name"] for tool in request.tools]


@pytest.mark.parametrize("engine", OWN_TOOLS)
def test_with_one_engine_it_answers_exactly_as_that_arm_does(engine: str) -> None:
    query = call_tool(OWN_TOOLS[engine], {})
    router, llm, _ = make(choose(engine), query, DONE)
    answer = router.answer("Which one?")
    alone = FakeLLM([query, DONE])
    [arm] = [arm for arm in engines(alone, []) if arm.name == engine]
    expected = arm.answer("Which one?")
    assert llm.requests[1:] == alone.requests
    assert answer.answer == expected.answer == ["12"]
    assert answer.evidence_ids == expected.evidence_ids
    assert answer.routing and answer.routing.engines == [engine]


def test_the_choice_uses_the_same_model_and_sees_the_question_but_no_data_tool() -> None:
    router, llm, _ = make(choose("sql"), DONE)
    router.answer("Which one?")
    first, second = llm.requests
    for setting in ("model", "effort", "max_output_tokens", "messages"):
        assert getattr(first, setting) == getattr(second, setting)
    assert tool_names(first) == ["choose_engines"]


def test_three_calls_are_the_limit_for_all_engines_together() -> None:
    calls = [call_tool(name, {}) for name in ("run_sql", "search", "run_cypher", "run_sql")]
    router, llm, used = make(choose("kg", "sql", "vector"), *calls)
    answer = router.answer("Which one?")
    assert used == ["sql: run_sql", "vector: search", "kg: run_cypher"]
    assert len(answer.calls) == 3 and len(llm.requests) == 5
    assert answer.routing and answer.routing.engines == ["sql", "vector", "kg"]


def test_several_engines_come_with_all_their_schemas_and_tools() -> None:
    router, llm, used = make(
        choose("sql", "kg"), call_tool("kg_find", {}), call_tool("sql_find", {}), DONE
    )
    router.answer("Which one?")
    request = llm.requests[1]
    assert request.system.startswith(CONFIG.answer_prompt)
    assert "The sql schema." in request.system and "The kg schema." in request.system
    assert "The vector schema." not in request.system
    # The API refuses two tools with one name, so a shared name gets the name of its engine.
    assert tool_names(request) == ["run_sql", "sql_find", "run_cypher", "kg_find", "answer"]
    assert used == ["kg: find", "sql: find"]


@pytest.mark.parametrize(
    "no_choice",
    [
        choose(),
        choose("sql", "duckdb"),
        choose(["sql"]),
        call_tool("choose_engines", {}),
        call_tool("choose_engines", {"engines": "sql"}),
        call_tool("run_sql", {}),
        lambda _: [{"type": "text", "text": "Use sql."}],
        stopped_at_the_limit(choose("sql")(Request("", "", 0, "", [], []))),
    ],
)
def test_without_a_valid_choice_it_gets_all_engines_and_this_is_recorded(no_choice: Step) -> None:
    router, llm, _ = make(no_choice, DONE)
    answer = router.answer("Which one?")
    assert answer.routing and answer.routing.engines == []
    assert set(OWN_TOOLS.values()) < set(tool_names(llm.requests[1]))
    assert answer.answer == ["12"] and not answer.reply_cut_off


class SlowLLM:
    """Each reply takes 200 ms, says that 150 ms of it was waiting, and has its own token counts."""

    def __init__(self, steps: Sequence[Step]) -> None:
        self._steps = list(steps)

    def reply(self, request: Request) -> Reply:
        time.sleep(0.2)
        tokens = 10 ** len(self._steps)
        return Reply(self._steps.pop(0)(request), tokens, 2 * tokens, "slow", "end_turn", 150)


def test_the_tokens_and_time_of_the_choice_are_in_the_totals() -> None:
    llm = SlowLLM([choose("sql"), DONE])
    answer = Router(engines(llm, []), llm, CONFIG).answer("Which one?")
    assert answer.routing
    assert answer.routing.tokens == Tokens(100, 200)
    assert answer.tokens == Tokens(110, 220)
    # 200 ms for each reply, less the 150 ms of waiting for a busy API.
    assert 50 <= answer.routing.ms < 200
    assert 100 <= answer.total_ms < 400
    assert answer.api_waiting_ms == 300


def test_the_choice_is_saved_with_the_attempt(tmp_path: Path) -> None:
    path = tmp_path / "attempts.jsonl"
    router, _, _ = make(choose("kg", "vector"), DONE)
    done = run_attempts([Question("q1", "Which one?", ["12"])], [router], 1, Attempts(path))
    [saved] = Attempts(path).all()
    assert [saved] == done and saved.arm == "router"
    assert saved.answer.routing and saved.answer.routing.engines == ["vector", "kg"]


def test_the_highest_cost_counts_the_choice_and_all_engines() -> None:
    query = call_tool("run_sql", {})
    router, llm, _ = make(choose("sql", "vector", "kg"), query, query, query, DONE)
    highest = router.highest_tokens("Which one?")
    router.answer("Which one?")
    assert len(highest) == len(llm.requests) == 5
    for most, request in zip(highest, llm.requests, strict=True):
        assert most.input >= most_input_tokens(request)
        assert most.output == CONFIG.max_output_tokens
