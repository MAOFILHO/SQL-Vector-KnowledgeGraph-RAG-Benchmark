"""Paid runs, with a fake LLM in place of the real one. Only the money rules are real."""

import json
import time
from collections.abc import Callable, Sequence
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
from src.paid import (
    CallLimitReached,
    Claude,
    EstimateTooHigh,
    MissingKey,
    NotBilled,
    PaidRun,
    read_key,
)
from src.spending import (
    PaidCallsStopped,
    Part,
    Spending,
    SpendingLimitReached,
    SpendingRecordIncomplete,
)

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


def never(_: float) -> None:
    raise AssertionError("this test should not wait")


def paid_run(
    path: Path,
    llm: Any,
    config: Config = CONFIG,
    max_calls: int | None = None,
    sleep: Callable[[float], None] = never,
) -> PaidRun:
    saved = Spending(path / "spending.jsonl", config.spending)
    return PaidRun(config, saved, Part.TUNING, llm, max_calls, sleep)


def spent(path: Path) -> Decimal:
    return Spending(path / "spending.jsonl", CONFIG.spending).spent()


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
    for kind in (
        SpendingLimitReached,
        CallLimitReached,
        EstimateTooHigh,
        NotBilled,
        SpendingRecordIncomplete,
    ):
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


Response = tuple[int, dict[str, str], dict[str, Any]]  # status, headers, the `error` fields
OK: Response = (200, {}, {})


def refusal(status: int, headers: dict[str, str] | None = None, **error: Any) -> Response:
    return status, headers or {}, {"type": "x", "message": "no", **error}


class Server:
    """Gives these responses in turn, and then the last one again and again."""

    def __init__(self, *responses: Response) -> None:
        self.responses = responses or (OK,)
        self.received: list[httpx2.Request] = []

    def client(self) -> httpx2.Client:
        def respond(request: httpx2.Request) -> httpx2.Response:
            turn = min(len(self.received), len(self.responses) - 1)
            self.received.append(request)
            status, headers, error = self.responses[turn]
            body = REPLY if status == 200 else {"type": "error", "error": error}
            return httpx2.Response(status, json=body, headers=headers)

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


def test_a_refused_call_that_waiting_cannot_help_is_free_and_not_repeated(tmp_path: Path) -> None:
    server = Server(refusal(400))
    with pytest.raises(NotBilled, match="400"):
        paid_run(tmp_path, Claude("right", server.client())).reply(REQUEST)
    assert len(server.received) == 1
    assert spent(tmp_path) == 0


# A busy API


@pytest.mark.parametrize("status", [429, 529])
def test_a_busy_api_is_asked_again_and_only_the_real_reply_costs_money(
    tmp_path: Path, status: int
) -> None:
    waits: list[float] = []
    server = Server(refusal(status), refusal(status), OK)
    paid = paid_run(tmp_path, Claude("right", server.client()), max_calls=1, sleep=waits.append)
    assert paid.reply(REQUEST).output_tokens == 500
    assert len(server.received) == 3
    assert waits == [5, 10]
    assert spent(tmp_path) == Decimal("0.0003523")  # one call: 1,023 in and 500 out
    assert "1 paid calls" in paid.report()


def test_it_gives_up_after_five_retries_with_longer_waits(tmp_path: Path) -> None:
    waits: list[float] = []
    server = Server(refusal(529))
    paid = paid_run(tmp_path, Claude("right", server.client()), sleep=waits.append)
    with pytest.raises(NotBilled, match="still busy after 5 retries"):
        paid.reply(REQUEST)
    assert len(server.received) == 6
    assert waits == [5, 10, 20, 40, 80]
    assert spent(tmp_path) == 0


def test_it_waits_at_least_as_long_as_the_api_asks(tmp_path: Path) -> None:
    waits: list[float] = []
    asks = (refusal(429, {"retry-after": seconds}) for seconds in ("30", "1", "nonsense"))
    paid = paid_run(tmp_path, Claude("right", Server(*asks, OK).client()), sleep=waits.append)
    paid.reply(REQUEST)
    assert waits == [30, 10, 20]


@pytest.mark.parametrize(
    "response",
    [
        refusal(429, details={"error_code": "enforced_spend_limit_reached"}),
        refusal(429, {"retry-after": "3600"}),
        refusal(529, {"x-should-retry": "false"}),
    ],
)
def test_it_stops_at_once_when_a_short_wait_cannot_help(tmp_path: Path, response: Response) -> None:
    server = Server(response)
    with pytest.raises(NotBilled):
        paid_run(tmp_path, Claude("right", server.client())).reply(REQUEST)
    assert len(server.received) == 1
    assert spent(tmp_path) == 0


