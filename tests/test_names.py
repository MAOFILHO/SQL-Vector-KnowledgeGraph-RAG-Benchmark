"""Everyday names. Each must point to one record, or be None. No name here is from the test set."""

from collections import Counter

import pytest

from src.gold.names import FirmNames, IndustryNames, InsiderNames, everyday_firm, everyday_industry
from src.load.normalise import Facts


@pytest.mark.parametrize(
    ("stored", "everyday"),
    [
        ("SKYWORKS SOLUTIONS, INC.", "Skyworks Solutions"),
        ("SALESFORCE.COM, INC.", "Salesforce"),
        ("LOCKHEED MARTIN CORP", "Lockheed Martin"),
        ("DANAHER CORP /DE/", "Danaher"),
        ("BANK OF NEW YORK MELLON CORP", "Bank of New York Mellon"),
        ("QCR HOLDINGS INC", "QCR Holdings"),
        ("nCino, Inc.", "nCino"),
        ("Mountain Crest Acquisition Corp. III", "Mountain Crest Acquisition Corp. III"),
    ],
)
def test_companies(stored: str, everyday: str) -> None:
    assert everyday_firm(stored) == everyday


def test_a_company_name_inside_another_one_is_not_clear() -> None:
    names = FirmNames({1: "EDISON CO", 2: "Con Edison, Inc.", 3: "BLUE BIRD CORP", 4: None})
    assert [names.of(key) for key in (1, 2, 3, 4)] == [None, "Con Edison", "Blue Bird", None]


@pytest.mark.parametrize(
    ("others", "everyday"),
    [
        ([], "Stephen Steinour"),
        (["STEINOUR JAMES", "Hall Stephen D"], "Stephen Steinour"),
        (["Steinour Stephen B."], "Stephen D. Steinour"),
        (["STEINOUR STEPHEN B JR"], "Stephen D. Steinour"),
        (["STEINOUR STEPHEN"], None),  # could be either
        (["STEINOUR STEPHEN DAVID"], None),  # the initial does not help
        (["Stephen B Steinour"], "Stephen D. Steinour"),  # stored the other way round
        (["STEINOUR S D"], None),
        (["Stephen Steinour Family Trust"], "Stephen D. Steinour"),
    ],
)
def test_people_with_the_same_first_and_last_name(others: list[str], everyday: str | None) -> None:
    names = {1: "STEINOUR STEPHEN D", **dict(enumerate(others, start=2))}
    assert InsiderNames(names).of(1) == everyday


@pytest.mark.parametrize(
    ("stored", "everyday"),
    [
        ("MCADAM J KEITH", "J. Keith McAdam"),
        ("ROGERS JOHN W JR", "John Rogers"),
        ("O'BRIEN PATRICK", "Patrick O'Brien"),
        ("SMITH-JONES ANNA", "Anna Smith-Jones"),
        ("Walsh Paul J.", "Paul Walsh"),
        ("SMITH J", None),
        ("CITIGROUP", None),
        ("APACHE CORP", None),  # a firm
    ],
)
def test_people(stored: str, everyday: str | None) -> None:
    assert InsiderNames({1: stored}).of(1) == everyday


def test_names_with_a_hyphen_or_an_apostrophe_are_compared_too() -> None:
    stored = ["O'BRIEN ANN", "OBrien Ann", "SMITH-JONES LI", "Smith Jones Li"]
    names = InsiderNames(dict(enumerate(stored)))
    assert [names.of(key) for key in range(4)] == [None] * 4


@pytest.mark.parametrize(
    ("stored", "everyday"),
    [
        ("SERVICES-HELP SUPPLY SERVICES", "help supply services"),
        ("RETAIL-RETAIL STORES, NEC", "retail stores"),
        ("LUMBER & WOOD PRODUCTS (NO FURNITURE)", "lumber and wood products (not furniture)"),
    ],
)
def test_industries(stored: str, everyday: str) -> None:
    assert everyday_industry(stored) == everyday


def test_an_industry_that_could_be_two_is_not_clear() -> None:
    names = IndustryNames({"WHOLESALE-DURABLE GOODS", "WHOLESALE-DURABLE GOODS, NEC", "TIRES"})
    assert names.of("WHOLESALE-DURABLE GOODS, NEC") is None
    assert names.of("TIRES") == "tires"


def test_no_two_records_get_the_same_everyday_name(facts: Facts) -> None:
    companies = FirmNames({c.cik: c.name for c in facts.companies})
    insiders = InsiderNames({i.owner_cik: i.name for i in facts.insiders})
    stored = {c.sic_description for c in facts.companies if c.sic_description}
    industries = IndustryNames(stored)
    for found in (
        [companies.of(c.cik) for c in facts.companies],
        [insiders.of(i.owner_cik) for i in facts.insiders],
        [industries.of(name) for name in stored],
    ):
        clear = [name.lower() for name in found if name]
        assert len(clear) > len(found) / 2
        assert [name for name, count in Counter(clear).items() if count > 1] == []
