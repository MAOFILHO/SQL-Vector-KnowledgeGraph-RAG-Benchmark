"""The real engines on throwaway databases. Needs Docker."""

import time
from collections.abc import Iterator
from contextlib import AbstractContextManager

import pytest

from src.config import load_config
from src.speed.engines import (
    STYLES,
    Engine,
    QueryTimeout,
    Style,
    open_duckdb,
    open_neo4j,
    open_postgres,
)
from src.speed.network import Network

CONFIG = load_config()
LIMIT = 2.0

# 0 -> 1 -> 3 -> 4 -> 5 -> 6 -> 7, also 0 -> 2 -> 3, and 4 -> 0 closes a circle.
# 8 points at 0 but cannot be reached. 9 has no links.
DRAWN = Network(
    nodes=10,
    links=[(0, 1), (0, 2), (1, 3), (2, 3), (3, 4), (4, 0), (4, 5), (5, 6), (6, 7), (8, 0)],
    seed=0,
)
# From node 0, counted by hand: {1,2}, then 3, 4, 5, 6 and 7. The start never counts.
WITHIN_HOPS_OF_0 = [2, 3, 4, 5, 6, 7]

# Each would take hours.
ENDLESS_SQL = """SELECT count(*) FROM range(1000000) AS a(x), range(1000000) AS b(y),
                 range(1000) AS c(z) WHERE x + y + z = 7"""
ENDLESS = {
    "postgres": ENDLESS_SQL.replace("range(", "generate_series(1, "),
    "duckdb": ENDLESS_SQL,
    "neo4j": "UNWIND range(1, 1000000000) AS a UNWIND range(1, 1000) AS b RETURN count(*)",
}


@pytest.fixture(scope="module", params=["postgres", "duckdb", "neo4j"])
def engine(request: pytest.FixtureRequest) -> Iterator[Engine]:
    opened: AbstractContextManager[Engine]
    if request.param == "postgres":
        opened = open_postgres(CONFIG.postgres, LIMIT, database="benchmark_speed_test")
    elif request.param == "duckdb":
        opened = open_duckdb(LIMIT)
    else:
        opened = open_neo4j(CONFIG.neo4j, LIMIT, name="test-speed", port_offset=5)
    with opened as ready:
        yield ready


@pytest.mark.parametrize("style", STYLES)
def test_counts_the_nodes_within_each_depth(engine: Engine, style: Style) -> None:
    engine.load(DRAWN)
    assert [engine.reached(style, 0, hops) for hops in range(1, 7)] == WITHIN_HOPS_OF_0
    assert engine.reached(style, 8, 1) == 1
    assert engine.reached(style, 7, 6) == 0


def test_loading_again_replaces_the_network(engine: Engine) -> None:
    engine.load(DRAWN)
    engine.load(Network(nodes=3, links=[(0, 1)], seed=0))
    assert engine.reached("simple", 0, 6) == 1


def test_a_query_is_stopped_at_the_limit_and_the_engine_still_works(engine: Engine) -> None:
    engine.load(DRAWN)
    begin = time.monotonic()
    with pytest.raises(QueryTimeout):
        engine.ask(ENDLESS[engine.name])
    assert time.monotonic() - begin < LIMIT + 10
    assert engine.reached("optimised", 0, 6) == 7


def test_names_and_versions_are_known(engine: Engine) -> None:
    assert engine.name in {"postgres", "duckdb", "neo4j"}
    assert engine.version[0].isdigit()
