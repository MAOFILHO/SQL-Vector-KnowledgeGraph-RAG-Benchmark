"""The second check of the judge (SPEC section 6): the owner scores 15 judged test answers alone.

Until all 15 are scored, nothing here shows an arm, a verdict, or how many the judge called wrong.
"""

import json
import os
import random
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from src.held_out import NotReady
from src.score.judge import Item, MeaningQuestion, Verdicts
from src.score.judge_check import Score

SIZE = 15
LEAST_WRONG = 5  # called wrong by the judge. All of them if there are fewer
LEAST_AGREED = 13
SEED = 1517

Ask = Callable[[str], str]  # shows a text and returns what the owner types


def pick(items: Sequence[Item], verdicts: Verdicts) -> list[Item]:
    """15 judged answers at random, always from the arm that has the fewest so far."""
    if missing := verdicts.missing(items):
        raise NotReady(f"The judge must finish first. Answers still to judge: {len(missing)}.")
    if len(items) < SIZE:
        raise NotReady(f"The check needs {SIZE} judged answers. There are {len(items)}.")
    chance = random.Random(SEED)
    pool = sorted(items, key=lambda item: item.answer_id)  # the order of the file does not matter
    chance.shuffle(pool)
    arms = sorted({item.arm for item in items})
    chance.shuffle(arms)
    picked: list[Item] = []

    def add_from(found: Sequence[Item]) -> None:
        count = Counter(item.arm for item in picked)
        left = [item for item in found if item not in picked]
        fewest = min((item.arm for item in left), key=lambda arm: (count[arm], arms.index(arm)))
        picked.append(next(item for item in left if item.arm == fewest))

    wrong = [item for item in pool if not _verdict(verdicts, item)]
    for _ in range(min(LEAST_WRONG, len(wrong))):
        add_from(wrong)
    while len(picked) < SIZE:
        add_from(pool)
    chance.shuffle(picked)
    return picked


def _verdict(verdicts: Verdicts, item: Item) -> bool:
    verdict = verdicts.find(item)
    assert verdict is not None and verdict.correct is not None
    return verdict.correct


class SecondCheck:
    """The picked answers and the owner's scores, one JSON line for each step."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.picked: list[str] = []  # answer IDs
        self.scores: dict[str, Score] = {}
        self.finished = False
        if path.exists():
            content = path.read_bytes()
            whole = content.rfind(b"\n") + 1
            if whole < len(content):  # a crash while saving left half a line
                os.truncate(path, whole)
            for line in content[:whole].splitlines():
                self._add(json.loads(line))

    def start(self, picked: Sequence[Item]) -> None:
        self._save({"picked": [item.answer_id for item in picked]})

    def score(self, answer_id: str, score: Score) -> None:
        if self.finished:
            raise ValueError("The check is finished, so no score may change.")
        self._save({"answer_id": answer_id, "right": score.right, "reason": score.reason})

    def finish(self) -> None:
        if len(self.picked) != SIZE or set(self.picked) != self.scores.keys():
            raise ValueError("Not all answers are scored.")
        self._save({"finished": True})

    def _save(self, line: dict[str, Any]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="utf-8") as file:
            file.write(json.dumps(line, ensure_ascii=False) + "\n")
            file.flush()
            os.fsync(file.fileno())
        self._add(line)

    def _add(self, line: Mapping[str, Any]) -> None:
        if "picked" in line:
            self.picked = line["picked"]
        elif "finished" in line:
            self.finished = True
        else:
            self.scores[line["answer_id"]] = Score(line["right"], line["reason"])


RULE = """\
right: the answer has every "must include" point, in any wording, and nothing in it
       contradicts the passage. Missing optional details never make it wrong.
