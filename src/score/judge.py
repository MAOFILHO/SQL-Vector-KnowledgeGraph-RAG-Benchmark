"""The LLM judge. It scores the answers to meaning questions, always in batches.

Every step is saved before the next one: the batch before it is sent, its ID, and each verdict. So
a restart collects a batch that was already sent, and does not pay for it again.
"""

import hashlib
import json
import os
import time
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

from src.arms.arm import Answer, Tokens
from src.arms.llm import Batches, Reply, Request, most_input_tokens
from src.attempts import Attempt
from src.config import Config
from src.estimate import cost_per_judge_call
from src.load.normalise import Facts
from src.load.sentences import sentences
from src.paid import EstimateTooHigh, NotBilled, when_not_busy
from src.score.correct import MEANING
from src.spending import PaidCallsStopped, Part, Spending, cost, dollars

WRITTEN = "written to check the judge"  # in place of the name of an arm
POLL_SECONDS = 30
CLOCKS_DIFFER = timedelta(hours=1)  # at most, between this computer and Anthropic

VERDICT_SCHEMA = {
    "type": "object",
    "properties": {
        "reason": {"type": "string"},  # first, so that it is written before the decisions
        "correct": {"type": "boolean"},
        "supported": {"type": "boolean"},
    },
    "required": ["reason", "correct", "supported"],
    "additionalProperties": False,
}


@dataclass(frozen=True)
class MeaningQuestion:
    question_id: str
    text: str
    gold_in_words: str
    must_include: list[str]
    optional: list[str]
    passages: list[str]  # they prove the gold answer

    @classmethod
    def from_row(cls, row: Mapping[str, Any]) -> "MeaningQuestion":
        if row["type"] != MEANING:
            raise ValueError(f"{row['question_id']} is a {row['type']} question. Code scores it.")
        return cls(**{name: row[name] for name in cls.__dataclass_fields__})


@dataclass(frozen=True)
class WrittenAnswer:
    """A wrong or incomplete answer, written to see whether the judge rejects it."""

    question_id: str
    answer: str
    evidence_ids: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class Item:
    """One answer to judge. The judge gets the `request` only, which does not name the arm."""

    request_id: str  # a new prompt or a new answer gives a new ID
    question_id: str
    arm: str
    run: int
    written_to_check: bool  # it never counts in the score of an arm
    answer: str
    evidence_cited: int
    evidence_sent: int  # passages that exist, up to the limit
    request: Request

    @property
    def answer_id(self) -> str:
        """Stays the same when the judge's prompt changes, and does not show the arm."""
        return _hash([self.question_id, self.arm, self.run, self.answer])[:12]


@dataclass(frozen=True)
class Verdict:
    request_id: str
    question_id: str
    arm: str
    run: int
    written_to_check: bool
    answer: str
    evidence_cited: int
    evidence_sent: int
    correct: bool | None  # None: the reply could not be used. See `problem`
    supported: bool | None  # by the cited passages. None: the answer is not correct
    reason: str
    problem: str
    model: str
    paid_usd: str = "0"  # its real cost, exact. `Spending` checks its own total against these


def evidence_texts(facts: Facts) -> dict[str, str]:
    """The text behind every evidence ID that an arm can cite."""
    texts = {sentence.passage_id: sentence.text for sentence in sentences(facts)}
    return texts | {chunk.chunk_id: chunk.text for chunk in facts.chunks}


def items_to_judge(
    config: Config,
    questions: Sequence[MeaningQuestion],
    attempts: Iterable[Attempt],
    written: Iterable[WrittenAnswer],
    texts: Mapping[str, str],
) -> list[Item]:
    """The answers to these questions, in the order they were given. Others are for code."""
    asked = {question.question_id: question for question in questions}
    found = []
    for attempt in attempts:
        if question := asked.get(attempt.question_id):
            answer = attempt.answer
            shown = _in_words(answer)
            ids = answer.evidence_ids
            found.append(_item(config, question, attempt.arm, attempt.run, shown, ids, texts))
    for number, extra in enumerate(written, 1):
        question = asked[extra.question_id]
        found.append(
            _item(config, question, WRITTEN, number, extra.answer, extra.evidence_ids, texts)
        )
    return found


