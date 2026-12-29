"""Saving attempts, and skipping the saved ones after a restart."""

from pathlib import Path

import pytest

from src.arms.arm import Answer, Tokens, ToolCall
from src.attempts import Attempts, Question, run_attempts
from src.score.correct import is_correct

CALL = ToolCall("query", {"query": "a"}, "rows", True, 20_000, False, False, 1.5, 0.0)
QUESTIONS = [Question("q1", "One?", ["1"]), Question("q2", "Two?", ["2"])]


class CountingArm:
    name = "test"

    def __init__(self, stop_after: int = 99) -> None:
        self.asked: list[str] = []
        self._stop_after = stop_after

    def answer(self, question: str) -> Answer:
        if len(self.asked) == self._stop_after:
            raise ConnectionError("stopped")
        self.asked.append(question)
        return Answer(["1"], ["company:1"], False, Tokens(10, 5), 1.5, 2.5, "fake", False, [CALL])

    def highest_tokens(self, question: str) -> list[Tokens]:
        return [Tokens(10, 5)]


def test_every_attempt_is_saved_with_its_score(tmp_path: Path) -> None:
    path = tmp_path / "new" / "attempts.jsonl"
    done = run_attempts(QUESTIONS, [CountingArm()], 2, Attempts(path))
    assert [(a.question_id, a.arm, a.run, a.correct) for a in done] == [
        ("q1", "test", 1, True),
        ("q2", "test", 1, False),
        ("q1", "test", 2, True),
        ("q2", "test", 2, False),
    ]
    assert Attempts(path).all() == done


def test_all_arms_answer_a_question_before_the_next_one(tmp_path: Path) -> None:
    first, second = CountingArm(), CountingArm()
    first.name, second.name = "a", "b"
    done = run_attempts(QUESTIONS, [first, second], 2, Attempts(tmp_path / "attempts.jsonl"))
    assert [(a.run, a.question_id, a.arm) for a in done] == [
        (run, question, arm) for run in (1, 2) for question in ("q1", "q2") for arm in ("a", "b")
    ]


def test_a_restart_asks_only_what_is_not_saved(tmp_path: Path) -> None:
    path = tmp_path / "attempts.jsonl"
    with pytest.raises(ConnectionError):
        run_attempts(QUESTIONS, [CountingArm(stop_after=1)], 1, Attempts(path))
    arm = CountingArm()
    done = run_attempts(QUESTIONS, [arm], 1, Attempts(path))
    assert arm.asked == ["Two?"]
    assert [a.question_id for a in done] == ["q1", "q2"]


def test_a_line_cut_off_by_a_crash_is_asked_again(tmp_path: Path) -> None:
    path = tmp_path / "attempts.jsonl"
    run_attempts(QUESTIONS, [CountingArm()], 1, Attempts(path))
    path.write_bytes(path.read_bytes()[:-20])
    arm = CountingArm()
    run_attempts(QUESTIONS, [arm], 1, Attempts(path))
    assert arm.asked == ["Two?"]
    assert len(Attempts(path).all()) == 2


def answer(given: list[str], abstained: bool = False) -> Answer:
    return Answer(given, [], abstained, Tokens(1, 1), 1, 1, "fake", False, [])


@pytest.mark.parametrize(
    ("given", "correct"),
    [
        (["1", "22"], True),
        (["22", "0000000001", "1"], True),
        (["1"], False),
        (["1", "22", "3"], False),
        ([], False),
    ],
)
def test_a_list_answer_must_match_exactly_in_any_order(given: list[str], correct: bool) -> None:
    assert is_correct(answer(given), ["1", "22"]) is correct


def test_a_blank_answer_is_not_zero() -> None:
    assert is_correct(answer(["0"]), ["0"])
    assert not is_correct(answer([""]), ["0"])


def test_abstaining_is_right_only_when_there_is_no_answer() -> None:
    assert is_correct(answer([], abstained=True), [])
    assert not is_correct(answer([], abstained=True), ["1"])
    assert not is_correct(answer([]), [])  # never gave a final answer
