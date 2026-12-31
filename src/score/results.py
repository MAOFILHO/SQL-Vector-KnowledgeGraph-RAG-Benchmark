"""The results table of the test run, worked out from saved answers. It calls no LLM.

Until the owner has finished the second check, the meaning questions are left out of every number.
"""

from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from decimal import Decimal
from statistics import mean, median

from src.attempts import Attempt, Question
from src.held_out import HeldOut, NotReady
from src.score.correct import (
    MEANING,
    MULTI_HOP,
    NO_ANSWER,
    TEXT_LINKS,
    TYPES,
    Outcome,
    Scorer,
    count_companies,
)
from src.score.development import VerdictByAttempt
from src.score.judge import Verdict
from src.score.second_check import Agreement, show_agreement
from src.score.statistics import holm, interval, mcnemar

ARMS = ("sql", "vector", "kg", "router")
EXTRA_ARMS = ("sql", "sql-no-templates", "kg", "kg-no-templates")
EXTRA_TYPES = (MULTI_HOP, TEXT_LINKS)
RUNS_TO_SOLVE = 2  # of 3
COMPARISONS = {  # fixed in SPEC section 6
    "lookup": ("sql", "kg"),
    "totals": ("sql", "kg"),
    MULTI_HOP: ("kg", "sql"),
    MEANING: ("vector", "sql"),
    TEXT_LINKS: ("router", "kg"),
    NO_ANSWER: ("vector", "kg"),
}
NO_DIFFERENCE = "no clear difference"
HIDDEN = "hidden"
NOT_RELIABLE = "not reliable"
# Questions whose right answer is a company, and its CIK. The shared prompt asks for an ID without a
# name, and the judge does not know the IDs. Written after the results, for `_bare_ids` only.
COMPANY_ASKED = {"test-meaning-14": "103872"}  # Volt Information Sciences
LABEL, COLUMN = 26, 21  # characters


@dataclass(frozen=True)
class Judged:
    verdicts: VerdictByAttempt
    check: Agreement


@dataclass(frozen=True)
class Comparison:
    type: str
    first: str
    second: str
    only_first: int  # questions that only this arm solved
    only_second: int

    @property
    def p(self) -> float:
        return mcnemar(self.only_first, self.only_second)


class Marked:
    """All attempts of some arms at some questions, each with its outcome."""

    def __init__(
        self,
        questions: Sequence[Question],
        attempts: Sequence[Attempt],
        scorer: Scorer,
        verdicts: VerdictByAttempt,
    ) -> None:
        self.questions = questions
        self._scorer = scorer
        self._verdicts = verdicts
        self._asked = {question.question_id: question for question in questions}
        self._attempts = [a for a in attempts if a.question_id in self._asked]
        self._outcomes = {self._key(a): self._outcome(a) for a in self._attempts}

    @staticmethod
    def _key(attempt: Attempt) -> tuple[str, str, int]:
        return attempt.question_id, attempt.arm, attempt.run

    def _outcome(self, attempt: Attempt) -> Outcome:
        question = self._asked[attempt.question_id]
        verdict = self._verdicts.get(self._key(attempt))
        judged = verdict.correct if verdict else None
        found = self._scorer.outcome(question.type, question.gold, attempt.answer, judged)
        if found == Outcome.NOT_SCORED:
            raise NotReady(f"There is no verdict yet for {' '.join(map(str, self._key(attempt)))}.")
        return found

    def of(self, arm: str, type_: str | None = None) -> list[Attempt]:
        return [
            a
            for a in self._attempts
            if a.arm == arm and type_ in (None, self._asked[a.question_id].type)
        ]

    def outcomes(self, arm: str, type_: str | None = None) -> Counter[Outcome]:
        return Counter(self._outcomes[self._key(a)] for a in self.of(arm, type_))

    def solved(self, arm: str, type_: str, with_proof: bool = False) -> set[str]:
        """The questions with a correct answer in at least 2 of the 3 runs."""
        right = Counter(
            a.question_id
            for a in self.of(arm, type_)
            if self._outcomes[self._key(a)] == Outcome.CORRECT
            and (not with_proof or self._verdicts[self._key(a)].supported is True)
        )
        return {question_id for question_id, count in right.items() if count >= RUNS_TO_SOLVE}

    def asked(self, type_: str) -> list[str]:
        return [q.question_id for q in self.questions if q.type == type_]

    def format_errors(self, arm: str, type_: str | None = None) -> int:
        pairs = [(self._asked[a.question_id], a.answer) for a in self.of(arm, type_)]
        return sum(self._scorer.is_format_error(q.type, q.gold, answer) for q, answer in pairs)


