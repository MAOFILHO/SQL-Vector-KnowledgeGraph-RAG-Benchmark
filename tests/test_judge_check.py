"""The sheet with the 30 scores, and the check of the judge against it."""

import csv
import json
from collections import Counter
from pathlib import Path

import pytest

from src.arms.arm import Answer, Tokens
from src.attempts import Attempt
from src.config import load_config
from src.score.judge import Item, MeaningQuestion, Verdicts, WrittenAnswer, items_to_judge
from src.score.judge_check import (
    COLUMNS,
    REASON,
    SCORE,
    CheckNotReady,
    Score,
    check_judge,
    on_sheet_first,
    read_sheet,
    read_written,
    show_check,
    write_sheet,
)

CONFIG = load_config()
QUESTIONS = [
    MeaningQuestion(f"m{n}", f"Why {n}?", "Because of rain.", ["rain"], ["the date"], ["It rained."])
    for n in range(1, 9)
]
ARMS = ("sql", "vector", "kg", "router")


def items(written: int = 8) -> list[Item]:
    """32 answers. No text names its arm, so any arm name in the sheet is a leak."""
    attempts = [
        Attempt(q.question_id, arm, 1, None, Answer([f"Reply {n}{k}"], [], False, Tokens(1, 1), 1, 1, "x", False, []))
        for n, q in enumerate(QUESTIONS)
        for k, arm in enumerate(ARMS)
    ]
    extra = [WrittenAnswer(f"m{n % 3 + 1}", f"Snow {n}.") for n in range(written)]
    return items_to_judge(CONFIG, QUESTIONS, attempts, extra, {})


