"""The saved project total and its hard stop. No call here is real."""

import json
import multiprocessing
from dataclasses import replace
from decimal import Decimal
from pathlib import Path

import pytest

from src.arms.arm import Tokens
from src.config import load_config
from src.spending import Part, Spending, SpendingLimitReached, cost

CONFIG = load_config().spending
HAIKU, SONNET = "claude-haiku-5-5", "claude-sonnet-5-6"
MILLION = 1_000_000
ONE_DOLLAR = Tokens(0, 2_000_000)  # of Haiku output, at $0.50 per million


def spending(path: Path, limit: str = "10") -> Spending:
    return Spending(path, replace(CONFIG, max_spend_usd=Decimal(limit)))


def spend(on: Spending, tokens: Tokens, part: Part = Part.TUNING) -> None:
    on.settle(on.reserve(part, HAIKU, [tokens]), [tokens])


@pytest.mark.parametrize(
    ("model", "tokens", "batch", "usd"),
    [
        (HAIKU, Tokens(100_000, 0), False, "0.01"),
        (HAIKU, Tokens(0, MILLION), False, "0.50"),
        (HAIKU, Tokens(100_001, 0), False, "0.0500005"),  # one token over: 5 times the price
        (HAIKU, Tokens(200_000, 10_000), False, "0.125"),  # the output costs 5 times as much too
        (SONNET, Tokens(MILLION, MILLION), False, "12"),
        (SONNET, Tokens(MILLION, MILLION), True, "6"),
    ],
)
def test_cost_follows_the_price_list(model: str, tokens: Tokens, batch: bool, usd: str) -> None:
    assert cost(CONFIG, model, tokens, batch) == Decimal(usd)


def test_a_model_without_a_price_is_refused(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="claude-new"):
        spending(tmp_path / "s").reserve(Part.TUNING, "claude-new", [ONE_DOLLAR])


def test_the_total_covers_every_part_and_survives_a_restart(tmp_path: Path) -> None:
    before = spending(tmp_path / "s")
    for part in Part:
        spend(before, ONE_DOLLAR, part)
    after = spending(tmp_path / "s")
    assert after.spent() == before.spent() == len(Part)
    assert after.left() == 10 - len(Part)
    assert {part: after.spent(part) for part in Part} == dict.fromkeys(Part, 1)


def test_the_ten_dollar_stop(tmp_path: Path) -> None:
    """Just before the limit, at the limit, and after a restart. `pytest -s` shows the steps."""

    def show(step: str) -> None:
        print(f"{step:<58} spent ${now.spent():.2f}, left ${now.left():.2f}")

    now = spending(tmp_path / "s")
    print()
    for _ in range(9):
        spend(now, ONE_DOLLAR)
    show("9 calls of $1.00 were made")
    assert now.spent() == 9

    with pytest.raises(SpendingLimitReached) as stopped:
        now.reserve(Part.TEST_RUN, HAIKU, [Tokens(0, 2_000_002)])
    show("JUST BEFORE: a call that could cost $1.000001 is refused")
    print(f"    {stopped.value}")
    assert now.spent() == 9

    spend(now, ONE_DOLLAR, Part.TEST_RUN)
    show("AT THE LIMIT: a call that costs $1.00 at most just fits")
    assert now.spent() == 10
    assert now.left() == 0

    one_token = Tokens(1, 0)
    with pytest.raises(SpendingLimitReached):
        now.reserve(Part.TEST_RUN, HAIKU, [one_token])
    show("AT THE LIMIT: a call of one single token is refused")

    now = spending(tmp_path / "s")
    for part in Part:
        with pytest.raises(SpendingLimitReached):
            now.reserve(part, HAIKU, [one_token])
    show("AFTER A RESTART: every call is still refused")
    assert now.spent() == 10
    assert now.left() == 0


def test_the_real_cost_replaces_the_reservation(tmp_path: Path) -> None:
    now = spending(tmp_path / "s")
    reserved = now.reserve(Part.TUNING, HAIKU, [ONE_DOLLAR])
    assert now.spent() == 1
    assert now.held() == 1
    now.settle(reserved, [Tokens(0, 1_000)])
    assert now.spent() == Decimal("0.0005")
    assert now.held() == 0


