"""Paid runs, with a fake LLM in place of the real one. Only the money rules are real."""

import json
from collections.abc import Sequence
from dataclasses import replace
from decimal import Decimal
from pathlib import Path
from typing import Any

import httpx2
import pytest

from src.arms.arm import Arm, Result, Tokens, Tool
from src.arms.llm import FakeLLM, Reply, Request, Step, call_tool, most_input_tokens
from src.attempts import Attempts, Question, run_attempts
from src.config import Config, load_config
from src.paid import CallLimitReached, Claude, EstimateTooHigh, MissingKey, PaidRun, read_key
from src.spending import Part, PaidCallsStopped, Spending, SpendingLimitReached

CONFIG = load_config()
HAIKU = CONFIG.llm.arm_model
GOOD = {"answer": ["1"], "evidence_ids": [], "abstained": False}
QUESTIONS = [Question(f"q{n}", f"Question {n}?", ["1"]) for n in (1, 2, 3)]
REQUEST = Request(HAIKU, "medium", 16_000, "System.", [{"role": "user", "content": "Hi"}], [])
ARMS = ("sql", "vector", "kg", "router")


class Billed:
    """An LLM that answers at once, and is billed the same number of output tokens each time."""

    def __init__(self, output_tokens: int = 1_000) -> None:
        self.output_tokens = output_tokens
        self.requests: list[Request] = []

    def reply(self, request: Request) -> Reply:
        self.requests.append(request)
        content = call_tool("answer", GOOD)(request)
        return Reply(content, 0, self.output_tokens, "fake", "end_turn")


def limited_to(usd: str) -> Config:
    return replace(CONFIG, spending=replace(CONFIG.spending, max_spend_usd=Decimal(usd)))


def paid_run(path: Path, llm: Any, config: Config = CONFIG, max_calls: int | None = None) -> PaidRun:
    saved = Spending(path / "spending.jsonl", config.spending)
    return PaidRun(config, saved, Part.TUNING, llm, max_calls)


def four_arms(paid: PaidRun, config: Config = CONFIG) -> list[Arm]:
    tool = Tool("query", "", {"type": "object"}, lambda _: Result("rows", cut=False, length=4))
    return [Arm(name, "The schema.", [tool], paid, config.llm) for name in ARMS]


def saved_arms(path: Path) -> list[tuple[str, str]]:
    return [(a.question_id, a.arm) for a in Attempts(path / "attempts.jsonl").all()]


def ask(
    path: Path, paid: PaidRun, config: Config = CONFIG, questions: Sequence[Question] = QUESTIONS
) -> None:
    arms = four_arms(paid, config)
    run_attempts(questions, arms, 1, Attempts(path / "attempts.jsonl"), paid)


def test_the_real_cost_of_each_call_is_added_to_the_total(tmp_path: Path) -> None:
    paid_run(tmp_path, Billed(output_tokens=16_000)).reply(REQUEST)
    paid_run(tmp_path, Billed(output_tokens=4_000)).reply(REQUEST)  # after a restart
    assert Spending(tmp_path / "spending.jsonl", CONFIG.spending).spent() == Decimal("0.01")


def test_no_call_is_sent_if_its_highest_cost_does_not_fit(tmp_path: Path) -> None:
    llm = Billed()
    with pytest.raises(SpendingLimitReached):
        paid_run(tmp_path, llm, limited_to("0.008")).reply(REQUEST)  # the output alone
    assert llm.requests == []
    paid_run(tmp_path, llm, limited_to("0.0085")).reply(REQUEST)
    assert len(llm.requests) == 1


def test_a_call_with_an_unknown_result_keeps_its_highest_cost(tmp_path: Path) -> None:
    def broken(request: Request) -> list[dict[str, Any]]:
        raise ConnectionError("the reply never came")

    paid = paid_run(tmp_path, FakeLLM([broken]))
    with pytest.raises(ConnectionError):
        paid.reply(REQUEST)
    assert Spending(tmp_path / "spending.jsonl", CONFIG.spending).spent() >= Decimal("0.008")


