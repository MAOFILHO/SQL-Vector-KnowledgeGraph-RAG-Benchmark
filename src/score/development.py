"""The development score of each arm, worked out from saved answers. It calls no LLM."""

from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from decimal import Decimal
from statistics import mean, median

from src.attempts import Attempt, Question
from src.score.correct import TEXT_LINKS, TYPES, Companies, Outcome, Scorer, count_companies

LABEL, COLUMN = 26, 14  # characters


def average_of_types(outcomes: Mapping[str, Sequence[Outcome]]) -> float | None:
    """One number per arm. Every type has the same weight, however many questions it has."""
    shares = []
    for found in outcomes.values():
        scored = [outcome for outcome in found if outcome != Outcome.NOT_SCORED]
        if scored:
            shares.append(scored.count(Outcome.CORRECT) / len(scored))
    return mean(shares) if shares else None


def show_scores(questions: Sequence[Question], attempts: Sequence[Attempt], scorer: Scorer) -> None:
    """One column per arm. The verdicts saved with the attempts are not used."""
    asked = {question.question_id: question for question in questions}
    by_arm: dict[str, list[Attempt]] = {}
    for attempt in attempts:
        if attempt.question_id in asked:
            by_arm.setdefault(attempt.arm, []).append(attempt)
    if not by_arm:
        print("There are no saved answers to score.")
        return
    arms = list(by_arm.values())
    outcomes = [_outcomes(mine, asked, scorer) for mine in arms]
    companies = [_companies(mine, asked) for mine in arms]

    print(f"Development score\n\n{'':<{LABEL}}{''.join(f'{arm:<{COLUMN}}' for arm in by_arm).rstrip()}")
    _row("Questions answered", [f"{len(mine)} of {len(questions)}" for mine in arms])

    print("\nCorrect answers, by question type")
    for type_ in TYPES:
        _row(type_, [_share(found.get(type_, [])) for found in outcomes])
    averages = [
        average_of_types(found) if len(mine) == len(questions) else None
        for mine, found in zip(arms, outcomes, strict=True)
    ]
    _row("Average of the types", ["-" if a is None else f"{a:.0%}" for a in averages])

    counts = [Counter(o for found in mine.values() for o in found) for mine in outcomes]
    print("\nWhat happened to the answers that code can score")
    for outcome in Outcome:
        if outcome != Outcome.NOT_SCORED:
            _row(outcome, [str(count[outcome]) for count in counts])

    print("\nCompanies in the text + links answers (a description only, not a score)")
    _row("right", [str(sum(c.right for c in mine)) for mine in companies])
    _row("missed", [str(sum(c.missed for c in mine)) for mine in companies])
    _row("wrongly added", [str(sum(c.added for c in mine)) for mine in companies])

    def each(value: Callable[[Attempt], float]) -> list[list[float]]:
        return [[value(attempt) for attempt in mine] for mine in arms]

    print("\nTime and cost per question, all types")
    _row("Total time, median", [f"{median(v):,.0f} ms" for v in each(lambda a: a.answer.total_ms)])
    _row("Database time, median", [f"{median(v):,.0f} ms" for v in each(lambda a: a.answer.db_ms)])
    _row("Tokens in, average", [f"{mean(v):,.0f}" for v in each(lambda a: a.answer.tokens.input)])
    _row("Tokens out, average", [f"{mean(v):,.0f}" for v in each(lambda a: a.answer.tokens.output)])
    paid = [sum((Decimal(a.paid_usd) for a in mine), Decimal(0)) for mine in arms]
    _row("Paid, all answers", [f"${usd:.4f}" for usd in paid])


def _outcomes(
    attempts: Sequence[Attempt], asked: Mapping[str, Question], scorer: Scorer
) -> dict[str, list[Outcome]]:
    found: dict[str, list[Outcome]] = {}
    for attempt in attempts:
        question = asked[attempt.question_id]
        outcome = scorer.outcome(question.type, question.gold, attempt.answer)
        found.setdefault(question.type, []).append(outcome)
    return found


def _companies(attempts: Sequence[Attempt], asked: Mapping[str, Question]) -> list[Companies]:
    pairs = [(asked[attempt.question_id], attempt.answer) for attempt in attempts]
    return [count_companies(q.gold, answer) for q, answer in pairs if q.type == TEXT_LINKS]


def _share(outcomes: Sequence[Outcome]) -> str:
    if not outcomes:
        return "-"
    if Outcome.NOT_SCORED in outcomes:
        return "not scored"
    return f"{outcomes.count(Outcome.CORRECT)} of {len(outcomes)}"


def _row(label: str, cells: Sequence[str]) -> None:
    print(f"{label:<{LABEL}}{''.join(f'{cell:<{COLUMN}}' for cell in cells)}".rstrip())
