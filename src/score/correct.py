"""Decide with code whether an answer is right."""

from collections.abc import Sequence
from dataclasses import dataclass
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


class Scorer:
    def __init__(self, network: Network) -> None:
        self._network = network  # from the source files, not from an engine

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
