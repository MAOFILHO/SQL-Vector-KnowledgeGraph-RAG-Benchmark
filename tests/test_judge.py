"""The LLM judge, with a fake batch service. No call is real, and only the money rules are."""

import json
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import httpx2
import pytest

from src.arms.arm import Answer, Tokens
from src.arms.llm import BatchResult, Reply, Request, SentBatch
from src.attempts import Attempt
from src.config import Config, load_config
from src.paid import ClaudeBatches, EstimateTooHigh, NotBilled
from src.score.judge import (
    WRITTEN,
    Item,
    Judge,
    MeaningQuestion,
    Verdict,
    Verdicts,
    WrittenAnswer,
    items_to_judge,
)
from src.spending import (
    PaidCallsStopped,
    Part,
    Spending,
    SpendingLimitReached,
    SpendingRecordIncomplete,
)

CONFIG = load_config()
NOW = datetime(2026, 12, 30, 12, tzinfo=UTC)
QUESTION = MeaningQuestion(
    "m1",
    "Why did the plant close?",
    "A flood, and a strike in May.",
    ["at least two of: a flood; a strike; a fire"],
    ["that the strike was in May"],
    ["The plant closed after a flood.", "A strike followed in May."],
)
TEXTS = {"c1": "Acme | 10-K\nThe flood closed the plant.", "company:7": "Acme is a company."}


def attempt(
    text: str = "A flood and a strike.",
    evidence: tuple[str, ...] = ("c1",),
    arm: str = "vector",
    run: int = 1,
    question_id: str = "m1",
    **other: Any,
) -> Attempt:
    answer = Answer([text] if text else [], list(evidence), False, Tokens(1, 1), 1, 1, "x", False, [])
    return Attempt(question_id, arm, run, None, replace(answer, **other))


def items(*attempts: Attempt, written: tuple[WrittenAnswer, ...] = (), config: Config = CONFIG) -> list[Item]:
    return items_to_judge(config, [QUESTION], attempts, written, TEXTS)


def many(count: int) -> list[Item]:
    return items(*(attempt(run=run) for run in range(1, count + 1)))


def says(correct: bool = True, supported: bool = True, **reply: Any) -> Reply:
    text = json.dumps({"reason": "Because.", "correct": correct, "supported": supported})
    return replace(Reply([{"type": "text", "text": text}], 2_000, 500, "judge", "end_turn"), **reply)


class FakeBatches:
    """Keeps the batches it gets, as Anthropic does, so it outlives a restart of the judge."""

    def __init__(self, decide: Callable[[Request], Reply | None] = lambda _: says()) -> None:
        self.decide = decide
        self.batches: dict[str, dict[str, Request]] = {}
        self.fail_before: Exception | None = None
        self.fail_after: Exception | None = None  # the batch arrives, but its ID gets lost
        self.stop_waiting = False

    def send(self, requests: dict[str, Request]) -> str:
        if self.fail_before:
            raise self.fail_before
        batch_id = f"batch-{len(self.batches) + 1}"
        self.batches[batch_id] = requests
        if self.fail_after:
            raise self.fail_after
        return batch_id

    def ended(self, batch_id: str) -> bool:
        if self.stop_waiting:
            raise KeyboardInterrupt
        return True

    def results(self, batch_id: str) -> list[BatchResult]:
        found = [self._result(id_, request) for id_, request in self.batches[batch_id].items()]
        return found[::-1]  # the real ones come in any order too

    def _result(self, id_: str, request: Request) -> BatchResult:
        reply = self.decide(request)
        return BatchResult(id_, reply, "" if reply else "expired")

    def sent_since(self, time: datetime) -> list[SentBatch]:
        return [SentBatch(id_, NOW, len(requests)) for id_, requests in self.batches.items()]

    @property
    def sizes(self) -> list[int]:
        return [len(requests) for requests in self.batches.values()]


def spending(path: Path, config: Config = CONFIG) -> Spending:
    return Spending(path / "spending.jsonl", config.spending)


def verdicts(path: Path) -> Verdicts:
    return Verdicts(path / "verdicts/round.jsonl")


def judge(
    path: Path, batches: FakeBatches, config: Config = CONFIG, later: timedelta = timedelta()
) -> Judge:
    """A new one each time, as after a restart."""
    return Judge(
        config,
        batches,
        verdicts(path),
        spending(path, config),
        sleep=lambda _: None,
        now=lambda: NOW + later,
    )


