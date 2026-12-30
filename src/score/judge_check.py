"""Check the LLM judge against the owner, who scores 30 answers by hand (SPEC section 6)."""

import csv
import json
import random
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from src.score.judge import Item, MeaningQuestion, Verdicts, WrittenAnswer

SHEET_SIZE = 30
LEAST_AGREED = 27
LEAST_WRONG = 8  # that the owner marks as wrong. Written answers make up for what is missing
SEED = 14

SCORE = "your score (right or wrong)"
COLUMNS = (
    "number",
    "question",
    "passage that proves the right answer",
    "right answer",
    "must include",
    "optional",
    "answer to score",
    SCORE,
    "answer id (do not change)",
)
SCORES = {"right": True, "wrong": False}


class CheckNotReady(Exception):
    """The message says what is still missing."""


def write_sheet(path: Path, questions: Sequence[MeaningQuestion], items: Sequence[Item]) -> None:
    """30 answers in random order. It shows neither the arm nor what the judge decided."""
    if path.exists():
        raise CheckNotReady(f"The sheet exists already, and it may hold your scores: {path}")
    from_arms = [item for item in items if not item.written_to_check]
    if len(from_arms) < SHEET_SIZE:
        raise CheckNotReady(
            f"The sheet needs {SHEET_SIZE} meaning answers, but only {len(from_arms)} are saved."
        )
    picked = random.Random(SEED).sample(from_arms, SHEET_SIZE)
    asked = {question.question_id: question for question in questions}
    path.parent.mkdir(parents=True, exist_ok=True)
    # The mark at the start of the file makes Excel read it as UTF-8.
    with path.open("w", encoding="utf-8-sig", newline="") as file:
        table = csv.writer(file, lineterminator="\n")
        table.writerow(COLUMNS)
        for number, item in enumerate(picked, 1):
            question = asked[item.question_id]
            table.writerow(
                [
                    number,
                    question.text,
                    "\n\n".join(question.passages),
                    question.gold_in_words,
                    "\n".join(question.must_include),
                    "\n".join(question.optional),
                    item.answer,
                    "",
                    item.answer_id,
                ]
            )


def read_sheet(path: Path) -> dict[str, bool]:
    """The owner's scores by answer ID. True: right."""
    if not path.exists():
        raise CheckNotReady(f"There is no sheet yet: {path}")
    text = path.read_text(encoding="utf-8-sig")
    # Excel saves with semicolons in some countries.
    delimiter = max(",;\t", key=text.partition("\n")[0].count)
    rows = list(csv.DictReader(text.splitlines(keepends=True), delimiter=delimiter))
    if not rows or not set(COLUMNS) <= set(rows[0]):
        raise CheckNotReady(f"The first line of the sheet was changed: {path}")
    scores = {row[COLUMNS[-1]].strip(): (row[SCORE] or "").strip().lower() for row in rows}
    if len(rows) != SHEET_SIZE or len(scores) != SHEET_SIZE:
        raise CheckNotReady(f"The sheet must have {SHEET_SIZE} different answers, as at the start.")
    unclear = [row["number"] for row in rows if scores[row[COLUMNS[-1]].strip()] not in SCORES]
    if unclear:
        raise CheckNotReady(
            f"Write right or wrong for every answer first. Still to do: number {', '.join(unclear)}"
        )
    return {id_: SCORES[score] for id_, score in scores.items()}


def read_written(path: Path, questions: Sequence[MeaningQuestion]) -> list[WrittenAnswer]:
    """Answers written to check the judge. All of them must be wrong or incomplete.

    One JSON line each: {"question_id": ..., "answer": ..., "evidence_ids": [...]}
    """
    if not path.exists():
        return []
    known = {question.question_id for question in questions}
    found = []
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        try:
            answer = WrittenAnswer(**json.loads(line))
        except (ValueError, TypeError) as error:
            raise CheckNotReady(f"Line {number} of {path} cannot be read: {error}") from error
        if answer.question_id not in known or not answer.answer.strip():
            raise CheckNotReady(f"Line {number} of {path} needs a meaning question and an answer.")
        if answer in found:
            raise CheckNotReady(f"Line {number} of {path} is the same as an earlier line.")
        found.append(answer)
    return found


