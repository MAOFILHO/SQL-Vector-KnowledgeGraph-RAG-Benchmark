"""The corrected roles on the real data. Expected numbers are from SPEC section 3."""

from collections import defaultdict

import pytest

from src.load.normalise import Facts

LOCKHEED_MARTIN = 936468
Network = dict[int, set[int]]


@pytest.fixture(scope="module")
def boards(facts: Facts) -> Network:
    """The companies of each director."""
    found: Network = defaultdict(set)
    for x in facts.insider_links:
        if x.is_director:
            found[x.owner_cik].add(x.issuer_cik)
    return found


@pytest.fixture(scope="module")
def neighbours(boards: Network) -> Network:
    found: Network = defaultdict(set)
    for companies in boards.values():
        for company in companies:
            found[company] |= companies - {company}
    return found


def hops(neighbours: Network, start: int) -> list[set[int]]:
    """The companies first reached at 1, 2, 3 ... board hops."""
    seen, levels = {start}, [{start}]
    while levels[-1]:
        levels.append({n for c in levels[-1] for n in neighbours[c]} - seen)
        seen |= levels[-1]
    return levels[1:-1]


def test_every_role_named_in_the_relationship_is_set(facts: Facts) -> None:
    for x in facts.insider_links:
        text = x.relationship or ""
        assert (x.is_director, x.is_officer, x.is_ten_pct_owner, x.is_other) == (
            "Director" in text,
            "Officer" in text,
            "TenPercentOwner" in text,
            "Other" in text,
        )


def test_directors_on_two_or_more_boards(boards: Network) -> None:
    assert sum(len(companies) > 1 for companies in boards.values()) == 1_837


def test_largest_group_joined_by_directors(neighbours: Network) -> None:
    left, largest = set(neighbours), 0
    while left:
        start = left.pop()
        group = {start}.union(*hops(neighbours, start))
        left -= group
        largest = max(largest, len(group))
    assert largest == 1_203


def test_companies_within_three_hops_of_lockheed_martin(neighbours: Network) -> None:
    assert [len(level) for level in hops(neighbours, LOCKHEED_MARTIN)[:3]] == [3, 16, 53]