def compare(marked: Marked, type_: str) -> Comparison:
    first, second = COMPARISONS[type_]
    one, other = marked.solved(first, type_), marked.solved(second, type_)
    return Comparison(type_, first, second, len(one - other), len(other - one))


def conclusions(comparisons: Sequence[Comparison]) -> list[str]:
    """One for each of the six comparisons, after the Holm correction."""
    if len(comparisons) != len(COMPARISONS):
        raise ValueError("The Holm correction needs all six planned comparisons.")
    found = []
    for c, passed in zip(comparisons, holm([c.p for c in comparisons]), strict=True):
        better = c.first if c.only_first > c.only_second else c.second
        found.append(f"{better} is better" if passed else NO_DIFFERENCE)
    return found


def missing_attempts(
    questions: Sequence[Question], arms: Sequence[str], runs: int, attempts: Sequence[Attempt]
) -> int:
    saved = {(a.question_id, a.arm, a.run) for a in attempts}
    wanted = {(q.question_id, arm, r) for q in questions for arm in arms for r in range(1, runs + 1)}
    return len(wanted - saved)


def show_results(
    held: HeldOut,
    runs: int,
    main: Sequence[Attempt],
    extra: Sequence[Attempt],
    scorer: Scorer,
    build_effort: Mapping[str, Mapping[str, float]],
    meaning: Judged | str,
) -> None:
    """`meaning` holds the verdicts, or says why the meaning results are still hidden."""
    if missing := missing_attempts(held.questions, ARMS, runs, main):
        planned = len(held.questions) * len(ARMS) * runs
        raise NotReady(f"The test run is not complete: {missing:,} of {planned:,} answers are missing.")
    judged = None if isinstance(meaning, str) else meaning
    questions = [q for q in held.questions if judged or q.type != MEANING]
    types = [type_ for type_ in TYPES if judged or type_ != MEANING]
    marked = Marked(questions, main, scorer, judged.verdicts if judged else {})

    print(f"Test results: {len(held.questions)} questions, {runs} runs for each arm")
    if isinstance(meaning, str):
        print(f"\nMEANING RESULTS ARE HIDDEN: {meaning}")
        print("Every number below leaves the meaning questions out.")
    reliable = judged is None or judged.check.reliable
    _scores(marked, types, judged is not None, reliable)
    _comparisons(marked, types, reliable)
    if judged:
        print()
        show_agreement(judged.check)
    _what_happened(marked, runs, reliable)
    _wrong_by_type(marked, types, reliable)
    _by_depth(marked, held)
    _companies(marked)
    _cuts(marked, types)
    _time_and_cost(marked, types)
    _effort(build_effort)
    _extra(held, runs, main, extra, scorer)
    if judged:
        _bare_ids(questions, main, scorer, judged)


def _scores(marked: Marked, types: Sequence[str], judged: bool, reliable: bool) -> None:
    print(f"\nQUESTIONS SOLVED: correct in at least {RUNS_TO_SOLVE} runs, with a 95% interval\n")
    _row("", ARMS)
    for type_ in TYPES:
        if type_ not in types:
            _row(type_, [HIDDEN] * len(ARMS))
            continue
        asked = len(marked.asked(type_))
        mark = _mark(type_, reliable)
        _row(type_, [_score(len(marked.solved(arm, type_)), asked) for arm in ARMS], mark)
        if type_ == MEANING:
            proven = [len(marked.solved(arm, type_, with_proof=True)) for arm in ARMS]
            _row("  correct with proof", [_score(count, asked) for count in proven], mark)
    if judged:
        cells = []
        for arm in ARMS:
            parts = [(len(marked.solved(arm, t)), len(marked.asked(t))) for t in types]
            low, high = interval(parts)
            cells.append(f"{mean(k / n for k, n in parts):.0%} ({low * 100:.0f}-{high:.0%})")
        _row("Average of the types", cells, "" if reliable else f"holds {NOT_RELIABLE} scores")
    else:
        _row("Average of the types", [HIDDEN] * len(ARMS))
    print("An interval such as 100-100% only means that no question differed, not that it is certain.")


def _mark(type_: str, reliable: bool) -> str:
    return NOT_RELIABLE if type_ == MEANING and not reliable else ""


def _score(solved: int, asked: int) -> str:
    low, high = interval([(solved, asked)])
    return f"{solved} of {asked} ({low * 100:.0f}-{high:.0%})"


