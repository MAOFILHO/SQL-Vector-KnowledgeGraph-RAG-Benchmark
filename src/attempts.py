"""Ask questions, and save every attempt so that none is asked, or paid for, twice."""

import json
import os
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass
from decimal import Decimal
from pathlib import Path
from typing import Any, Protocol

from src.arms.arm import Answer, Routing, Tokens, ToolCall
from src.score.correct import is_correct


@dataclass(frozen=True)
class Question:
    question_id: str
    text: str
    gold: list[str]  # never shown to an arm. Empty: no answer in the dataset, or a meaning question
    type: str = "lookup"  # one of TYPES in src/score/correct.py


@dataclass(frozen=True)
class Attempt:
    question_id: str
    arm: str
    run: int
    correct: bool | None  # None: code cannot score it
    answer: Answer
    paid_usd: str = "0"  # its real cost, exact. `Spending` checks its own total against these


def _matches_gold(question: Question, answer: Answer) -> bool | None:
    return is_correct(answer, question.gold)


class AnyArm(Protocol):
    @property
    def name(self) -> str: ...

    def answer(self, question: str) -> Answer: ...

    def highest_tokens(self, question: str) -> list[Tokens]: ...


class Paid(Protocol):
    """The money checks of a paid run. See `PaidRun` in src/paid.py."""

    def check_run(self, answers: int) -> None: ...

    def check_group(self, question_id: str, highest: Sequence[Sequence[Tokens]]) -> None: ...

    def start_answer(self) -> None: ...

    def answer_usd(self) -> Decimal: ...

    def finish_answer(self) -> None: ...


class Attempts:
    """The saved attempts of one file, one JSON line each."""

    def __init__(self, path: Path) -> None:
        self._path = path
        self._saved: dict[tuple[str, str, int], Attempt] = {}
        if path.exists():
            _remove_cut_off_line(path)
            for line in path.read_text(encoding="utf-8").splitlines():
                self._add(_read(json.loads(line)))

    def find(self, question_id: str, arm: str, run: int) -> Attempt | None:
        return self._saved.get((question_id, arm, run))

    def all(self) -> list[Attempt]:
        return list(self._saved.values())

    def save(self, attempt: Attempt) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        with self._path.open("a", encoding="utf-8") as file:
            file.write(json.dumps(asdict(attempt)) + "\n")
            file.flush()
            os.fsync(file.fileno())
        self._add(attempt)

    def _add(self, attempt: Attempt) -> None:
        self._saved[attempt.question_id, attempt.arm, attempt.run] = attempt


def run_attempts(
    questions: Sequence[Question],
    arms: Sequence[AnyArm],
    runs: int,
    saved: Attempts,
    paid: Paid | None = None,
    is_right: Callable[[Question, Answer], bool | None] = _matches_gold,
) -> list[Attempt]:
    """Every question, arm and run once. Attempts that are already saved are not repeated.

    All arms answer a question before the next one starts. So if money stops the run, every arm
    has answered the same questions. Without `paid`, there is no check of what the run can cost.
    `is_right` decides what is saved as `correct`. The default only fits IDs, numbers and sets.
    """
    groups = [(run, question) for run in range(1, runs + 1) for question in questions]

    def missing(run: int, question: Question) -> list[AnyArm]:
        return [arm for arm in arms if saved.find(question.question_id, arm.name, run) is None]

    if paid:
        paid.check_run(sum(len(missing(run, question)) for run, question in groups))
    for run, question in groups:
        to_ask = missing(run, question)
        if paid and to_ask:
            highest = [arm.highest_tokens(question.text) for arm in to_ask]
            paid.check_group(question.question_id, highest)
        for arm in to_ask:
            if paid:
                paid.start_answer()
            answer = arm.answer(question.text)
            correct = is_right(question, answer)
            usd = str(paid.answer_usd()) if paid else "0"
            saved.save(Attempt(question.question_id, arm.name, run, correct, answer, usd))
            if paid:
                paid.finish_answer()
    found = (saved.find(q.question_id, arm.name, run) for run, q in groups for arm in arms)
    return [attempt for attempt in found if attempt is not None]


def _read(raw: dict[str, Any]) -> Attempt:
    answer = raw["answer"]
    calls = [ToolCall(**call) for call in answer["calls"]]
    tokens = Tokens(**answer["tokens"])
    routing = answer.get("routing")  # answers saved before the router existed do not have it
    if routing:
        routing = Routing(**{**routing, "tokens": Tokens(**routing["tokens"])})
    read = {**answer, "calls": calls, "tokens": tokens, "routing": routing}
    return Attempt(**{**raw, "answer": Answer(**read)})


def _remove_cut_off_line(path: Path) -> None:
    """A crash while saving can leave half a line at the end."""
    content = path.read_bytes()
    whole = content.rfind(b"\n") + 1
    if whole < len(content):
        os.truncate(path, whole)