def verdict_on(path: Path, item: Item, reply: Reply) -> Verdict:
    judge(path, FakeBatches(lambda _: reply)).run([item])
    found = verdicts(path).find(item)
    assert found is not None
    return found


# --- what the judge sees ---


def test_the_judge_sees_only_what_it_needs() -> None:
    [item] = items(attempt(evidence=("c1", "company:7", "made-up-id")))
    [message] = item.request.messages
    for text in (
        QUESTION.text,
        QUESTION.gold_in_words,
        *QUESTION.must_include,
        *QUESTION.optional,
        *QUESTION.passages,
        "A flood and a strike.",
        *TEXTS.values(),
    ):
        assert text in message["content"]
    everything = json.dumps([item.request.system, item.request.messages])
    for hidden in ("vector", "m1", "c1", "company:7", "made-up-id"):
        assert hidden not in everything


def test_two_arms_with_the_same_answer_look_the_same_to_the_judge() -> None:
    first, second = items(attempt(arm="sql"), attempt(arm="kg"))
    assert first.request == second.request
    assert first.request_id != second.request_id
    assert "sql" not in first.request_id + first.answer_id


def test_the_judge_uses_its_own_model_and_is_told_the_rule() -> None:
    [item] = items(attempt(), config=replace(CONFIG, judge_model="another-model"))
    assert item.request.model == "another-model"
    prompt = " ".join(item.request.system.split())
    for rule in ('"at least two of"', '"either one is enough"', "in any wording", "never needed", "contradicts"):
        assert rule in prompt


def test_the_judge_gets_meaning_questions_only() -> None:
    assert [i.question_id for i in items(attempt(question_id="lookup-1"), attempt())] == ["m1"]
    with pytest.raises(ValueError, match="Code scores it"):
        MeaningQuestion.from_row({"question_id": "t1", "type": "text + links"})


def test_a_long_list_of_cited_passages_is_never_sent_in_full() -> None:
    texts = {f"c{n}": f"Passage {n}." for n in range(50)}
    [item] = items_to_judge(CONFIG, [QUESTION], [attempt(evidence=tuple(texts))], [], texts)
    assert (item.evidence_cited, item.evidence_sent) == (50, 20)
    assert "Passage 19." in str(item.request.messages) and "Passage 20." not in str(item.request.messages)


def test_an_answer_that_abstained_or_was_cut_off_is_described_to_the_judge() -> None:
    abstained, cut_off = items(attempt("", abstained=True), attempt("Half an", reply_cut_off=True))
    assert "does not hold the answer" in abstained.answer
    assert "No answer" in cut_off.answer and "Half an" not in str(cut_off.request)


# --- verdicts ---


def test_a_correct_answer_with_real_proof_is_supported(tmp_path: Path) -> None:
    found = verdict_on(tmp_path, items(attempt())[0], says())
    assert (found.correct, found.supported, found.reason) == (True, True, "Because.")


@pytest.mark.parametrize("evidence", [(), ("made-up-id",)])
def test_without_a_cited_passage_an_answer_stays_correct_but_has_no_proof(
    tmp_path: Path, evidence: tuple[str, ...]
) -> None:
    found = verdict_on(tmp_path, items(attempt(evidence=evidence))[0], says(supported=True))
    assert (found.correct, found.supported) == (True, False)


def test_passages_that_do_not_support_a_correct_answer_are_no_proof(tmp_path: Path) -> None:
    found = verdict_on(tmp_path, items(attempt())[0], says(supported=False))
    assert (found.correct, found.supported) == (True, False)


def test_a_wrong_answer_has_no_word_on_proof(tmp_path: Path) -> None:
    found = verdict_on(tmp_path, items(attempt())[0], says(correct=False))
    assert (found.correct, found.supported) == (False, None)


def test_written_answers_are_judged_and_clearly_labelled(tmp_path: Path) -> None:
    found = items(attempt(), written=(WrittenAnswer("m1", "A fire."),))
    judge(tmp_path, FakeBatches()).run(found)
    saved = [verdicts(tmp_path).find(item) for item in found]
    assert [(v.arm, v.written_to_check) for v in saved if v] == [("vector", False), (WRITTEN, True)]
    assert WRITTEN in verdicts(tmp_path).path.read_text()


