"""The sheet that the owner scores by hand, and the check of the judge against it."""

import csv
import json
from pathlib import Path

import pytest

from src.arms.arm import Answer, Tokens
from src.attempts import Attempt
from src.config import load_config
from src.score.judge import Item, MeaningQuestion, Verdicts, WrittenAnswer, items_to_judge
from src.score.judge_check import (
    COLUMNS,
    SCORE,
    CheckNotReady,
    check_judge,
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


def items(written: int = 0) -> list[Item]:
    """32 answers. No text names its arm, so any arm name in the sheet is a leak."""
    attempts = [
        Attempt(q.question_id, arm, 1, None, Answer([f"Reply {n}{k}"], [], False, Tokens(1, 1), 1, 1, "x", False, []))
        for n, q in enumerate(QUESTIONS)
        for k, arm in enumerate(ARMS)
    ]
    extra = [WrittenAnswer("m1", f"Snow {n}.") for n in range(written)]
    return items_to_judge(CONFIG, QUESTIONS, attempts, extra, {})


def rows_of(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8-sig", newline="") as file:
        return list(csv.DictReader(file))


def fill(path: Path, wrong: int, delimiter: str = ",") -> list[dict[str, str]]:
    """The owner marks the first `wrong` answers of the sheet as wrong."""
    rows = rows_of(path)
    for number, row in enumerate(rows):
        row[SCORE] = "wrong" if number < wrong else " Right "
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


def test_the_sheet_has_30_random_answers_without_arm_or_verdict(tmp_path: Path) -> None:
    first, second = tmp_path / "a.csv", tmp_path / "b.csv"
    write_sheet(first, QUESTIONS, items(written=3))
    write_sheet(second, QUESTIONS, items(written=3))
    assert first.read_bytes() == second.read_bytes()  # a fixed seed
    rows = rows_of(first)
    assert len({row["answer to score"] for row in rows}) == 30
    assert all(row["answer to score"].startswith("Reply") for row in rows)  # no written ones
    assert [r["answer to score"] for r in rows] != sorted(r["answer to score"] for r in rows)
    assert {row[SCORE] for row in rows} == {""}
    text = first.read_text(encoding="utf-8").lower()
    assert not any(hidden in text for hidden in (*ARMS, "verdict", "judge", "correct"))


def test_a_sheet_is_never_overwritten_and_needs_30_answers(tmp_path: Path) -> None:
    path = tmp_path / "sheet.csv"
    with pytest.raises(CheckNotReady, match="only 29"):
        write_sheet(path, QUESTIONS, items()[:29])
    write_sheet(path, QUESTIONS, items())
    with pytest.raises(CheckNotReady, match="may hold your scores"):
        write_sheet(path, QUESTIONS, items())


@pytest.mark.parametrize("delimiter", [",", ";", "\t"])
def test_a_complete_sheet_can_be_read_however_it_was_saved(tmp_path: Path, delimiter: str) -> None:
    path = tmp_path / "sheet.csv"
    write_sheet(path, QUESTIONS, items())
    fill(path, wrong=4, delimiter=delimiter)
    assert list(read_sheet(path).values()) == [False] * 4 + [True] * 26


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
    path, found = tmp_path / "sheet.csv", items(written=2)
    write_sheet(path, QUESTIONS, found)
    texts = [row["answer to score"] for row in fill(path, wrong=6)]
    # It wrongly accepts answers 1 and 2 and one written answer, and rejects the last right one.
    verdicts = judged(tmp_path / "v.jsonl", found, {*texts[:2], *texts[6:-1], "Snow 0."})
    result = check_judge(read_sheet(path), found, verdicts)
    assert (result.agreed, result.wrong_accepted, result.right_rejected) == (27, 2, 1)
    assert (result.owner_wrong, result.owner_right) == (6, 24)
    assert (result.written, len(result.written_accepted)) == (2, 1)
    assert result.passed  # the written answer that it accepted is not one of the 30
    assert result.still_to_write == 0
    show_check(result)
    shown = capsys.readouterr().out
    for line in ("27 of 30", "2 of 6", "1 of 24", "1 of 2 (not part of the 30)", texts[0]):
        assert line in shown
    assert "STOP" not in shown and "NOT FINISHED" not in shown


def test_26_of_30_fails_and_too_few_wrong_answers_are_reported(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path, found = tmp_path / "sheet.csv", items()
    write_sheet(path, QUESTIONS, found)
    texts = [row["answer to score"] for row in fill(path, wrong=5)]
    verdicts = judged(tmp_path / "v.jsonl", found, {*texts[:4], *texts[5:]})
    result = check_judge(read_sheet(path), found, verdicts)
    assert (result.agreed, result.passed, result.still_to_write) == (26, False, 3)
    show_check(result)
    shown = capsys.readouterr().out
    assert "STOP" in shown and "Add 3 more" in shown


def test_the_check_needs_a_verdict_on_every_answer(tmp_path: Path) -> None:
    path, found = tmp_path / "sheet.csv", items(written=1)
    write_sheet(path, QUESTIONS, found)
    fill(path, wrong=0)
    verdicts = judged(tmp_path / "v.jsonl", found[:-1], set())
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
