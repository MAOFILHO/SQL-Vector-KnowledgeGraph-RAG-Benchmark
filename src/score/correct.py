"""Decide with code whether an answer is right."""

import re
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass, replace
from enum import StrEnum

from src.arms.arm import Answer
from src.gold.network import Network

MULTI_HOP, MEANING, TEXT_LINKS, NO_ANSWER = "multi-hop", "meaning", "text + links", "no-answer"
TYPES = ("lookup", "totals", MULTI_HOP, MEANING, TEXT_LINKS, NO_ANSWER)  # SPEC section 5


class Outcome(StrEnum):
    CORRECT = "correct"
    WRONG = "wrong but confident"
    ABSTAINED = "abstained"  # although the data holds the answer
    CUT_OFF = "reply cut off"  # at the output token limit, so there is no final answer
    NO_ANSWER = "no final answer"  # for another reason, such as no calls left
    NOT_SCORED = "not scored"  # a meaning answer without a verdict of the judge


@dataclass(frozen=True)
class Companies:
    """How close a text + links answer came. Descriptive only: a correct answer is the full list."""

    right: int
    missed: int
    added: int  # wrongly


# An ID with text around it: "49196 HUNTINGTON", "CIK 49196" or "HUNTINGTON (CIK 49196)".
ID_IN_TEXT = (
    re.compile(r"^(?:(?:owner )?cik:? ?)?(\d{4,10})\b", re.IGNORECASE),
    re.compile(r"\((?:(?:owner )?cik:? ?)?(\d{4,10})\)$", re.IGNORECASE),
)
ONE_NUMBER = re.compile(r"^\D*?(\d+(?:,\d{3})*)\D*$")


class Scorer:
    def __init__(self, network: Network) -> None:
        self._network = network  # from the source files, not from an engine
        self._ids_of: dict[str, set[int]] = defaultdict(set)  # by stored name
        records = network.records
        names = [*records.insiders.items(), *((c.cik, c.name) for c in records.companies.values())]
        for number, name in names:
            if name:
                self._ids_of[name.strip().casefold()].add(number)

    def outcome(
        self, type_: str, gold: Sequence[str], answer: Answer, judged: bool | None = None
    ) -> Outcome:
        """`judged` is the verdict of the LLM judge. It is used for meaning questions only."""
        if type_ not in TYPES:
            raise ValueError(f"There is no question type {type_!r}.")
        if type_ == MEANING and judged is None:
            return Outcome.NOT_SCORED
        if type_ != MEANING and bool(gold) == (type_ == NO_ANSWER):
            raise ValueError(f"A {type_} question cannot have the right answer {list(gold)}.")
        if answer.reply_cut_off:
            return Outcome.CUT_OFF
        if answer.abstained:
            return Outcome.CORRECT if type_ == NO_ANSWER else Outcome.ABSTAINED
        if not any(item.strip() for item in answer.answer):
            return Outcome.NO_ANSWER
        if type_ == MEANING:
            right = judged is True
        elif type_ == MULTI_HOP:
            start, end = int(gold[0]), int(gold[-1])
            right = self._network.is_shortest_path(answer.answer, start, end)
        else:
            right = is_correct(answer, gold)
        return Outcome.CORRECT if right else Outcome.WRONG


    def is_format_error(self, type_: str, gold: Sequence[str], answer: Answer) -> bool:
        """A wrong answer that has the right facts, in a form that `outcome` cannot read.

        It never changes the main score. Only answers made of IDs or numbers can have one.
        """
        if type_ in (MEANING, NO_ANSWER) or self.outcome(type_, gold, answer) != Outcome.WRONG:
            return False
        readings = [self._ids(answer.answer)]
        if type_ == "totals" and len(answer.answer) == 1:
            if number := ONE_NUMBER.match(answer.answer[0].strip()):
                readings.append([number.group(1).replace(",", "")])
        return any(
            self.outcome(type_, gold, replace(answer, answer=reading)) == Outcome.CORRECT
            for reading in readings
            if reading
        )

    def _ids(self, items: Sequence[str]) -> list[str] | None:
        """The IDs in the answer, in order. None if a part of it points to no single record."""
        items = [item.strip() for item in items if item.strip()]
        found = [item if item.isdecimal() else _id_in(item) for item in items]
        given = {int(number) for number in found if number}
        ids = []
        for item, number in zip(items, found, strict=True):
            if number is None:
                named = self._ids_of.get(item.casefold(), set())
                if named & given:
                    continue  # the name of an ID that is in the answer too
                if len(named) != 1:
                    return None
                number = str(min(named))
            ids.append(number)
        return ids


def _id_in(item: str) -> str | None:
    for pattern in ID_IN_TEXT:
        if match := pattern.search(item):
            return match.group(1)
    return None


def is_correct(answer: Answer, gold: Sequence[str]) -> bool:
    """Exactly the same IDs or numbers, in any order. No gold answer: the arm must abstain."""
    if answer.abstained or not gold:
        return answer.abstained and not gold
    return _items(answer.answer) == _items(gold)


def count_companies(gold: Sequence[str], answer: Answer) -> Companies:
    given, wanted = _items(answer.answer), _items(gold)
    return Companies(len(given & wanted), len(wanted - given), len(given - wanted))


def _items(items: Sequence[str]) -> set[str]:
    return {_plain(item) for item in items}


def _plain(item: str) -> str:
    """SEC writes the same ID with and without zeros in front."""
    item = item.strip()
    return (item.lstrip("0") or "0") if item.isdigit() else item