@pytest.mark.parametrize(
    "reply",
    [
        says(stop_reason="max_tokens"),
        says(stop_reason="refusal"),
        says(content=[{"type": "text", "text": "Yes!"}]),
        says(content=[{"type": "text", "text": '{"reason": "", "correct": "yes", "supported": true}'}]),
    ],
)
def test_a_reply_that_cannot_be_used_is_paid_for_but_is_no_verdict(
    tmp_path: Path, reply: Reply
) -> None:
    [item] = items(attempt())
    batches = FakeBatches(lambda _: reply)
    judge(tmp_path, batches).run([item])
    assert batches.sizes == [1]  # it is not asked again in the same run
    assert verdicts(tmp_path).find(item) is None
    assert spending(tmp_path).spent() == Decimal("0.0045")
    batches.decide = lambda _: says()
    judge(tmp_path, batches).run([item])
    assert verdicts(tmp_path).find(item) is not None
    assert spending(tmp_path).spent() == Decimal("0.0090")


# --- money ---


def test_each_verdict_holds_its_cost_and_the_total_holds_them_all(tmp_path: Path) -> None:
    found = many(3)
    judge(tmp_path, FakeBatches()).run(found)
    # 2,000 tokens in at $1 and 500 out at $5 per million: the batch price.
    assert [v.paid_usd for i in found if (v := verdicts(tmp_path).find(i))] == ["0.0045"] * 3
    now = spending(tmp_path)
    assert (now.spent(), now.held()) == (Decimal("0.0135"), Decimal(0))
    [batch] = now.reservations()
    assert (batch.part, batch.model, batch.batch) == (Part.DEVELOPMENT_JUDGE, CONFIG.judge_model, True)
    now.check_record()


def test_a_batch_whose_highest_cost_does_not_fit_is_not_sent(tmp_path: Path) -> None:
    batches, found = FakeBatches(), many(2)
    # The replies of two answers alone can cost 2 x 8,000 x $5 per million = $0.08.
    little = replace(CONFIG, spending=replace(CONFIG.spending, max_spend_usd=Decimal("0.08")))
    with pytest.raises(SpendingLimitReached):
        judge(tmp_path, batches, little).run(found)
    assert batches.batches == {}
    assert spending(tmp_path).spent() == 0
    enough = replace(CONFIG, spending=replace(CONFIG.spending, max_spend_usd=Decimal("0.12")))
    judge(tmp_path, batches, enough).run(found)
    assert batches.sizes == [2]


def test_nothing_is_sent_if_the_expected_cost_of_all_answers_does_not_fit(tmp_path: Path) -> None:
    batches = FakeBatches()
    config = replace(
        CONFIG,
        judge=replace(CONFIG.judge, most_in_a_batch=1),
        spending=replace(CONFIG.spending, max_spend_usd=Decimal("0.1")),
    )
    with pytest.raises(EstimateTooHigh):  # 30 x $0.0045 = $0.135, although the first ones fit
        judge(tmp_path, batches, config).run(many(30))
    assert batches.batches == {}


def test_many_answers_go_in_several_batches(tmp_path: Path) -> None:
    batches, found = FakeBatches(), many(95)
    judge(tmp_path, batches).run(found)
    assert batches.sizes == [40, 40, 15]
    assert verdicts(tmp_path).missing(found) == []


def test_it_can_stop_after_a_first_batch_of_10_and_go_on_later(tmp_path: Path) -> None:
    batches, found = FakeBatches(), many(32)
    first = judge(tmp_path, batches)
    first.run(found, max_calls=10)
    assert batches.sizes == [10]
    assert "judged 10 answers for $0.045" in first.report() and "$0.0045 per answer" in first.report()
    judge(tmp_path, batches).run(found)
    assert batches.sizes == [10, 22]


# --- restarts ---


def test_a_restart_collects_a_sent_batch_and_does_not_pay_again(tmp_path: Path) -> None:
    batches, found = FakeBatches(), many(12)
    batches.stop_waiting = True
    with pytest.raises(KeyboardInterrupt):
        judge(tmp_path, batches).run(found, max_calls=10)
    assert spending(tmp_path).held() > 0
    batches.stop_waiting = False
    judge(tmp_path, batches).run(found, max_calls=10)  # the same command: still only 10
    assert batches.sizes == [10]
    assert len(verdicts(tmp_path).missing(found)) == 2
    assert spending(tmp_path).spent() == Decimal("0.045")


