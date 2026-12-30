"""`make estimate`: money spent, money left, and the expected cost of what is still to do.

It works with the counts in config.yaml, so it never opens the questions.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal

from src.arms.arm import Tokens
from src.config import Config, ExpectedTokens, load_config
from src.spending import SAVED, Part, Spending, SpendingRecordIncomplete, cost, dollars

JUDGE = (Part.DEVELOPMENT_JUDGE, Part.TEST_JUDGE)


@dataclass(frozen=True)
class Remaining:
    part: Part
    planned: int  # answers of the arms, or answers to judge
    done: int
    each: Decimal
    measured_from: int  # how many paid ones `each` is the average of. 0: it is a guess

    @property
    def usd(self) -> Decimal:
        return max(self.planned - self.done, 0) * self.each


def cost_per_answer(config: Config, spending: Spending) -> tuple[Decimal, int]:
    """The average so far with the current model, and of how many answers. 0: it is a guess."""
    model = config.llm.arm_model
    # The check has another result limit, so its answers say nothing about the cost of the others.
    found = [a for a in spending.answers() if a.model == model and a.part != Part.VECTOR_CHECK]
    paid = [answer.usd for answer in found]
    return _average(paid, len(paid), _guess(config, model, config.spending.plan.tokens_per_answer))


def cost_per_judge_call(config: Config, spending: Spending) -> tuple[Decimal, int]:
    model, paid, calls = config.judge_model, [], 0
    for reservation in spending.reservations():
        if reservation.part in JUDGE and reservation.model == model and reservation.paid is not None:
            paid.append(reservation.paid)
            calls += reservation.calls
    guess = _guess(config, model, config.spending.plan.tokens_per_judge_call, batch=True)
    return _average(paid, calls, guess)


def remaining(config: Config, spending: Spending) -> list[Remaining]:
    plan = config.spending.plan
    planned = {
        Part.TUNING: plan.tuning_passes * plan.development_questions * plan.arms,
        Part.DEVELOPMENT_JUDGE: (
            plan.development_judge_rounds
            * (
                plan.judged_development_questions * plan.arms
                + plan.answers_written_to_check_the_judge
            )
        ),
        Part.TEST_RUN: plan.test_questions * plan.arms * plan.test_runs,
        Part.TEST_WITHOUT_TEMPLATES: (
            plan.questions_without_templates * plan.arms_without_templates * plan.test_runs
        ),
        Part.TEST_JUDGE: plan.judged_test_questions * plan.arms * plan.test_runs,
    }
    answer, judge_call = cost_per_answer(config, spending), cost_per_judge_call(config, spending)
    rows = []
    for part, count in planned.items():
        if part in JUDGE:
            done = sum(r.calls for r in spending.reservations() if r.part == part)
        else:
            done = sum(a.part == part for a in spending.answers())
        rows.append(Remaining(part, count, done, *(judge_call if part in JUDGE else answer)))
    return rows


def left_for_tuning(config: Config, spending: Spending) -> Decimal:
    """The expected cost of everything else is set aside first. Below zero: that does not fit."""
    others = sum((r.usd for r in remaining(config, spending) if r.part != Part.TUNING), Decimal(0))
    used = spending.spent(Part.TUNING) + spending.spent(Part.VECTOR_CHECK)
    of_its_own = config.spending.max_tuning_usd - used
    return min(of_its_own, spending.left() - others)


def show(config: Config, spending: Spending) -> None:
    rows = remaining(config, spending)
    limit, left = spending.config.max_spend_usd, spending.left()
    print(f"Limit for the whole project  ${limit:.2f}  (max_spend_usd in config.yaml)")
    print(f"Spent so far                 {dollars(spending.spent())}")
    if checked := spending.spent(Part.VECTOR_CHECK):
        print(f"  of which the {Part.VECTOR_CHECK}  {dollars(checked)}  (part of the money for tuning)")
    if held := spending.held():
        print(f"  of which held              {dollars(held)}  (calls whose real cost is not known)")
    print(f"Left                         {dollars(left)}\n")

    print(f"{'Part':<20}{'Planned':>9}{'Done':>7}{'Cost each':>12}{'Still to pay':>14}   Cost each is")
    for row in rows:
        source = f"measured on {row.measured_from}" if row.measured_from else "a guess"
        print(
            f"{row.part:<20}{row.planned:>9,}{row.done:>7,}{f'${row.each:.5f}':>12}"
            f"{f'${row.usd:.2f}':>14}   {source}"
        )
    total = sum((row.usd for row in rows), Decimal(0))
    print(f"{'Total':<48}{f'${total:.2f}':>14}\n")
    for_tuning = max(left_for_tuning(config, spending), Decimal(0))
    print(f"Tuning may still use         ${for_tuning:.2f}  (at most ${config.spending.max_tuning_usd:.2f} in all)\n")
    try:
        spending.check_record()
    except SpendingRecordIncomplete as incomplete:
        print(f"WARNING: the money spent above is too low. {incomplete}")
        return
    if total > left:
        print(f"It DOES NOT FIT: ${total - left:.2f} too much. Ask the owner before any paid run.")
    else:
        print(f"It fits. If it is right, ${left - total:.2f} will not be used.")


def _guess(config: Config, model: str, tokens: ExpectedTokens, batch: bool = False) -> Decimal:
    return cost(config.spending, model, Tokens(tokens.input, tokens.output), batch)


def _average(paid: Sequence[Decimal], count: int, guess: Decimal) -> tuple[Decimal, int]:
    return (sum(paid, Decimal(0)) / count, count) if count else (guess, 0)


if __name__ == "__main__":
    settings = load_config()
    show(settings, Spending(SAVED, settings.spending))