def _in_words(answer: Answer) -> str:
    if answer.abstained:
        return "(This answer says that the dataset does not hold the answer.)"
    text = "\n".join(item for item in answer.answer if item.strip())
    return "(No answer was given.)" if answer.reply_cut_off or not text else text


def _item(
    config: Config,
    question: MeaningQuestion,
    arm: str,
    run: int,
    answer: str,
    evidence_ids: Sequence[str],
    texts: Mapping[str, str],
) -> Item:
    cited = list(dict.fromkeys(id_.strip() for id_ in evidence_ids))
    evidence = [texts[id_] for id_ in cited if id_ in texts][: config.judge.most_passages]
    request = Request(
        model=config.judge_model,
        effort=config.judge.effort,
        max_output_tokens=config.judge.max_output_tokens,
        system=config.judge.prompt,
        messages=[{"role": "user", "content": _message(question, answer, evidence)}],
        tools=[],
        output_schema=VERDICT_SCHEMA,
    )
    return Item(
        # The number of a written answer changes when a line is added above it, so it is left out.
        request_id=_hash(
            [question.question_id, arm, None if arm == WRITTEN else run, asdict(request)]
        )[:32],
        question_id=question.question_id,
        arm=arm,
        run=run,
        written_to_check=arm == WRITTEN,
        answer=answer,
        evidence_cited=len(cited),
        evidence_sent=len(evidence),
        request=request,
    )


def _message(question: MeaningQuestion, answer: str, evidence: Sequence[str]) -> str:
    def points(items: Sequence[str]) -> str:
        return "\n".join(f"- {item}" for item in items) or "(none)"

    parts = {
        "question": question.text,
        "passage": "\n\n".join(question.passages),
        "right_answer": question.gold_in_words,
        "must_include": points(question.must_include),
        "optional": points(question.optional),
        "answer_to_check": answer,
        "cited_evidence": "\n\n".join(evidence) or "(none)",
    }
    return "\n\n".join(f"<{name}>\n{text}\n</{name}>" for name, text in parts.items())


