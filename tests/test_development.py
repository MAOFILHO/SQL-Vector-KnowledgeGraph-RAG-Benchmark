"""The development score of each arm, from saved answers."""

from collections.abc import Mapping, Sequence

import pytest

from src.arms.arm import Answer, Tokens
from src.attempts import Attempt, Question
from src.gold.network import Network
from src.gold.records import Records
from src.load.normalise import Facts
from src.score.correct import Outcome, Scorer
from src.score.development import VerdictByAttempt, average_of_types, show_scores
from src.score.judge import Verdict

RIGHT, WRONG = Outcome.CORRECT, Outcome.WRONG
QUESTIONS = [
    Question("l1", "?", ["1"], "lookup"),
    Question("l2", "?", ["2"], "lookup"),
    Question("n1", "?", [], "no-answer"),
    Question("t1", "?", ["1", "2", "3"], "text + links"),
    Question("m1", "?", [], "meaning"),
]


def attempt(question_id: str, arm: str, *given: str, cut_off: bool = False, ms: float = 10) -> Attempt:
    """Without an answer, the arm abstained. The saved verdict is wrong on purpose."""
    abstained = not given and not cut_off
    answer = Answer(list(given), [], abstained, Tokens(300, 20), ms / 10, ms, "fake", cut_off, [])
    return Attempt(question_id, arm, 1, False, answer, "0.002")


def shown(
    facts: Facts,
    attempts: Sequence[Attempt],
    capsys: pytest.CaptureFixture[str],
    verdicts: VerdictByAttempt | None = None,
) -> Mapping[str, str]:
    """Each printed row, by its label."""
    show_scores(QUESTIONS, attempts, Scorer(Network(Records(facts))), verdicts)
    lines = capsys.readouterr().out.splitlines()
    return {line[:26].strip(): " ".join(line[26:].split()) for line in lines if line[26:].strip()}


def test_every_type_has_the_same_weight_in_the_single_number() -> None:
    """All 8 meaning answers right and all 4 lookup answers wrong is 50%, not 67%."""
    outcomes = {"meaning": [RIGHT] * 8, "lookup": [WRONG] * 4}
    assert average_of_types(outcomes) == 0.5
    outcomes = {"lookup": [RIGHT, WRONG], "totals": [RIGHT] * 4, "meaning": [Outcome.NOT_SCORED] * 8}
    assert average_of_types(outcomes) == 0.75  # a type that is not scored does not count


def test_the_report_shows_each_measure_for_each_arm(
    facts: Facts, capsys: pytest.CaptureFixture[str]
) -> None:
    rows = shown(
        facts,
        [
            attempt("l1", "sql", "1", ms=10),
            attempt("l2", "sql", "2 things", ms=20),
            attempt("n1", "sql", ms=30),
            attempt("t1", "sql", "1", "2", "8", "9", ms=40),
            attempt("m1", "sql", "Because.", ms=9_000),
            attempt("l1", "kg", "1"),
            attempt("l2", "kg"),
            attempt("n1", "kg", "7"),
            attempt("t1", "kg", cut_off=True),
            attempt("m1", "kg", "Because."),
        ],
        capsys,
    )
    assert rows["lookup"] == "1 of 2 1 of 2"
    assert rows["no-answer"] == "1 of 1 0 of 1"
    assert rows["text + links"] == "0 of 1 0 of 1"
    assert rows["meaning"] == "not scored not scored"
    assert rows["Average of the types"] == "50% 17%"
    assert rows["correct"] == "2 1"
    assert rows["wrong but confident"] == "2 1"
    assert rows["format error only"] == "0 0"
    assert rows["abstained"] == "0 1"
    assert rows["reply cut off"] == "0 1"
    assert rows["no final answer"] == "0 0"
    assert rows["right"] == "2 0"
    assert rows["missed"] == "1 3"
    assert rows["wrongly added"] == "2 0"
    assert rows["Total time, median"] == "30 ms 10 ms"
    assert rows["Database time, median"] == "3 ms 1 ms"
    assert rows["Tokens in, average"] == "300 300"
    assert rows["Tokens out, average"] == "20 20"
    assert rows["Paid, all answers"] == "$0.0100 $0.0100"


def test_an_unfinished_arm_gets_no_single_number(
    facts: Facts, capsys: pytest.CaptureFixture[str]
) -> None:
    rows = shown(facts, [attempt("l1", "sql", "1")], capsys)
    assert rows["Questions answered"] == "1 of 5"
    assert rows["lookup"] == "1 of 1"
    assert rows["no-answer"] == rows["Average of the types"] == "-"


def verdict(arm: str, correct: bool, supported: bool | None) -> Verdict:
    return Verdict("id", "m1", arm, 1, False, "x", 1, 1, correct, supported, "", "", "judge")


def test_judged_meaning_answers_count_and_proof_is_a_separate_number(
    facts: Facts, capsys: pytest.CaptureFixture[str]
) -> None:
    arms = ("proven", "unproven", "wrong", "abstained")
    given = [attempt("m1", arm, *(["Because."] if arm != "abstained" else [])) for arm in arms]
    verdicts = {
        ("m1", "proven", 1): verdict("proven", True, True),
        ("m1", "unproven", 1): verdict("unproven", True, False),
        ("m1", "wrong", 1): verdict("wrong", False, None),
        ("m1", "abstained", 1): verdict("abstained", True, True),  # code knows better
    }
    rows = shown(facts, given, capsys, verdicts)
    assert rows["meaning"] == "1 of 1 1 of 1 0 of 1 0 of 1"
    assert rows["wrong but confident"] == "0 0 1 0"
    assert rows["abstained"] == "0 0 0 1"


def test_a_partly_judged_type_does_not_count_in_the_average() -> None:
    outcomes = {"lookup": [RIGHT, WRONG], "meaning": [RIGHT, Outcome.NOT_SCORED]}
    assert average_of_types(outcomes) == 0.5
