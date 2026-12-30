"""`make estimate`, checked against the table in SPEC section 9."""

from dataclasses import replace
from decimal import Decimal
from pathlib import Path

import pytest

from src.arms.arm import Tokens
from src.config import load_config
from src.estimate import left_for_tuning, remaining, show
from src.spending import Part, Spending

CONFIG = load_config()
HAIKU, SONNET = CONFIG.llm.arm_model, CONFIG.judge_model


def spending(path: Path) -> Spending:
    return Spending(path / "spending.jsonl", CONFIG.spending)


def test_the_first_estimate_is_the_table_in_the_spec(tmp_path: Path) -> None:
    rows = {row.part: row for row in remaining(CONFIG, spending(tmp_path))}
    assert {part: row.planned for part, row in rows.items()} == {
        Part.TUNING: 448,
        Part.DEVELOPMENT_JUDGE: 80,
        Part.TEST_RUN: 1_680,
        Part.TEST_WITHOUT_TEMPLATES: 360,
        Part.TEST_JUDGE: 240,
    }
    assert {part: round(row.usd, 2) for part, row in rows.items()} == {
        Part.TUNING: Decimal("0.27"),
        Part.DEVELOPMENT_JUDGE: Decimal("0.36"),
        Part.TEST_RUN: Decimal("1.02"),
        Part.TEST_WITHOUT_TEMPLATES: Decimal("0.22"),
        Part.TEST_JUDGE: Decimal("1.08"),
    }


def test_paid_answers_replace_the_guess_and_leave_less_to_do(tmp_path: Path) -> None:
    now = spending(tmp_path)
    for _ in range(4):
        now.record_answer(Part.TUNING, HAIKU, Decimal("0.002"))
    now.record_answer(Part.TUNING, "another-model", Decimal("9"))
    judged = now.reserve(Part.TEST_JUDGE, SONNET, [Tokens(9_000, 9_000)] * 2, batch=True)
    waiting = {row.part: row for row in remaining(CONFIG, now)}[Part.TEST_JUDGE]
    assert waiting.done == 2 and waiting.each == Decimal("0.0045")  # sent, cost not known yet
    now.settle(judged, [Tokens(0, 2_000)] * 2)
    rows = {row.part: row for row in remaining(CONFIG, now)}
    assert rows[Part.TUNING].done == 5
    assert rows[Part.TUNING].usd == 443 * Decimal("0.002")
    assert rows[Part.TEST_RUN].usd == 1_680 * Decimal("0.002")
    assert rows[Part.TEST_JUDGE].usd == 238 * Decimal("0.01")
    assert rows[Part.TEST_JUDGE].measured_from == 2


def test_the_vector_check_uses_money_for_tuning_but_changes_no_estimate(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    now = spending(tmp_path)
    now.record_answer(Part.TUNING, HAIKU, Decimal("0.001"))
    before, left = remaining(CONFIG, now), left_for_tuning(CONFIG, now)
    tokens = [Tokens(0, 400_000)]  # $0.20
    now.settle(now.reserve(Part.VECTOR_CHECK, HAIKU, tokens), tokens)
    now.record_answer(Part.VECTOR_CHECK, HAIKU, Decimal("0.20"))
    assert remaining(CONFIG, now) == before
    assert left_for_tuning(CONFIG, now) == left - Decimal("0.20")
    show(CONFIG, now)
    assert "vector check  $0.20" in capsys.readouterr().out


def test_more_work_than_planned_is_not_negative(tmp_path: Path) -> None:
    config = replace(
        CONFIG,
        spending=replace(CONFIG.spending, plan=replace(CONFIG.spending.plan, tuning_passes=0)),
    )
    now = spending(tmp_path)
    now.record_answer(Part.TUNING, HAIKU, Decimal("0.002"))
    assert {row.part: row for row in remaining(config, now)}[Part.TUNING].usd == 0


def test_it_prints_spent_left_and_every_part(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    now = spending(tmp_path)
    now.settle(now.reserve(Part.TUNING, HAIKU, [Tokens(0, 3_000_000)]), [Tokens(0, 3_000_000)])
    show(CONFIG, now)
    printed = capsys.readouterr().out
    assert "Spent so far" in printed and "$1.50" in printed and "$8.50" in printed
    assert all(part in printed for part in Part if part != Part.VECTOR_CHECK)
    assert "It fits" in printed


def test_it_warns_when_the_rest_does_not_fit(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    now = spending(tmp_path)
    now.reserve(Part.TUNING, HAIKU, [Tokens(0, 16_000_000)])  # $8
    show(CONFIG, now)
    assert "DOES NOT FIT" in capsys.readouterr().out


def test_it_warns_when_the_record_does_not_cover_the_saved_answers(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / "attempts.jsonl").write_text('{"paid_usd": "1.25"}\n')
    show(CONFIG, spending(tmp_path))
    printed = capsys.readouterr().out
    assert "WARNING" in printed and "$1.25" in printed
    assert "It fits" not in printed