@pytest.mark.parametrize(
    "response", [refusal(500), refusal(504), refusal(408), refusal(429, type="timeout_error")]
)
def test_an_unknown_result_is_not_repeated_and_keeps_its_highest_cost(
    tmp_path: Path, response: Response
) -> None:
    server = Server(response)
    with pytest.raises(Exception, match=str(response[0])):
        paid_run(tmp_path, Claude("right", server.client())).reply(REQUEST)
    assert len(server.received) == 1
    assert spent(tmp_path) >= Decimal("0.008")


def test_a_timeout_is_not_repeated_and_keeps_its_highest_cost(tmp_path: Path) -> None:
    received = []

    def too_slow(request: httpx2.Request) -> httpx2.Response:
        received.append(request)
        raise httpx2.ReadTimeout("too slow", request=request)

    client = httpx2.Client(transport=httpx2.MockTransport(too_slow))
    with pytest.raises(Exception, match="timed out"):
        paid_run(tmp_path, Claude("right", client)).reply(REQUEST)
    assert len(received) == 1
    assert spent(tmp_path) >= Decimal("0.008")


def test_waiting_for_the_api_is_saved_but_in_no_time_of_the_arm(tmp_path: Path) -> None:
    server = Server(refusal(529), refusal(529), OK)
    client = Claude("right", server.client())
    paid = paid_run(tmp_path, client, sleep=lambda _: time.sleep(0.3))
    arm = four_arms(paid)[0]
    [attempt] = run_attempts(QUESTIONS[:1], [arm], 1, Attempts(tmp_path / "attempts.jsonl"), paid)
    assert attempt.answer.api_waiting_ms >= 600
    assert attempt.answer.total_ms < 300
    assert Attempts(tmp_path / "attempts.jsonl").all() == [attempt]


# A spending record that does not cover the saved answers


def test_paid_answers_are_saved_with_their_cost(tmp_path: Path) -> None:
    ask(tmp_path, paid_run(tmp_path, Billed(output_tokens=2_000)))
    costs = [Decimal(a.paid_usd) for a in Attempts(tmp_path / "attempts.jsonl").all()]
    assert costs == [Decimal("0.001")] * 12


@pytest.mark.parametrize("damage", ["missing", "empty", "older"])
def test_no_paid_call_if_the_record_does_not_cover_the_saved_answers(
    tmp_path: Path, damage: str
) -> None:
    ask(tmp_path, paid_run(tmp_path, Billed()), questions=QUESTIONS[:1])
    record = tmp_path / "spending.jsonl"
    older = b"".join(record.read_bytes().splitlines(keepends=True)[:3])  # one call of four
    if damage == "missing":
        record.unlink()
    else:
        record.write_bytes(older if damage == "older" else b"")
    llm = Billed()
    for _ in range(2):  # trying again does not help
        with pytest.raises(SpendingRecordIncomplete, match="spending.jsonl"):
            ask(tmp_path, paid_run(tmp_path, llm))
    with pytest.raises(SpendingRecordIncomplete):  # nor does a batch for the judge
        Spending(record, CONFIG.spending).reserve(Part.TEST_JUDGE, HAIKU, [Tokens(1, 1)], batch=True)
    assert llm.requests == []


def test_answers_saved_in_any_file_count_once(tmp_path: Path) -> None:
    ask(tmp_path, paid_run(tmp_path, Billed()))
    (tmp_path / "attempts").mkdir()
    (tmp_path / "attempts" / "copy.jsonl").write_bytes((tmp_path / "attempts.jsonl").read_bytes())
    paid_run(tmp_path, Billed()).reply(REQUEST)  # a copy of the answers is no problem
    other = {"question_id": "q9", "paid_usd": "1"}
    (tmp_path / "attempts" / "other.jsonl").write_text(json.dumps(other) + "\n")
    with pytest.raises(SpendingRecordIncomplete):
        paid_run(tmp_path, Billed()).reply(REQUEST)


def test_free_answers_need_no_spending_record(tmp_path: Path) -> None:
    free = [Arm("sql", "", [], Billed(), CONFIG.llm)]
    run_attempts(QUESTIONS, free, 1, Attempts(tmp_path / "attempts.jsonl"))
    paid_run(tmp_path, Billed()).reply(REQUEST)