def rows_of(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8-sig", newline="") as file:
        return list(csv.DictReader(file))


def fill(path: Path, wrong: int, delimiter: str = ",") -> list[dict[str, str]]:
    """The owner marks the first `wrong` answers of the sheet as wrong."""
    rows = rows_of(path)
    for number, row in enumerate(rows):
        row[SCORE] = "wrong" if number < wrong else " Right "
        row[REASON] = f"My reason {number}"
    with path.open("w", encoding="utf-8-sig", newline="") as file:
        table = csv.DictWriter(file, COLUMNS, delimiter=delimiter)
        table.writeheader()
        table.writerows(rows)
    return rows


def judged(path: Path, found: list[Item], accepted: set[str]) -> Verdicts:
    """Verdicts that accept only the answers with these texts."""
    verdicts = Verdicts(path)
    for item in found:
        kept = {name: value for name, value in vars(item).items() if name != "request"}
        correct = item.answer in accepted
        more = {"supported": None, "reason": "So.", "problem": "", "model": "x"}
        verdicts.save("verdict", **kept, correct=correct, **more)
    return verdicts


def test_the_sheet_mixes_22_real_and_8_written_answers_and_does_not_say_which(
    tmp_path: Path,
) -> None:
    first, second, found = tmp_path / "a.csv", tmp_path / "b.csv", items()
    write_sheet(first, QUESTIONS, found)
    write_sheet(second, QUESTIONS, found)
    assert first.read_bytes() == second.read_bytes()  # a fixed seed
    rows = rows_of(first)
    by_id = {item.answer_id: item for item in found}
    shown = [by_id[row[COLUMNS[-1]]] for row in rows]
    assert len(set(map(id, shown))) == 30
    written = [item.written_to_check for item in shown]
    assert sum(written) == 8 and written != sorted(written)
    real = [item for item in shown if not item.written_to_check]
    assert sorted(Counter(item.arm for item in real).values()) == [5, 5, 6, 6]
    assert sorted(Counter(item.question_id for item in real).values()) == [2, 2, 3, 3, 3, 3, 3, 3]
    assert {row[SCORE] + row[REASON] for row in rows} == {""}
    text = first.read_text(encoding="utf-8").lower()
    assert not any(hidden in text for hidden in (*ARMS, "verdict", "judge", "correct", "written"))


def test_a_sheet_is_never_overwritten_and_needs_all_its_answers(tmp_path: Path) -> None:
    path = tmp_path / "sheet.csv"
    with pytest.raises(CheckNotReady, match="needs 8 written answers, not 7"):
        write_sheet(path, QUESTIONS, items(written=7))
    with pytest.raises(CheckNotReady, match="not enough"):
        write_sheet(path, QUESTIONS, items()[20:])
    write_sheet(path, QUESTIONS, items())
    with pytest.raises(CheckNotReady, match="may hold your scores"):
        write_sheet(path, QUESTIONS, items())


@pytest.mark.parametrize("delimiter", [",", ";", "\t"])
def test_a_complete_sheet_can_be_read_however_it_was_saved(tmp_path: Path, delimiter: str) -> None:
    path = tmp_path / "sheet.csv"
    write_sheet(path, QUESTIONS, items())
    fill(path, wrong=4, delimiter=delimiter)
    scores = list(read_sheet(path).values())
    assert [score.right for score in scores] == [False] * 4 + [True] * 26
    assert scores[3] == Score(False, "My reason 3")


def test_an_unfinished_sheet_says_what_is_missing(tmp_path: Path) -> None:
    path = tmp_path / "sheet.csv"
    write_sheet(path, QUESTIONS, items())
    rows = fill(path, wrong=0)
    path.write_text(path.read_text(encoding="utf-8-sig").replace(" Right ", "maybe", 1))
    with pytest.raises(CheckNotReady, match=f"number {rows[0]['number']}$"):
        read_sheet(path)
    path.write_text("".join(path.read_text().splitlines(keepends=True)[:-1]))
    with pytest.raises(CheckNotReady, match="30 different answers"):
        read_sheet(path)


def test_the_check_counts_agreement_and_both_kinds_of_mistakes(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path, found = tmp_path / "sheet.csv", items()
    write_sheet(path, QUESTIONS, found)
    texts = [row["answer to score"] for row in fill(path, wrong=6)]
    # It wrongly accepts answers 1 and 2, and rejects the last right one.
    verdicts = judged(tmp_path / "v.jsonl", found, {*texts[:2], *texts[6:-1]})
    result = check_judge(read_sheet(path), found, verdicts)
    assert (result.agreed, result.wrong_accepted, result.right_rejected) == (27, 2, 1)
    assert (result.owner_wrong, result.owner_right) == (6, 24)
    # The score on the sheet decides, also for a written answer.
    assert result.written_called_right == sum(text.startswith("Snow") for text in texts[6:])
    assert result.passed
    show_check(result)
    shown = capsys.readouterr().out
    for line in ("27 of 30", "2 of 6", "1 of 24", texts[0], "My reason 0", "otherwise: So."):
        assert line in shown
    assert "STOP" not in shown


def test_26_of_30_fails(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    path, found = tmp_path / "sheet.csv", items()
    write_sheet(path, QUESTIONS, found)
    texts = [row["answer to score"] for row in fill(path, wrong=5)]
    verdicts = judged(tmp_path / "v.jsonl", found, {*texts[:4], *texts[5:]})
    result = check_judge(read_sheet(path), found, verdicts)
    assert (result.agreed, result.passed) == (26, False)
    show_check(result)
    assert "STOP" in capsys.readouterr().out


def test_the_answers_of_the_sheet_are_judged_first(tmp_path: Path) -> None:
    path, found = tmp_path / "sheet.csv", items()
    write_sheet(path, QUESTIONS, found)
    fill(path, wrong=0)
    scores = read_sheet(path)
    ordered = on_sheet_first(found, scores)
    assert {item.answer_id for item in ordered[:30]} == set(scores)
    assert len(ordered) == 40


def test_the_check_needs_a_verdict_on_every_answer(tmp_path: Path) -> None:
    path, found = tmp_path / "sheet.csv", items()
    write_sheet(path, QUESTIONS, found)
    fill(path, wrong=0)
    verdicts = judged(tmp_path / "v.jsonl", found[:-1], set())  # the last is a written one
    with pytest.raises(CheckNotReady, match="not scored 1 "):
        check_judge(read_sheet(path), found, verdicts)


def test_written_answers_are_read_and_checked(tmp_path: Path) -> None:
    path = tmp_path / "written.jsonl"
    assert read_written(path, QUESTIONS) == []
    path.write_text(json.dumps({"question_id": "m1", "answer": "Snow.", "evidence_ids": ["c1"]}) + "\n")
    assert read_written(path, QUESTIONS) == [WrittenAnswer("m1", "Snow.", ["c1"])]
    path.write_text(path.read_text() * 2)
    with pytest.raises(CheckNotReady, match="Line 2"):
        read_written(path, QUESTIONS)
    for wrong in ('{"question_id": "m99", "answer": "x"}', '{"question_id": "m1", "answer": " "}', "{", "[]"):
        path.write_text(wrong + "\n")
        with pytest.raises(CheckNotReady, match="Line 1"):
            read_written(path, QUESTIONS)