def test_a_run_with_every_verdict_saved_sends_nothing(tmp_path: Path) -> None:
    batches, found = FakeBatches(), many(3)
    judge(tmp_path, batches).run(found)
    judge(tmp_path, batches).run(found)
    assert batches.sizes == [3]


def test_a_crash_between_two_saved_verdicts_loses_and_repeats_nothing(tmp_path: Path) -> None:
    batches, found = FakeBatches(), many(3)
    judge(tmp_path, batches).run(found)
    path = verdicts(tmp_path).path
    lines = path.read_bytes().splitlines(keepends=True)
    path.write_bytes(b"".join(lines[:3]) + lines[3][:20])  # one verdict, and half of the next
    judge(tmp_path, batches).run(found)
    assert batches.sizes == [3]
    assert verdicts(tmp_path).missing(found) == []
    assert spending(tmp_path).spent() == Decimal("0.0135")


@pytest.mark.parametrize("error", [TimeoutError(), ConnectionError()])
def test_a_batch_whose_id_got_lost_is_found_again(tmp_path: Path, error: Exception) -> None:
    batches, found = FakeBatches(), many(3)
    batches.batches["of someone else"] = {f"x{n}": found[0].request for n in range(3)}
    batches.fail_after = error
    with pytest.raises(type(error)):
        judge(tmp_path, batches).run(found)
    assert spending(tmp_path).held() > 0
    batches.fail_after = None
    judge(tmp_path, batches).run(found)
    assert batches.sizes == [3, 3]
    assert verdicts(tmp_path).missing(found) == []
    assert spending(tmp_path).spent() == Decimal("0.0135")


def test_a_lost_batch_is_sent_again_only_if_the_owner_says_so_and_stays_in_the_total(
    tmp_path: Path,
) -> None:
    batches, found = FakeBatches(), many(3)
    batches.fail_before = ConnectionError()
    with pytest.raises(ConnectionError):
        judge(tmp_path, batches).run(found)
    batches.fail_before = None
    held = spending(tmp_path).held()
    for later in (timedelta(minutes=1), timedelta(days=1)):
        with pytest.raises(PaidCallsStopped, match="--send-again"):
            judge(tmp_path, batches, later=later).run(found)
    assert batches.batches == {}
    judge(tmp_path, batches).run(found, send_again=True)
    assert batches.sizes == [3]
    assert held > Decimal("0.12")  # the replies alone: 3 x 8,000 x $5 per million
    assert spending(tmp_path).spent() == held + Decimal("0.0135")


def test_a_written_answer_added_above_the_others_is_the_only_one_judged(tmp_path: Path) -> None:
    batches = FakeBatches()
    old = tuple(WrittenAnswer("m1", f"Snow {n}.") for n in range(4))
    judge(tmp_path, batches).run(items(written=old))
    judge(tmp_path, batches).run(items(written=(WrittenAnswer("m1", "Hail."), *old)))
    assert batches.sizes == [4, 1]


def test_a_missing_spending_record_stops_the_run_with_a_clear_message(tmp_path: Path) -> None:
    batches, found = FakeBatches(), many(3)
    batches.stop_waiting = True
    with pytest.raises(KeyboardInterrupt):
        judge(tmp_path, batches).run(found)
    batches.stop_waiting = False
    (tmp_path / "spending.jsonl").unlink()
    for _ in range(2):
        with pytest.raises(SpendingRecordIncomplete, match="backup"):
            judge(tmp_path, batches).run(many(5))
    assert batches.sizes == [3]


def test_a_refused_batch_costs_nothing_and_can_be_sent_later(tmp_path: Path) -> None:
    batches, found = FakeBatches(), many(3)
    batches.fail_before = NotBilled("no")
    with pytest.raises(NotBilled):
        judge(tmp_path, batches).run(found)
    assert spending(tmp_path).spent() == 0
    batches.fail_before = None
    judge(tmp_path, batches).run(found)
    assert batches.sizes == [3]


def test_answers_that_the_api_did_not_judge_are_free_and_sent_again(tmp_path: Path) -> None:
    batches, found = FakeBatches(lambda _: None), many(2)
    judge(tmp_path, batches).run(found)
    assert spending(tmp_path).spent() == 0
    batches.decide = lambda _: says()
    judge(tmp_path, batches).run(found)
    assert batches.sizes == [2, 2]


