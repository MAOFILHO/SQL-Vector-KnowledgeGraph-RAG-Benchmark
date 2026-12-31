"""REPORT.md: up to date with the saved results, and true to the rules of SPEC section 6."""

import re

import pytest

from src.config import ROOT, load_config
from src.held_out import read_questions
from src.load.normalise import Facts
from src.report.__main__ import CHARTS, PLACE, REPORT, TEMPLATE, fill
from src.report.values import all_values, load


@pytest.fixture(scope="module")
def values(facts: Facts) -> dict[str, str]:
    return all_values(load(load_config(), read_questions(), facts))


def test_the_report_is_what_the_saved_results_give(values: dict[str, str]) -> None:
    template = TEMPLATE.read_text(encoding="utf-8")
    assert REPORT.read_text(encoding="utf-8") == fill(template, values), "Run `make report`."


def test_a_missing_value_stops_the_report() -> None:
    with pytest.raises(ValueError, match="solved"):
        fill("{{solved}} questions", {})
    with pytest.raises(ValueError, match="never uses"):
        fill("Questions", {"solved": "3"})


def test_no_result_is_typed_by_hand() -> None:
    """Digits outside the values are only names, the planned design and small hop counts."""
    text = PLACE.sub("", TEMPLATE.read_text(encoding="utf-8"))
    text = re.sub(r"\]\([^)]*\)|<!--.*?-->|\bNeo4j\b", "", text)
    allowed = (
        r"form 10-K|95%|100–100%|early 2022|January 2022|[Rr]uns? [123]( and [23])?|2026-12-31|about 14 times|20 or 40"
        r"|10 links per node|100 links per node|25 links|\b[3-6] hops|5 and 6 hops|times at 5"
        r"|1,000 answers|15% or less|only 20\b|1 hop in every|gap at [46]|about 1 ms|^\*\*[12]\."
    )
    left = re.sub(allowed, "", text, flags=re.MULTILINE)
    assert not re.findall(r".{0,30}\d.{0,30}", left)


def test_every_meaning_score_is_marked_and_nothing_is_called_equal() -> None:
    report = REPORT.read_text(encoding="utf-8")
    assert "equal" not in report.lower()
    unmarked = [
        line for line in report.splitlines()
        if re.match(r"\| (\*\*)?meaning", line) and "not reliable" not in line
    ]  # fmt: skip
    # Time, cost, tokens and cut results do not depend on the judge.
    assert len(unmarked) == 4 and not any("%" in line for line in unmarked)


def test_every_picture_and_link_exists() -> None:
    found = re.findall(r"\]\(([^)#]+)\)", REPORT.read_text(encoding="utf-8"))
    assert {"results/report/solved.svg", "results/speed/run-3-postgres-traversal/sweep.svg"} <= set(found)
    assert all((ROOT / path).exists() for path in found)
    assert {path.name for path in CHARTS.iterdir()} == {
        "solved.svg",
        "speed-10-links.svg",
        "speed-100-links.svg",
    }