def test_the_highest_input_counts_everything_that_is_sent() -> None:
    earlier = {"role": "assistant", "content": [{"type": "thinking", "thinking": ""}]}
    longer = replace(REQUEST, system="é" * 5_000)
    with_reply = replace(REQUEST, messages=[*REQUEST.messages, earlier])
    with_tool = replace(REQUEST, tools=[{"name": "t", "description": "d" * 3_000}])
    base = most_input_tokens(REQUEST)
    assert most_input_tokens(longer) >= base + 9_000  # bytes, not characters
    assert most_input_tokens(with_reply) >= base + 16_000  # hidden thinking is billed as input
    assert most_input_tokens(with_tool) >= base + 3_000


def test_the_highest_cost_of_an_answer_allows_for_every_call_and_full_results() -> None:
    def query(_: Request) -> list[dict[str, Any]]:
        return [{"type": "tool_use", "id": "x", "name": "query", "input": {}}]

    steps: list[Step] = [query, query, query, call_tool("answer", GOOD)]
    llm = FakeLLM(steps)
    full = Result("x" * CONFIG.llm.max_result_characters, cut=True, length=99_999)
    arm = Arm("test", "The schema.", [Tool("query", "", {}, lambda _: full)], llm, CONFIG.llm)
    highest = arm.highest_tokens("Which one?")
    arm.answer("Which one?")
    assert len(highest) == len(llm.requests) == 4
    for most, request in zip(highest, llm.requests, strict=True):
        assert most.input >= most_input_tokens(request)
        assert most.output == CONFIG.llm.max_output_tokens


def test_the_spending_limit_never_splits_the_arms_of_one_question(tmp_path: Path) -> None:
    llm = Billed(output_tokens=16_000)
    config = limited_to("0.25")
    with pytest.raises(SpendingLimitReached, match="q2|q3"):
        ask(tmp_path, paid_run(tmp_path, llm, config), config)
    answered = {question for question, _ in saved_arms(tmp_path)}
    assert 1 <= len(answered) < 3
    assert saved_arms(tmp_path) == [(q, arm) for q in sorted(answered) for arm in ARMS]
    # One more call would have fitted. It was the whole group that did not.
    assert Spending(tmp_path / "spending.jsonl", config.spending).left() > Decimal("0.05")


def test_only_the_unsaved_answers_of_a_group_must_fit(tmp_path: Path) -> None:
    with pytest.raises(CallLimitReached):
        ask(tmp_path, paid_run(tmp_path, Billed(), max_calls=3), questions=QUESTIONS[:1])
    paid = paid_run(tmp_path, Billed())
    arms = four_arms(paid)
    one = paid.highest_cost([arms[3].highest_tokens(QUESTIONS[0].text)])
    spent = Spending(tmp_path / "spending.jsonl", CONFIG.spending).spent()
    config = limited_to(str(spent + one))
    ask(tmp_path, paid_run(tmp_path, Billed(), config), config, QUESTIONS[:1])
    assert [arm for _, arm in saved_arms(tmp_path)] == list(ARMS)


def test_a_run_whose_estimate_does_not_fit_stops_before_the_first_call(tmp_path: Path) -> None:
    llm, config = Billed(), limited_to("0.005")  # 12 answers are expected to cost $0.0073
    with pytest.raises(EstimateTooHigh, match="max_spend_usd") as stopped:
        ask(tmp_path, paid_run(tmp_path, llm, config), config)
    assert "$0.0073" in str(stopped.value) and "$0.005" in str(stopped.value)
    assert llm.requests == []


def test_a_run_with_everything_saved_costs_nothing(tmp_path: Path) -> None:
    ask(tmp_path, paid_run(tmp_path, Billed()))
    llm, nothing_left = Billed(), limited_to("0")
    ask(tmp_path, paid_run(tmp_path, llm, nothing_left), nothing_left)
    assert llm.requests == []


def test_a_run_can_stop_after_a_number_of_calls_and_report_their_cost(tmp_path: Path) -> None:
    llm = Billed(output_tokens=2_000)  # $0.001 per call
    with pytest.raises(CallLimitReached) as stopped:
        ask(tmp_path, paid_run(tmp_path, llm, max_calls=10))
    assert len(llm.requests) == 10
    assert len(saved_arms(tmp_path)) == 10
    assert "10 paid calls" in str(stopped.value)
    assert "$0.0010 per call" in str(stopped.value)
    ask(tmp_path, paid_run(tmp_path, llm))
    assert len(llm.requests) == 12  # going on pays only for what is missing


