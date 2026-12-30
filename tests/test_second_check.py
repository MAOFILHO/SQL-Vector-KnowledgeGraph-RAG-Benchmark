"""The second check of the judge, by the owner alone, on made-up answers."""

from collections import Counter
from collections.abc import Callable, Iterable
from pathlib import Path

import pytest

from src import second_check
from src.arms.arm import Answer, Tokens
from src.attempts import Attempt
from src.config import load_config
from src.held_out import NotReady
from src.score.judge import Item, MeaningQuestion, Verdicts, items_to_judge
from src.score.second_check import SecondCheck, agreement, pick, score_by_hand

CONFIG = load_config()
ARMS = ("sql", "vector", "kg", "router")
QUESTIONS = [
    MeaningQuestion(f"m{n}", f"Why {n}?", "Because of rain.", ["rain"], ["the date"], ["It rained."])
    for n in range(20)
]


def items() -> list[Item]:
    """240 answers. No text names its arm, so any arm name on the screen is a leak."""
    attempts = [
        Attempt(q.question_id, arm, run, None, Answer([f"Reply {n}-{k}-{run}"], [], False, Tokens(1, 1), 1, 1, "x", False, []))
        for run in (1, 2, 3)
        for n, q in enumerate(QUESTIONS)
        for k, arm in enumerate(ARMS)
    ]
    return items_to_judge(CONFIG, QUESTIONS, attempts, [], {})


def judged(path: Path, found: Iterable[Item], wrong: Callable[[Item], bool]) -> Verdicts:
    verdicts = Verdicts(path)
    for item in found:
        kept = {name: value for name, value in vars(item).items() if name != "request"}
        more = {"supported": None, "reason": "SECRET", "problem": "", "model": "x"}
        verdicts.save("verdict", **kept, correct=not wrong(item), **more)
    return verdicts


@pytest.mark.parametrize("wrong_answers", [0, 3, 5, 100, 240])
def test_15_are_picked_evenly_with_at_least_5_that_the_judge_called_wrong(
    tmp_path: Path, wrong_answers: int
) -> None:
    found = items()
    wrong = {item.answer_id for item in found[:wrong_answers]}
    verdicts = judged(tmp_path / "v.jsonl", found, lambda item: item.answer_id in wrong)
    picked = pick(found, verdicts)
    assert len({item.answer_id for item in picked}) == 15
    assert sorted(Counter(item.arm for item in picked).values()) == [3, 4, 4, 4]
    assert sum(item.answer_id in wrong for item in picked) >= min(5, wrong_answers)
    assert pick(found[::-1], verdicts) == picked  # a fixed seed, whatever the order of the file


def test_wrong_answers_of_one_arm_only_still_count(tmp_path: Path) -> None:
    found = items()
    verdicts = judged(tmp_path / "v.jsonl", found, lambda item: item.arm == "kg")
    count = Counter(item.arm for item in pick(found, verdicts))
    assert count.pop("kg") == 5 and sorted(count.values()) == [3, 3, 4]


def test_nothing_is_picked_before_the_judge_has_finished(tmp_path: Path) -> None:
    found = items()
    verdicts = judged(tmp_path / "v.jsonl", found[1:], lambda item: False)
    with pytest.raises(NotReady, match="still to judge: 1"):
        pick(found, verdicts)


class Owner:
    """Types these answers in turn, and remembers what was on the screen."""

    def __init__(self, *typed: str) -> None:
        self.typed = list(typed)
        self.screens: list[str] = []

    def __call__(self, text: str) -> str:
        self.screens.append(text)
        return self.typed.pop(0)


@pytest.fixture
def ready(tmp_path: Path) -> tuple[list[Item], Verdicts, Path]:
    found = items()
    verdicts = judged(tmp_path / "v.jsonl", found, lambda item: item.arm == "sql")
    path = tmp_path / "second-check/test.jsonl"
    SecondCheck(path).start(pick(found, verdicts))
    return found, verdicts, path


def test_the_owner_can_stop_go_on_go_back_and_finish(
    ready: tuple[list[Item], Verdicts, Path],
) -> None:
    found, verdicts, path = ready
    first = Owner("r", "", "maybe", "w", "No rain.", "q")
    assert not score_by_hand(SecondCheck(path), found, QUESTIONS, first)
    check = SecondCheck(path)  # after a restart
    assert [score.right for score in check.scores.values()] == [True, False]
    with pytest.raises(NotReady, match="not finished"):
        agreement(check, found, verdicts)

    second = Owner("b", "r", "Rain after all.", *["r", ""] * 13, "no", "b", "w", "", "yes")
    assert score_by_hand(check, found, QUESTIONS, second)
    assert "3 of 15" in second.screens[0] and "2 of 15" in second.screens[1]
    assert "Your score so far: wrong" in second.screens[1]
    done = SecondCheck(path)
    assert done.finished and len(done.scores) == 15
    assert [done.scores[id_].right for id_ in done.picked] == [True] * 14 + [False]
    with pytest.raises(ValueError, match="finished"):
        done.score(done.picked[0], done.scores[done.picked[0]])

    screens = "\n".join(first.screens + second.screens)
    assert "Must include:\n- rain" in screens and "It rained." in screens
    for hidden in ("sql", "vector", "kg", "router", "SECRET", "verdict", "judge"):
        assert hidden not in screens and hidden not in path.read_text()


def test_the_agreement_is_a_number_out_of_15(ready: tuple[list[Item], Verdicts, Path]) -> None:
    found, verdicts, path = ready
    check = SecondCheck(path)
    score_by_hand(check, found, QUESTIONS, Owner(*["r", ""] * 15, "yes"))
    by_id = {item.answer_id: item for item in found}
    rejected = sum(by_id[id_].arm == "sql" for id_ in check.picked)  # the owner accepts all
    result = agreement(check, found, verdicts)
    assert rejected >= 5 and result.agreed == 15 - rejected and not result.reliable
    assert {item.arm for item, _, _ in result.disagreements} == {"sql"}


def test_no_ai_and_no_script_can_run_the_command(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("sys.stdin", open("/dev/null"))
    with pytest.raises(NotReady, match="Run this command yourself"):
        second_check.main(practice=False)
