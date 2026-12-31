"""Why text + links went better without the ready-made tools, from the saved answers only.

Extra analysis, decided after the results. It is a description: no test, no winner, and no score
changes because of it.
"""

import json
import re
from collections import Counter
from collections.abc import Collection, Mapping, Sequence
from dataclasses import replace
from enum import StrEnum

from src.arms.no_templates import REMOVED
from src.attempts import Attempt, Question
from src.score.correct import is_correct
from src.score.results import RUNS_TO_SOLVE

FIND, NEIGHBOURS = "find_company", "within_hops"
# `assistant_director` is an SEC office in the data, not a person on a board.
DIRECTOR = re.compile("(?<!assistant_)director", re.IGNORECASE)


class Reason(StrEnum):
    """The first one that fits an incorrect answer."""

    OUTSIDE = "Named a company outside the three steps"
    OUT_OF_CALLS_WITH_TOOLS = "Out of calls*, and ready-made tools had used some"
    OUT_OF_CALLS = "Out of calls*, with no ready-made tool used"
    OTHER = "Another reason, not looked into"


class ToolUse:
    def __init__(
        self,
        questions: Sequence[Question],
        candidates: Mapping[str, Collection[int]],  # with 10-K text, within three board hops
        attempts: Sequence[Attempt],
        most_calls: int,
    ) -> None:
        self._gold = {question.question_id: question.gold for question in questions}
        self._candidates = candidates
        self._attempts = [a for a in attempts if a.question_id in self._gold]
        self._most_calls = most_calls

    def _of(self, arm: str) -> list[Attempt]:
        return [a for a in self._attempts if a.arm == arm]

    def _correct(self, attempt: Attempt) -> bool:
        return is_correct(attempt.answer, self._gold[attempt.question_id])

    def _inside(self, attempt: Attempt) -> list[str]:
        inside = self._candidates[attempt.question_id]
        given = attempt.answer.answer
        return [item for item in given if item.strip().isdecimal() and int(item) in inside]

    def _names_outside(self, attempt: Attempt) -> bool:
        return len(self._inside(attempt)) < len(attempt.answer.answer)

    def _out_of_calls(self, attempt: Attempt) -> bool:
        """The last allowed call gave no complete search result, so there was no second try."""
        calls = attempt.answer.calls
        if len(calls) < self._most_calls:
            return False
        last = calls[-1]
        return last.failed or last.result_cut or last.name in REMOVED

    def _reason(self, attempt: Attempt) -> Reason:
        if self._names_outside(attempt):
            return Reason.OUTSIDE
        if self._out_of_calls(attempt):
            used = any(call.name in REMOVED for call in attempt.answer.calls)
            return Reason.OUT_OF_CALLS_WITH_TOOLS if used else Reason.OUT_OF_CALLS
        return Reason.OTHER

    def both_problems(self, arm: str) -> int:
        """Answers that named a company outside the three steps, and were out of calls too."""
        return sum(self._names_outside(a) and self._out_of_calls(a) for a in self._of(arm))

    def reasons(self, arm: str) -> Counter[Reason]:
        return Counter(self._reason(a) for a in self._of(arm) if not self._correct(a))

    def answers(self, arm: str) -> tuple[int, int]:
        """Correct ones, and all."""
        found = [self._correct(a) for a in self._of(arm)]
        return sum(found), len(found)

    def used_both_tools(self, arm: str) -> tuple[int, int]:
        """Answers that spent one call on the company and one on its neighbours: correct, and all."""
        found = [
            self._correct(a)
            for a in self._of(arm)
            if {FIND, NEIGHBOURS} <= {call.name for call in a.answer.calls}
        ]
        return sum(found), len(found)

    def own_link_queries(self, arm: str) -> tuple[int, int]:
        """Answers in which the LLM worked out the neighbours itself: those with a query that
        mentions directors, and all."""
        found = [
            any(DIRECTOR.search(json.dumps(call.arguments)) is not None for call in a.answer.calls)
            for a in self._of(arm)
            if NEIGHBOURS not in {call.name for call in a.answer.calls}
        ]
        return sum(found), len(found)

    def solved(self, arm: str, drop_outside: bool = False) -> int:
        """Questions solved. `drop_outside`: as if no company outside the three steps was named."""
        right: Counter[str] = Counter()
        for a in self._of(arm):
            if drop_outside and not a.answer.abstained:
                a = replace(a, answer=replace(a.answer, answer=self._inside(a)))
            right[a.question_id] += self._correct(a)
        return sum(count >= RUNS_TO_SOLVE for count in right.values())
