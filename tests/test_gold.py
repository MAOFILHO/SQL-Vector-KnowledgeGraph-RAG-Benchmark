"""The gold answers. The first three tests are the worked examples of SPEC section 5."""

import subprocess
import sys
from dataclasses import replace

import pytest

from src.gold.network import Network
from src.gold.records import Records
from src.load.normalise import Facts

LOCKHEED_MARTIN, OCCIDENTAL, CHENIERE = 936468, 797468, 3570
NCINO = 1902733


@pytest.fixture(scope="module")
def records(facts: Facts) -> Records:
    return Records(facts)


@pytest.fixture(scope="module")
def network(records: Records) -> Network:
    return Network(records)


def person(records: Records, name: str) -> int:
    (found,) = [cik for cik, known in records.insiders.items() if (known or "").lower() == name]
    return found


def test_most_distinct_directors(records: Records) -> None:
    winner = records.with_most(records.directors, records.companies)
    assert winner is not None
    assert records.companies[winner].name == "nCino, Inc."
    assert len(records.directors[winner]) == 29


def test_companies_in_an_industry(records: Records) -> None:
    assert len(records.in_industry("PHARMACEUTICAL PREPARATIONS")) == 336


def test_shortest_director_path(records: Records, network: Network) -> None:
    path = [
        LOCKHEED_MARTIN,
        person(records, "hollub vicki a."),
        OCCIDENTAL,
        person(records, "bailey vicky a"),
        CHENIERE,
    ]
    assert network.board_hops(LOCKHEED_MARTIN, CHENIERE) == 2
    assert network.is_shortest_path([str(i) for i in path], LOCKHEED_MARTIN, CHENIERE)


def test_a_tie_has_no_winner(records: Records) -> None:
    assert records.with_most({1: {10, 11}, 2: {12, 13}, 3: {14}}, [1, 2, 3]) is None
    assert records.with_most({1: {10, 11}, 2: {12, 13}, 3: {14}}, [1, 3]) == 1


@pytest.fixture(scope="module")
def small(facts: Facts) -> Network:
    """Companies 1 to 4. Directors 11 and 12 both join 1 and 2, 13 joins 2 and 3, and 14 is
    an officer of 3 and 4. Director 1 has the same number as company 1."""
    a_link = replace(facts.insider_links[0], is_director=True)
    links = [(11, 1), (11, 2), (12, 1), (12, 2), (13, 2), (13, 3), (1, 3), (1, 4)]
    return Network(
        Records(
            replace(
                facts,
                insider_links=[
                    *(replace(a_link, owner_cik=o, issuer_cik=c) for o, c in links),
                    replace(a_link, owner_cik=14, issuer_cik=1, is_director=False, is_officer=True),
                    replace(a_link, owner_cik=14, issuer_cik=3, is_director=False, is_officer=True),
                ],
            )
        )
    )


@pytest.mark.parametrize(
    ("path", "right"),
    [
        ("1 11 2 13 3", True),
        ("1 12 2 13 3", True),  # another shortest path
        ("0000000001 11 2 13 0003", True),  # SEC also writes IDs with zeros in front
        ("3 13 2 11 1", False),  # the wrong way round
        ("1 14 3", False),  # an officer, not a director
        ("1 13 3", False),  # 13 is not a director of 1
        ("1 11 2 12 1 11 2 13 3", False),  # every link exists, but it is too long
        ("1 2 3", False),  # no directors
        ("1 11 2", False),  # does not arrive
        ("1 Hollub 2 13 3", False),
        ("", False),
    ],
)
def test_any_shortest_path_with_real_links_passes(small: Network, path: str, right: bool) -> None:
    assert small.is_shortest_path(path.split(), 1, 3) is right


def test_a_director_is_never_mistaken_for_a_company_with_the_same_number(small: Network) -> None:
    assert small.board_hops(1, 4) == 3
    assert small.board_hops(1, 5) is None


def test_the_gold_code_uses_no_arm_and_no_database() -> None:
    """In a new process, because other tests import both."""
    code = (
        "import sys, src.gold.__main__\n"
        "banned = {'psycopg', 'neo4j', 'duckdb', 'pgvector', 'sqlite3', 'anthropic'}\n"
        "print([m for m in sys.modules if m.split('.')[0] in banned or m.startswith('src.arms')"
        " or m in {'src.load.postgres', 'src.load.neo4j', 'src.load.vector'}])"
    )
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)
    assert done.stdout.strip() == "[]"
