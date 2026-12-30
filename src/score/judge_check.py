"""Check the LLM judge on 30 answers against AI-suggested scores, confirmed by the owner (SPEC 6)."""

import csv
import json
import random
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from src.score.judge import Item, MeaningQuestion, Verdicts, WrittenAnswer

SHEET_SIZE = 30
LEAST_AGREED = 27
WRITTEN_SIZE = 8  # of the 30. Wrong or incomplete on purpose
SEED = 14

SCORE = "your score (right or wrong)"
REASON = "your reason (you can leave it empty)"
COLUMNS = (
    "number",
    "question",
    "passage that proves the right answer",
    "right answer",
    "must include",
    "optional",
    "answer to score",
    SCORE,
    REASON,
    "answer id (do not change)",
)
SCORES = {"right": True, "wrong": False}


class CheckNotReady(Exception):
    """The message says what is still missing."""


def write_sheet(path: Path, questions: Sequence[MeaningQuestion], items: Sequence[Item]) -> None:
    """22 answers of the arms and 8 written ones, in random order. Nothing shows which is which."""
    if path.exists():
        raise CheckNotReady(f"The sheet exists already, and it may hold your scores: {path}")
    from_arms = [item for item in items if not item.written_to_check]
    written = [item for item in items if item.written_to_check]
    if len(written) != WRITTEN_SIZE:
        raise CheckNotReady(f"The sheet needs {WRITTEN_SIZE} written answers, not {len(written)}.")
    chance = random.Random(SEED)
    picked = [*_spread(from_arms, SHEET_SIZE - WRITTEN_SIZE, chance), *written]
    chance.shuffle(picked)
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
                    "",
                    item.answer_id,
                ]
            )


def _spread(items: Sequence[Item], size: int, chance: random.Random) -> list[Item]:
    """A random pick in which no arm, and no question, has more than one answer above another."""
    groups = [{item.arm for item in items}, {item.question_id for item in items}]
    for _ in range(100_000):
        picked = chance.sample(items, min(size, len(items)))
        counts = Counter(item.arm for item in picked), Counter(item.question_id for item in picked)
        if len(picked) == size and all(
            max(count.values()) - min(count[name] for name in names) <= 1
            for count, names in zip(counts, groups, strict=True)
        ):
            return picked
    raise CheckNotReady(f"{len(items)} saved answers are not enough for an even pick of {size}.")


@dataclass(frozen=True)
class Score:
    right: bool
    reason: str  # can be empty


def read_sheet(path: Path) -> dict[str, Score]:
    """The scores that the owner confirmed, by answer ID."""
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
    reasons = {row[COLUMNS[-1]].strip(): (row[REASON] or "").strip() for row in rows}
    return {id_: Score(SCORES[score], reasons[id_]) for id_, score in scores.items()}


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
    arm: str  # or that it was written for this check
    answer: str
    owner: Score
    reason: str  # of the judge


@dataclass(frozen=True)
class Check:
    disagreements: list[Disagreement]
    owner_right: int
    owner_wrong: int
    written_called_right: int  # by the owner, whose score decides

    @property
    def agreed(self) -> int:
        return self.owner_right + self.owner_wrong - len(self.disagreements)

    @property
    def wrong_accepted(self) -> int:
        return sum(not d.owner.right for d in self.disagreements)

    @property
    def right_rejected(self) -> int:
        return sum(d.owner.right for d in self.disagreements)

    @property
    def passed(self) -> bool:
        return self.agreed >= LEAST_AGREED


def on_sheet_first(items: Sequence[Item], scores: Mapping[str, Score]) -> list[Item]:
    return sorted(items, key=lambda item: item.answer_id not in scores)


def check_judge(scores: Mapping[str, Score], items: Sequence[Item], verdicts: Verdicts) -> Check:
    by_id = {item.answer_id: item for item in items}
    if unknown := scores.keys() - by_id.keys():
        raise CheckNotReady(f"The sheet has answers that are not saved: {', '.join(sorted(unknown))}")
    if missing := verdicts.missing([by_id[id_] for id_ in scores]):
        raise CheckNotReady(f"The judge has not scored {len(missing)} of these answers yet.")
    disagreements = []
    for id_, owner in scores.items():
        item = by_id[id_]
        verdict = verdicts.find(item)
        assert verdict is not None
        if verdict.correct != owner.right:
            disagreements.append(
                Disagreement(item.question_id, item.arm, item.answer, owner, verdict.reason)
            )
    right = [by_id[id_] for id_, owner in scores.items() if owner.right]
    return Check(
        disagreements=disagreements,
        owner_right=len(right),
        owner_wrong=len(scores) - len(right),
        written_called_right=sum(item.written_to_check for item in right),
    )


def show_check(check: Check) -> None:
    print("Check of the judge, against AI-suggested scores, confirmed by the owner\n")
    print(f"The judge agrees on               {check.agreed} of {SHEET_SIZE}")
    print(f"It accepted a wrong answer        {check.wrong_accepted} of {check.owner_wrong}")
    print(f"It rejected a right answer        {check.right_rejected} of {check.owner_right}")
    print(f"Made-up answers scored as right   {check.written_called_right} of {WRITTEN_SIZE}")
    if check.disagreements:
        print("\nWhere the confirmed scores and the judge disagree")
    for d in check.disagreements:
        print(f"\n- {d.question_id}, {d.arm}. Confirmed score: {'right' if d.owner.right else 'wrong'}")
        print(f"  Answer: {d.answer}\n  Reason: {d.owner.reason or '(none given)'}")
        print(f"  Why the judge decided otherwise: {d.reason}")
    if check.passed:
        print(f"\nThe judge agrees on at least {LEAST_AGREED} of {SHEET_SIZE}, as the plan asks.")
    else:
        print(f"\nSTOP: the judge must agree on at least {LEAST_AGREED} of {SHEET_SIZE}. Fix its prompt first.")