@dataclass(frozen=True)
class Disagreement:
    question_id: str
    answer: str
    owner_says_right: bool
    reason: str  # of the judge


@dataclass(frozen=True)
class Check:
    disagreements: list[Disagreement]  # on the 30
    owner_right: int
    owner_wrong: int
    written: int  # wrong on purpose, and not part of the 30
    written_accepted: list[Disagreement]

    @property
    def agreed(self) -> int:
        return self.owner_right + self.owner_wrong - len(self.disagreements)

    @property
    def wrong_accepted(self) -> int:
        """Of the 30."""
        return sum(not d.owner_says_right for d in self.disagreements)

    @property
    def right_rejected(self) -> int:
        return sum(d.owner_says_right for d in self.disagreements)

    @property
    def still_to_write(self) -> int:
        return max(LEAST_WRONG - self.owner_wrong - self.written, 0)

    @property
    def passed(self) -> bool:
        return self.agreed >= LEAST_AGREED


def check_judge(scores: Mapping[str, bool], items: Sequence[Item], verdicts: Verdicts) -> Check:
    by_id = {item.answer_id: item for item in items if not item.written_to_check}
    if unknown := scores.keys() - by_id.keys():
        raise CheckNotReady(f"The sheet has answers that are not saved: {', '.join(sorted(unknown))}")
    written = [item for item in items if item.written_to_check]
    if missing := verdicts.missing([*(by_id[id_] for id_ in scores), *written]):
        raise CheckNotReady(f"The judge has not scored {len(missing)} of these answers yet.")

    def disagreement(item: Item, owner: bool) -> Disagreement | None:
        verdict = verdicts.find(item)
        assert verdict is not None
        if verdict.correct == owner:
            return None
        return Disagreement(item.question_id, item.answer, owner, verdict.reason)

    on_sheet = (disagreement(by_id[id_], owner) for id_, owner in scores.items())
    return Check(
        disagreements=[d for d in on_sheet if d],
        owner_right=sum(scores.values()),
        owner_wrong=len(scores) - sum(scores.values()),
        written=len(written),
        written_accepted=[d for item in written if (d := disagreement(item, False))],
    )


def show_check(check: Check) -> None:
    print("Check of the judge\n")
    print(f"The judge agrees with you on      {check.agreed} of {SHEET_SIZE}")
    print(f"It accepted a wrong answer        {check.wrong_accepted} of {check.owner_wrong}")
    print(f"It rejected a right answer        {check.right_rejected} of {check.owner_right}")
    if check.written:
        print(
            f"It accepted a wrong answer that was written for this check: "
            f"{len(check.written_accepted)} of {check.written} (not part of the {SHEET_SIZE})"
        )
    for title, found in (
        ("Where you and the judge disagree", check.disagreements),
        ("Written wrong answers that the judge accepted", check.written_accepted),
    ):
        if found:
            print(f"\n{title}")
        for d in found:
            print(f"\n- {d.question_id}. You: {'right' if d.owner_says_right else 'wrong'}")
            print(f"  Answer: {d.answer}\n  Why the judge decided otherwise: {d.reason}")
    if check.still_to_write:
        print(
            f"\nNOT FINISHED: {check.owner_wrong} of the {SHEET_SIZE} answers are wrong. "
            f"Add {check.still_to_write} more wrong answers written for this check, so that "
            f"there are at least {LEAST_WRONG}."
        )
    if check.passed:
        print(f"\nThe judge agrees on at least {LEAST_AGREED} of {SHEET_SIZE}, as the plan asks.")
    else:
        print(f"\nSTOP: the judge must agree on at least {LEAST_AGREED} of {SHEET_SIZE}. Fix its prompt first.")