def _comparisons(marked: Marked, types: Sequence[str], reliable: bool) -> None:
    print("\nTHE SIX PLANNED COMPARISONS: exact McNemar test with the Holm correction\n")
    found = [compare(marked, type_) for type_ in types]
    complete = len(found) == len(COMPARISONS)
    # The correction uses all six p-values, so five of them alone allow no conclusion.
    results = conclusions(found) if complete else ["after the second check"] * len(found)
    print(f"{'':<{LABEL}}{'compared':<20}{'only solved by each':<30}{'p-value':<10}result")
    by_type = dict(zip(types, zip(found, results, strict=True), strict=True))
    for type_, (first, second) in COMPARISONS.items():
        start = f"{type_:<{LABEL}}{f'{first} vs {second}':<20}"
        if type_ not in by_type:
            print(f"{start}{HIDDEN}")
            continue
        c, result = by_type[type_]
        note = f", {mark}" if (mark := _mark(type_, reliable)) else ""
        split = f"{first} {c.only_first}, {second} {c.only_second}"
        print(f"{start}{split:<30}{f'{c.p:.4f}':<10}{result}{note}")
    print("Everything outside this table is a description only: no test, and no winner.")


def _what_happened(marked: Marked, runs: int, reliable: bool) -> None:
    print(f"\nWHAT HAPPENED TO EACH ANSWER: all {len(marked.questions) * runs} of each arm\n")
    _row("", ARMS)
    counts = [marked.outcomes(arm) for arm in ARMS]
    for outcome in Outcome:
        if outcome != Outcome.NOT_SCORED:
            _row(outcome, [str(count[outcome]) for count in counts])
        if outcome == Outcome.WRONG:
            _row("  format error only", [str(marked.format_errors(arm)) for arm in ARMS])

    if not reliable:
        print(f"The meaning answers in these numbers are {NOT_RELIABLE}.")


def _wrong_by_type(marked: Marked, types: Sequence[str], reliable: bool) -> None:
    print("\nWRONG BUT CONFIDENT ANSWERS, BY QUESTION TYPE: a description only\n")
    _row("", ARMS)
    for type_ in types:
        counts = [marked.outcomes(arm, type_)[Outcome.WRONG] for arm in ARMS]
        _row(type_, [str(count) for count in counts], _mark(type_, reliable))


def _by_depth(marked: Marked, held: HeldOut) -> None:
    print("\nMULTI-HOP QUESTIONS SOLVED, BY BOARD HOPS: a description only\n")
    _row("", ARMS)
    for depth in sorted(set(held.hops.values())):
        ids = {question_id for question_id, hops in held.hops.items() if hops == depth}
        solved = [len(marked.solved(arm, MULTI_HOP) & ids) for arm in ARMS]
        _row(f"{depth} board hop{'s' if depth > 1 else ''}", [f"{n} of {len(ids)}" for n in solved])


def _companies(marked: Marked) -> None:
    print("\nCOMPANIES IN THE TEXT + LINKS ANSWERS, ALL RUNS: a description only\n")
    _row("", ARMS)
    gold = {q.question_id: q.gold for q in marked.questions}
    found = [
        [count_companies(gold[a.question_id], a.answer) for a in marked.of(arm, TEXT_LINKS)]
        for arm in ARMS
    ]
    _row("right", [str(sum(c.right for c in mine)) for mine in found])
    _row("missed", [str(sum(c.missed for c in mine)) for mine in found])
    _row("wrongly added", [str(sum(c.added for c in mine)) for mine in found])


def _cuts(marked: Marked, types: Sequence[str]) -> None:
    print("\nQUERY RESULTS CUT AT THE CHARACTER LIMIT, of all query results\n")
    _row("", ARMS)
    for type_ in types:
        _row(type_, [_cut(marked.of(arm, type_)) for arm in ARMS])


def _cut(attempts: Sequence[Attempt]) -> str:
    calls = [call for attempt in attempts for call in attempt.answer.calls]
    return f"{sum(call.result_cut for call in calls)} of {len(calls)}"


def _time_and_cost(marked: Marked, types: Sequence[str]) -> None:
    measures: dict[str, Callable[[Sequence[Attempt]], str]] = {
        "TOTAL TIME, median": lambda found: f"{median(a.answer.total_ms for a in found):,.0f} ms",
        "DATABASE TIME, median": lambda found: f"{median(a.answer.db_ms for a in found):,.0f} ms",
        "TOKENS IN, average": lambda found: f"{mean(a.answer.tokens.input for a in found):,.0f}",
        "TOKENS OUT, average": lambda found: f"{mean(a.answer.tokens.output for a in found):,.0f}",
        "COST OF ONE ANSWER, average": lambda found: f"${_paid(found) / len(found):.5f}",
    }
    for title, measure in measures.items():
        print(f"\n{title}\n")
        _row("", ARMS)
        for type_ in types:
            _row(type_, [measure(marked.of(arm, type_)) for arm in ARMS])
        _row("all of these", [measure(marked.of(arm)) for arm in ARMS])
    print()
    _row("Paid, all of these", [f"${_paid(marked.of(arm)):.2f}" for arm in ARMS])


