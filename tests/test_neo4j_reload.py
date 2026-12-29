"""Loading Neo4j again, with and without a failure. Needs Docker."""

from collections.abc import Iterator
from dataclasses import replace

import pytest

from src.config import Neo4jConfig
from src.load.counts import CountMismatch
from src.load.neo4j import load_neo4j
from src.load.normalise import Facts
from tests.neo4j_container import EXPECTED, assert_writes_are_rejected, contents, loaded_container


@pytest.fixture(scope="module")
def loaded(facts: Facts) -> Iterator[Neo4jConfig]:
    with loaded_container(facts, "test-reload", port_offset=2) as config:
        yield config


def test_failed_load_keeps_the_earlier_data_and_read_only(
    facts: Facts, loaded: Neo4jConfig
) -> None:
    before = contents(loaded)
    short = replace(facts, filings=facts.filings[:-1])
    with pytest.raises(CountMismatch, match=r"(?s)Neo4j.*filings: loaded 5,731, expected 5,732"):
        load_neo4j(short, loaded, EXPECTED)
    assert_writes_are_rejected(loaded)
    assert contents(loaded) == before


def test_loading_twice_gives_the_same_result_and_read_only(
    facts: Facts, loaded: Neo4jConfig
) -> None:
    before = contents(loaded)
    load_neo4j(facts, loaded, EXPECTED)
    assert_writes_are_rejected(loaded)
    assert contents(loaded) == before