wrong: everything else, also when the arm did not answer."""


def score_by_hand(
    check: SecondCheck, items: Sequence[Item], questions: Sequence[MeaningQuestion], ask: Ask
) -> bool:
    """Ask for what has no score yet. False: the owner stopped, and can go on later."""
    by_id = {item.answer_id: item for item in items}
    asked = {question.question_id: question for question in questions}
    if unknown := set(check.picked) - by_id.keys():
        raise NotReady(f"{len(unknown)} of the picked answers are not among the saved ones.")
    place = next((n for n, id_ in enumerate(check.picked) if id_ not in check.scores), SIZE)
    while not check.finished:
        if place == SIZE:
            typed = ask(
                f"\nAll {SIZE} are scored. After this step no score can change.\n"
                "Type yes to finish, b to go back, or q to stop here: "
            ).strip().lower()
            if typed == "yes":
                check.finish()
            elif typed == "b":
                place -= 1
            elif typed == "q":
                return False
            continue
        id_ = check.picked[place]
        item, old = by_id[id_], check.scores.get(id_)
        before = f"Your score so far: {'right' if old.right else 'wrong'}\n" if old else ""
        typed = ask(
            f"{_shown(place + 1, asked[item.question_id], item)}\n\n{before}"
            "Type r for right, w for wrong, b to go back, or q to stop and go on later: "
        ).strip().lower()
        if typed in ("r", "right", "w", "wrong"):
            reason = ask("Why? One line, or only Enter to leave it empty: ").strip()
            check.score(id_, Score(typed.startswith("r"), reason))
            place += 1
        elif typed == "b":
            place = max(place - 1, 0)
        elif typed == "q":
            return False
    return True


def _shown(number: int, question: MeaningQuestion, item: Item) -> str:
    def points(found: Sequence[str]) -> str:
        return "\n".join(f"- {point}" for point in found) or "(none)"

    parts = {
        "Question": question.text,
        "Passage that proves the right answer": "\n\n".join(question.passages),
        "Right answer": question.gold_in_words,
        "Must include": points(question.must_include),
        "Optional": points(question.optional),
        "ANSWER TO SCORE": item.answer,
    }
    body = "\n\n".join(f"{name}:\n{text}" for name, text in parts.items())
    return f"\n{'=' * 30} {number} of {SIZE} {'=' * 30}\n\n{body}\n\n{RULE}"


@dataclass(frozen=True)
class Agreement:
    agreed: int
    disagreements: list[tuple[Item, Score, str]]  # with the reason of the judge

    @property
    def reliable(self) -> bool:
        return self.agreed >= LEAST_AGREED


def agreement(check: SecondCheck, items: Sequence[Item], verdicts: Verdicts) -> Agreement:
    if not check.finished:
        raise NotReady("The owner has not finished the second check.")
    by_id = {item.answer_id: item for item in items}
    if unknown := set(check.picked) - by_id.keys():
        raise NotReady(f"{len(unknown)} of the picked answers are not among the saved ones.")
    differ = []
    for id_ in check.picked:
        item, owner = by_id[id_], check.scores[id_]
        verdict = verdicts.find(item)
        if verdict is None:
            raise NotReady("The judge must finish first.")
        if verdict.correct != owner.right:
            differ.append((item, owner, verdict.reason))
    return Agreement(SIZE - len(differ), differ)


def show_agreement(found: Agreement) -> None:
    print(f"Second judge check: the judge agrees with the owner on {found.agreed} of {SIZE}.")
    print("Wrong answers were picked on purpose, so this is no estimate for all judged answers.")
    if not found.reliable:
        print(f"WARNING: fewer than {LEAST_AGREED} agree. The meaning scores are not reliable.")


def show_disagreements(found: Agreement) -> None:
    for item, owner, reason in found.disagreements:
        print(f"\n- {item.question_id}, {item.arm}, run {item.run}")
        print(f"  Your score: {'right' if owner.right else 'wrong'}. {owner.reason}".rstrip())
        print(f"  The judge decided otherwise: {reason}\n  Answer: {item.answer}")