def test_a_call_that_was_not_billed_costs_nothing(tmp_path: Path) -> None:
    now = spending(tmp_path / "s")
    now.settle(now.reserve(Part.TUNING, HAIKU, [ONE_DOLLAR]), [])
    assert now.spent() == 0


def test_a_crash_during_a_call_keeps_its_highest_cost(tmp_path: Path) -> None:
    spending(tmp_path / "s").reserve(Part.TUNING, HAIKU, [ONE_DOLLAR])
    assert spending(tmp_path / "s").spent() == 1


def test_a_whole_batch_is_reserved_before_it_is_sent_and_paid_after_a_restart(
    tmp_path: Path,
) -> None:
    now = spending(tmp_path / "s", limit="1")
    each = Tokens(0, 100_000)  # $0.50 at the batch price
    with pytest.raises(SpendingLimitReached):
        now.reserve(Part.TEST_JUDGE, SONNET, [each] * 3, batch=True)
    assert now.spent() == 0
    reserved = now.reserve(Part.TEST_JUDGE, SONNET, [each] * 2, batch=True)
    assert now.left() == 0

    later = spending(tmp_path / "s", limit="1")
    later.settle(reserved, [Tokens(0, 1_000)])  # the other one failed, which is not billed
    later.settle(reserved, [Tokens(0, 1_000)])  # collecting it twice changes nothing
    assert later.spent() == Decimal("0.005")


def test_two_programs_share_one_total(tmp_path: Path) -> None:
    one, other = spending(tmp_path / "s", "1"), spending(tmp_path / "s", "1")
    spend(one, ONE_DOLLAR)
    with pytest.raises(SpendingLimitReached):
        other.reserve(Part.TUNING, HAIKU, [Tokens(1, 0)])


def _reserve_many(path: Path) -> None:
    now = spending(path)
    for _ in range(25):
        try:
            now.reserve(Part.TUNING, HAIKU, [Tokens(0, 200_000)])  # $0.10
        except SpendingLimitReached:
            return


def test_programs_that_reserve_at_the_same_moment_cannot_pass_the_limit(tmp_path: Path) -> None:
    context = multiprocessing.get_context("spawn")
    programs = [context.Process(target=_reserve_many, args=(tmp_path / "s",)) for _ in range(5)]
    for program in programs:
        program.start()
    for program in programs:
        program.join()
    assert spending(tmp_path / "s").spent() == 10


def test_a_line_cut_off_by_a_crash_is_dropped(tmp_path: Path) -> None:
    path = tmp_path / "s"
    now = spending(path)
    spend(now, ONE_DOLLAR)
    reserved = now.reserve(Part.TUNING, HAIKU, [ONE_DOLLAR])
    now.settle(reserved, [Tokens(0, 1)])
    path.write_bytes(path.read_bytes()[:-10])
    after = spending(path)
    assert after.spent() == 2  # the second call counts at its highest cost again
    spend(after, ONE_DOLLAR)
    assert spending(path).spent() == 3


def test_a_damaged_record_stops_the_program(tmp_path: Path) -> None:
    path = tmp_path / "s"
    spend(spending(path), ONE_DOLLAR)
    path.write_text("nonsense\n" + path.read_text())
    with pytest.raises(ValueError, match="line 1"):
        spending(path)


def test_a_record_that_disappears_during_a_run_stops_the_program(tmp_path: Path) -> None:
    now = spending(tmp_path / "s")
    spend(now, ONE_DOLLAR)
    (tmp_path / "s").unlink()
    with pytest.raises(ValueError, match="shorter"):
        now.reserve(Part.TUNING, HAIKU, [ONE_DOLLAR])


def test_the_record_can_be_read_by_a_person(tmp_path: Path) -> None:
    spend(spending(tmp_path / "s"), ONE_DOLLAR)
    reserved, paid = map(json.loads, (tmp_path / "s").read_text().splitlines())
    assert (reserved["event"], reserved["part"], reserved["highest_usd"]) == ("reserved", "tuning", "1")
    assert (paid["event"], paid["usd"], paid["output_tokens"]) == ("paid", "1", 2_000_000)