def _paid(attempts: Sequence[Attempt]) -> Decimal:
    return sum((Decimal(attempt.paid_usd) for attempt in attempts), Decimal(0))


def _effort(build_effort: Mapping[str, Mapping[str, float]]) -> None:
    print("\nBUILD EFFORT (the router uses the three engines, so it needs all of it)\n")
    _row("", list(build_effort))
    found = list(build_effort.values())
    _row("Load time", [f"{effort['load_seconds']:.0f} s" for effort in found])
    _row("Storage", [f"{effort['storage_bytes'] / 1_000_000:.0f} MB" for effort in found])


def _extra(
    held: HeldOut, runs: int, main: Sequence[Attempt], extra: Sequence[Attempt], scorer: Scorer
) -> None:
    print("\nEXTRA TEST, WITHOUT READY-MADE TOOLS: a description only, no test and no winner\n")
    questions = [q for q in held.questions if q.type in EXTRA_TYPES]
    alone = [arm for arm in EXTRA_ARMS if arm not in ARMS]
    if missing := missing_attempts(questions, alone, runs, extra):
        print(f"Not complete yet: {missing} of {len(questions) * len(alone) * runs} answers are missing.")
        return
    marked = Marked(questions, [*main, *extra], scorer, {})
    for type_ in EXTRA_TYPES:
        _row(type_, EXTRA_ARMS)
        asked = len(marked.asked(type_))
        _row("  questions solved", [_score(len(marked.solved(a, type_)), asked) for a in EXTRA_ARMS])
        for outcome in (Outcome.WRONG, Outcome.ABSTAINED, Outcome.CUT_OFF, Outcome.NO_ANSWER):
            counts = [marked.outcomes(arm, type_)[outcome] for arm in EXTRA_ARMS]
            _row(f"  {outcome}", [str(count) for count in counts])
            if outcome == Outcome.WRONG:
                errors = [marked.format_errors(arm, type_) for arm in EXTRA_ARMS]
                _row("    format error only", [str(count) for count in errors])
        _row("  results cut", [_cut(marked.of(arm, type_)) for arm in EXTRA_ARMS])


def _bare_ids(
    questions: Sequence[Question], main: Sequence[Attempt], scorer: Scorer, judged: Judged
) -> None:
    """What the meaning scores would be if the right CIK counted as the name of the company."""
    print("\nEXTRA ANALYSIS, DECIDED AFTER THE RESULTS: meaning answers that are only a number\n")
    asked = [q for q in questions if q.type == MEANING]
    bare = bare_id_answers(asked, main)
    _row("answers", ARMS)
    for question_id in sorted({a.question_id for a in bare}):
        counts = Counter(a.arm for a in bare if a.question_id == question_id)
        _row(f"  {question_id}", [str(counts[arm]) for arm in ARMS])
    _row("  all", [str(sum(a.arm == arm for a in bare)) for arm in ARMS])
    accepted = verdicts_if_ids_counted(bare, judged.verdicts)
    _row("questions solved", ARMS)
    mark = _mark(MEANING, judged.check.reliable)
    for label, verdicts in (("  main score", judged.verdicts), ("  if the ID counted", accepted)):
        marked = Marked(asked, main, scorer, verdicts)
        solved = [len(marked.solved(arm, MEANING)) for arm in ARMS]
        _row(label, [_score(count, len(asked)) for count in solved], mark)
    print("The main score stays as it is. This is a description only: no test, and no winner.")


def bare_id_answers(meaning: Sequence[Question], main: Sequence[Attempt]) -> list[Attempt]:
    names = {question.question_id for question in meaning}
    return [a for a in main if a.question_id in names and _is_bare_id(a)]


def verdicts_if_ids_counted(
    bare: Sequence[Attempt], verdicts: VerdictByAttempt
) -> dict[tuple[str, str, int], Verdict]:
    accepted = dict(verdicts)
    for a in bare:
        if a.answer.answer[0].strip().lstrip("0") == COMPANY_ASKED.get(a.question_id):
            key = (a.question_id, a.arm, a.run)
            accepted[key] = replace(accepted[key], correct=True)
    return accepted


def _is_bare_id(attempt: Attempt) -> bool:
    given = attempt.answer.answer
    return not attempt.answer.abstained and len(given) == 1 and given[0].strip().isdecimal()


def _row(label: str, cells: Sequence[str], mark: str = "") -> None:
    cells = [*cells, mark]
    print(f"{label:<{LABEL}}{''.join(f'{cell:<{COLUMN}}' for cell in cells)}".rstrip())