def test_every_kind_of_stop_can_be_caught_together() -> None:
    for kind in (SpendingLimitReached, CallLimitReached, EstimateTooHigh):
        assert issubclass(kind, PaidCallsStopped)


# The API key and the real client. Its requests go to a fake server inside the test.


def test_the_key_comes_only_from_the_env_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "wrong")
    monkeypatch.setenv("BENCH_ANTHROPIC_API_KEY", "wrong too")
    env = tmp_path / ".env"
    with pytest.raises(MissingKey, match="BENCH_ANTHROPIC_API_KEY"):
        read_key(env)
    for content in ("", "ANTHROPIC_API_KEY=wrong\n", "BENCH_ANTHROPIC_API_KEY=\n", "#BENCH_ANTHROPIC_API_KEY=x"):
        env.write_text(content)
        with pytest.raises(MissingKey):
            read_key(env)
    env.write_text("ANTHROPIC_API_KEY=wrong\nBENCH_ANTHROPIC_API_KEY = 'right'\n")
    assert read_key(env) == "right"


REPLY = {
    "id": "msg_1",
    "type": "message",
    "role": "assistant",
    "model": "claude-haiku-5-5",
    "content": [
        {"type": "thinking", "thinking": "", "signature": "abc"},
        {"type": "tool_use", "id": "t1", "name": "answer", "input": GOOD},
    ],
    "stop_reason": "tool_use",
    "stop_sequence": None,
    "usage": {
        "input_tokens": 1_000,
        "cache_creation_input_tokens": 20,
        "cache_read_input_tokens": 3,
        "output_tokens": 500,
        "output_tokens_details": {"thinking_tokens": 400},
    },
}


class Server:
    def __init__(self, status: int = 200) -> None:
        self.status = status
        self.received: list[httpx2.Request] = []

    def client(self) -> httpx2.Client:
        def respond(request: httpx2.Request) -> httpx2.Response:
            self.received.append(request)
            error = {"type": "error", "error": {"type": "x", "message": "no"}}
            return httpx2.Response(self.status, json=REPLY if self.status == 200 else error)

        return httpx2.Client(transport=httpx2.MockTransport(respond))


def test_the_real_client_uses_the_given_key_and_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "wrong")
    monkeypatch.setenv("ANTHROPIC_AUTH_TOKEN", "wrong")
    monkeypatch.setenv("ANTHROPIC_BASE_URL", "https://wrong.example")
    server = Server()
    reply = Claude("right", server.client()).reply(REQUEST)
    [sent] = server.received
    assert sent.url.host == "api.anthropic.com"
    assert "right" in str(sent.headers.multi_items()) and "wrong" not in str(sent.headers.multi_items())
    body = json.loads(sent.content)
    assert (body["model"], body["max_tokens"]) == (HAIKU, 16_000)
    assert body["output_config"] == {"effort": "medium"}
    assert body["inference_geo"] == "global"  # "us" would cost 1.1 times the price in config
    assert "temperature" not in body
    assert (reply.input_tokens, reply.output_tokens) == (1_023, 500)  # thinking is in the 500
    assert reply.content == REPLY["content"]
    assert (reply.model, reply.stop_reason) == ("claude-haiku-5-5", "tool_use")


@pytest.mark.parametrize(("status", "counts"), [(429, False), (529, False), (400, False), (500, True)])
def test_a_refused_call_is_free_and_never_sent_twice(
    tmp_path: Path, status: int, counts: bool
) -> None:
    server = Server(status)
    paid = paid_run(tmp_path, Claude("right", server.client()))
    with pytest.raises(Exception, match=str(status)):
        paid.reply(REQUEST)
    assert len(server.received) == 1
    spent = Spending(tmp_path / "spending.jsonl", CONFIG.spending).spent()
    assert (spent > 0) is counts  # after a server error we cannot know, so it counts
