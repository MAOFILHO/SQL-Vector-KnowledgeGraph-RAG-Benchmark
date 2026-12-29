"""Ask questions, and save every attempt so that none is asked, or paid for, twice."""

import json
import os
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Protocol

from src.arms.arm import Answer, Tokens, ToolCall
from src.score.correct import is_correct


@dataclass(frozen=True)
class Question:
    question_id: str
    text: str
    gold: list[str]  # never shown to an arm. Empty: the dataset has no answer


@dataclass(frozen=True)
class Attempt:
    question_id: str
    arm: str
    run: int
    correct: bool
    answer: Answer


class AnyArm(Protocol):
    @property
    def name(self) -> str: ...

    def answer(self, question: str) -> Answer: ...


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
    questions: Sequence[Question], arms: Sequence[AnyArm], runs: int, saved: Attempts
) -> list[Attempt]:
    """Every question, arm and run once. Attempts that are already saved are not repeated."""
    done = []
    for run in range(1, runs + 1):
        for question in questions:
            for arm in arms:
                attempt = saved.find(question.question_id, arm.name, run)
                if attempt is None:
                    answer = arm.answer(question.text)
                    correct = is_correct(answer, question.gold)
                    attempt = Attempt(question.question_id, arm.name, run, correct, answer)
                    saved.save(attempt)
                done.append(attempt)
    return done


def _read(raw: dict[str, Any]) -> Attempt:
    answer = raw["answer"]
    calls = [ToolCall(**call) for call in answer["calls"]]
    tokens = Tokens(**answer["tokens"])
    return Attempt(**{**raw, "answer": Answer(**{**answer, "calls": calls, "tokens": tokens})})


def _remove_cut_off_line(path: Path) -> None:
    """A crash while saving can leave half a line at the end."""
    content = path.read_bytes()
    whole = content.rfind(b"\n") + 1
    if whole < len(content):
        os.truncate(path, whole)