def _hash(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


@dataclass
class OpenBatch:
    """A batch whose verdicts are not all saved yet."""

    key: str
    reservation: str | None  # None: it is free
    started: datetime
    items: list[dict[str, Any]]  # what a verdict copies from its `Item`
    batch_id: str | None = None  # None: it is not known whether it was sent


class Verdicts:
    """The verdicts and batches of one file, one JSON line each."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self._verdicts: dict[str, Verdict] = {}
        self._open: dict[str, OpenBatch] = {}
        self._batch_ids: set[str] = set()
        if path.exists():
            content = path.read_bytes()
            whole = content.rfind(b"\n") + 1
            if whole < len(content):  # a crash while saving left half a line
                os.truncate(path, whole)
            for line in content[:whole].splitlines():
                self._add(json.loads(line))

    def find(self, item: Item) -> Verdict | None:
        return self._verdicts.get(item.request_id)

    def missing(self, items: Iterable[Item]) -> list[Item]:
        return [item for item in items if self.find(item) is None]

    def open_batches(self) -> list[OpenBatch]:
        return list(self._open.values())

    def batch_ids(self) -> set[str]:
        return set(self._batch_ids)

    def save(self, event: str, **entry: Any) -> None:
        line = {"event": event, **entry}
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="utf-8") as file:
            file.write(json.dumps(line, ensure_ascii=False) + "\n")
            file.flush()
            os.fsync(file.fileno())
        self._add(line)

    def _add(self, line: Mapping[str, Any]) -> None:
        entry = {key: value for key, value in line.items() if key != "event"}
        match line["event"]:
            case "sending":
                started = datetime.fromisoformat(entry["started"])
                self._open[entry["key"]] = OpenBatch(**{**entry, "started": started})
            case "sent":
                self._open[entry["key"]].batch_id = entry["batch_id"]
                self._batch_ids.add(entry["batch_id"])
            case "verdict":
                verdict = Verdict(**entry)
                if verdict.correct is not None:
                    self._verdicts[verdict.request_id] = verdict
            case "closed":  # collected, or never sent
                del self._open[entry["key"]]
            case other:
                raise ValueError(f"{self.path} has an unknown line: {other}")


class Judge:
    def __init__(
        self,
        config: Config,
        batches: Batches,
        verdicts: Verdicts,
        spending: Spending | None,  # None: the judge is a pretend one, and free
        part: Part = Part.DEVELOPMENT_JUDGE,
        sleep: Callable[[float], None] = time.sleep,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._config = config
        self._batches = batches
        self._verdicts = verdicts
        self._spending = spending
        self._part = part
        self._sleep = sleep
        self._now = now
        self._calls = 0
        self._paid = Decimal(0)

    def run(
        self, items: Sequence[Item], max_calls: int | None = None, send_again: bool = False
    ) -> None:
        """Judge what has no verdict yet, but at most `max_calls` answers.

        A batch from an earlier run is collected first, and counts in `max_calls`. If Anthropic
        does not list it, the run stops. With `send_again`, which is for the owner to decide, its
        answers are sent once more, and its highest cost stays in the total.
        """
        collected = 0
        for batch in self._verdicts.open_batches():
            if self._was_sent(batch):
                collected += len(batch.items)
                self._collect(batch)
            elif send_again:
                self._verdicts.save("closed", key=batch.key)  # not settled: it may be billed
            else:
                raise PaidCallsStopped(
                    f"An earlier run lost its connection while it was sending a batch of "
                    f"{len(batch.items)} answers, and Anthropic does not list that batch. Nothing "
                    "was sent now. Wait 10 minutes and start again, because the list can be late. "
                    "If the message stays the same, ask the owner. --send-again sends the answers "
                    "once more, and the highest cost of the lost batch stays in the total."
                )
        # Decided once. An answer whose verdict fails is not paid for again in the same run.
        to_send = self._verdicts.missing(items)
        if max_calls is not None:
            to_send = to_send[: max(max_calls - collected, 0)]
        self._check_estimate(len(to_send))
        size = self._config.judge.most_in_a_batch
        for start in range(0, len(to_send), size):
            self._collect(self._send(to_send[start : start + size]))

    def report(self) -> str:
        if not self._calls:
            return "No answers were judged in this run."
        return (
            f"This run judged {self._calls} answers for {dollars(self._paid)}: "
            f"${self._paid / self._calls:.4f} per answer."
        )

    def _check_estimate(self, answers: int) -> None:
        if not self._spending or not answers:
            return
        each, _ = cost_per_judge_call(self._config, self._spending)
        left = self._spending.left()
        if each * answers > left:
            raise EstimateTooHigh(
                f"The {self._part} did not start. Its {answers} answers are expected to cost "
                f"{dollars(each * answers)}, but {dollars(left)} is left. Ask the owner."
            )

    def _send(self, items: Sequence[Item]) -> OpenBatch:
        """Send one batch, if its highest possible cost fits in what is left."""
        reservation = None
        if self._spending:
            highest = [
                Tokens(most_input_tokens(item.request), item.request.max_output_tokens)
                for item in items
            ]
            model = self._config.judge_model
            reservation = self._spending.reserve(self._part, model, highest, batch=True)
        started = self._now()
        key = _hash([started.isoformat(), [item.request_id for item in items]])[:32]
        copied = [
            {name: value for name, value in vars(item).items() if name != "request"}
            for item in items
        ]
        self._verdicts.save(
            "sending", key=key, reservation=reservation, started=started.isoformat(), items=copied
        )
        batch = OpenBatch(key, reservation, started, copied)
        requests = {item.request_id: item.request for item in items}
        try:
            batch_id = when_not_busy(lambda: self._batches.send(requests), self._sleep)
        except NotBilled:
            self._close(batch, [])
            raise
        self._found(batch, batch_id)
        print(f"Sent a batch of {len(items)} answers to the judge.")
        return batch

    def _found(self, batch: OpenBatch, batch_id: str) -> None:
        batch.batch_id = batch_id
        self._verdicts.save("sent", key=batch.key, batch_id=batch_id)

    def _was_sent(self, batch: OpenBatch) -> bool:
        """If an earlier run stopped while it was sending, look for the batch at Anthropic."""
        if batch.batch_id:
            return True
        wanted = {item["request_id"] for item in batch.items}
        for sent in self._batches.sent_since(batch.started - CLOCKS_DIFFER):
            if sent.requests != len(wanted) or sent.batch_id in self._verdicts.batch_ids():
                continue
            self._wait(sent.batch_id)
            if {result.request_id for result in self._batches.results(sent.batch_id)} == wanted:
                self._found(batch, sent.batch_id)
                return True
        return False

    def _wait(self, batch_id: str) -> None:
        if when_not_busy(lambda: self._batches.ended(batch_id), self._sleep):
            return
        print(
            "Waiting for the judge. Most batches take less than an hour. You can stop with Ctrl-C: "
            "the next run collects this batch, and does not pay for it again."
        )
        while not when_not_busy(lambda: self._batches.ended(batch_id), self._sleep):
            self._sleep(POLL_SECONDS)

    def _collect(self, batch: OpenBatch) -> None:
        assert batch.batch_id is not None
        batch_id = batch.batch_id
        self._wait(batch_id)
        results = when_not_busy(lambda: self._batches.results(batch_id), self._sleep)
        items = {item["request_id"]: item for item in batch.items}
        billed = []
        for result in results:
            if result.reply is None:
                print(f"Not judged, and not paid for: {result.error}")
                continue
            tokens = Tokens(result.reply.input_tokens, result.reply.output_tokens)
            billed.append(tokens)
            verdict = self._verdict(items[result.request_id], result.reply, tokens)
            self._verdicts.save("verdict", **asdict(verdict))
            if verdict.problem:
                print(f"Paid for, but the verdict cannot be used: {verdict.problem}")
        self._calls += len(billed)
        self._close(batch, billed)

    def _close(self, batch: OpenBatch, billed: Sequence[Tokens]) -> None:
        if self._spending and batch.reservation:
            self._paid += self._spending.settle(batch.reservation, billed)
        self._verdicts.save("closed", key=batch.key)

    def _verdict(self, item: Mapping[str, Any], reply: Reply, tokens: Tokens) -> Verdict:
        usd = Decimal(0)
        if self._spending:
            usd = cost(self._config.spending, self._config.judge_model, tokens, batch=True)
        given, problem = _read(reply)
        correct = given["correct"] if given else None
        return Verdict(
            **item,
            correct=correct,
            # Without a passage there is no proof, whatever the judge says.
            supported=given["supported"] and item["evidence_sent"] > 0 if correct else None,
            reason=given["reason"] if given else "",
            problem=problem,
            model=reply.model,
            paid_usd=str(usd),
        )


def _read(reply: Reply) -> tuple[dict[str, Any], str]:
    """What the judge decided, or the problem with its reply."""
    if reply.stop_reason != "end_turn":
        return {}, f"the reply ended early ({reply.stop_reason})"
    text = "".join(block["text"] for block in reply.content if block["type"] == "text")
    try:
        given = json.loads(text)
        if isinstance(given["reason"], str) and all(
            isinstance(given[name], bool) for name in ("correct", "supported")
        ):
            return given, ""
    except (ValueError, KeyError, TypeError):
        pass
    return {}, "the reply is not in the form that was asked for"