def test_a_new_judge_prompt_asks_for_new_verdicts(tmp_path: Path) -> None:
    batches = FakeBatches()
    judge(tmp_path, batches).run(items(attempt()))
    changed = replace(CONFIG, judge=replace(CONFIG.judge, prompt="Another prompt."))
    after = items(attempt(), config=changed)
    judge(tmp_path, batches, changed).run(after)
    assert batches.sizes == [1, 1]
    assert after[0].answer_id == items(attempt())[0].answer_id  # the owner's score still fits it


# --- the real client, with a fake server ---


def test_the_real_client_sends_and_reads_a_batch() -> None:
    received: list[httpx2.Request] = []
    host = "https://api.anthropic.com/v1/messages/batches"
    counts = {"processing": 0, "succeeded": 1, "errored": 1, "canceled": 0, "expired": 0}
    batch = {
        "id": "msgbatch_1",
        "type": "message_batch",
        "processing_status": "ended",
        "request_counts": counts,
        "created_at": "2026-12-30T12:00:00Z",
        "expires_at": "2026-12-31T12:00:00Z",
        "ended_at": "2026-12-30T12:10:00Z",
        "archived_at": None,
        "cancel_initiated_at": None,
        "results_url": f"{host}/msgbatch_1/results",
    }
    message = {
        "id": "msg_1",
        "type": "message",
        "role": "assistant",
        "model": "claude-sonnet-5-6",
        "content": [{"type": "text", "text": "{}"}],
        "stop_reason": "end_turn",
        "stop_sequence": None,
        "usage": {"input_tokens": 7, "output_tokens": 5},
    }
    error = {"type": "error", "error": {"type": "invalid_request_error", "message": "bad"}}
    results = [
        {"custom_id": "b", "result": {"type": "errored", "error": error}},
        {"custom_id": "a", "result": {"type": "succeeded", "message": message}},
    ]

    def respond(request: httpx2.Request) -> httpx2.Response:
        received.append(request)
        path = request.url.path
        if path.endswith("/results"):
            return httpx2.Response(200, text="".join(json.dumps(r) + "\n" for r in results))
        if request.method == "GET" and path.endswith("/batches"):
            page = {"data": [batch], "has_more": False, "first_id": None, "last_id": None}
            return httpx2.Response(200, json=page)
        return httpx2.Response(200, json=batch)

    client = ClaudeBatches("right", httpx2.Client(transport=httpx2.MockTransport(respond)))
    [item] = items(attempt())
    assert client.send({"a": item.request, "b": item.request}) == "msgbatch_1"
    sent = json.loads(received[0].content)["requests"]
    assert (received[0].method, str(received[0].url)) == ("POST", host)
    assert [request["custom_id"] for request in sent] == ["a", "b"]
    params = sent[0]["params"]
    assert (params["model"], params["max_tokens"]) == (CONFIG.judge_model, 8_000)
    assert params["output_config"]["effort"] == "medium"
    assert params["output_config"]["format"]["type"] == "json_schema"
    assert "tools" not in params
    assert client.ended("msgbatch_1")
    bad, good = client.results("msgbatch_1")
    assert (bad.reply, bad.error) == (None, "errored: bad")
    assert good.reply == Reply([{"type": "text", "text": "{}"}], 7, 5, "claude-sonnet-5-6", "end_turn")
    [listed] = client.sent_since(NOW)
    assert (listed.batch_id, listed.requests) == ("msgbatch_1", 2)
    assert client.sent_since(NOW + timedelta(seconds=1)) == []


def test_the_real_client_tells_a_refused_batch_from_an_unknown_result() -> None:
    def client(status: int) -> ClaudeBatches:
        body = {"type": "error", "error": {"type": "x", "message": "no"}}
        transport = httpx2.MockTransport(lambda _: httpx2.Response(status, json=body))
        return ClaudeBatches("right", httpx2.Client(transport=transport))

    [item] = items(attempt())
    with pytest.raises(NotBilled):
        client(400).send({"a": item.request})
    with pytest.raises(Exception, match="500") as unknown:
        client(500).send({"a": item.request})
    assert not isinstance(unknown.value, NotBilled)
