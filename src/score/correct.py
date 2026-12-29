"""Decide with code whether an answer is right."""

from collections.abc import Sequence

from src.arms.arm import Answer


def is_correct(answer: Answer, gold: Sequence[str]) -> bool:
    """Exactly the same IDs or numbers, in any order. No gold answer: the arm must abstain."""
    if answer.abstained or not gold:
        return answer.abstained and not gold
    return {_plain(item) for item in answer.answer} == {_plain(item) for item in gold}


def _plain(item: str) -> str:
    """SEC writes the same ID with and without zeros in front."""
    item = item.strip()
    return (item.lstrip("0") or "0") if item.isdigit() else item
