"""The real engines on throwaway databases. Needs Docker."""

import time
from collections.abc import Iterator
from contextlib import AbstractContextManager

import pytest

from src.config import load_config
from src.speed.engines import (
    STYLES,
    Engine,
    Postgres,
    OutOfSpace,
    QueryTimeout,
    Style,
    open_duckdb,
    open_neo4j,
    open_postgres,
)
from src.speed.network import Network, generate
from src.speed.reached import count_reached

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
        opened = open_postgres(LIMIT, name="test-speed-postgres", port_offset=3)
    elif request.param == "duckdb":
        opened = open_duckdb(LIMIT)
    else:
        opened = open_neo4j(CONFIG.neo4j, LIMIT, name="test-speed", port_offset=5)
    with opened as ready:
        yield ready


@pytest.mark.parametrize("style", (*STYLES, "traversal"))
def test_counts_the_nodes_within_each_depth(engine: Engine, style: Style) -> None:
    if style not in engine.styles:
        pytest.skip(f"{engine.name} has no {style} style")
    engine.load(DRAWN)
    assert [engine.reached(style, 0, hops) for hops in range(1, 7)] == WITHIN_HOPS_OF_0
    assert engine.reached(style, 8, 1) == 1
    assert engine.reached(style, 7, 6) == 0


def test_every_optimised_style_counts_the_same_on_a_generated_network(engine: Engine) -> None:
    """The right counts come from plain Python, so no engine is the judge of the others."""
    network = generate(500, 10, seed=7)
    engine.load(network)
    for start in network.starts(5):
        expected = count_reached(network, start, 6)
        for style in engine.styles:
            if style != "simple":  # follows every route, which is slow here
                found = [engine.reached(style, start, hops) for hops in range(1, 7)]
                assert found == expected, style


def test_the_traversal_follows_each_node_once_and_the_recursive_query_does_not(
    engine: Engine,
) -> None:
    if not isinstance(engine, Postgres):
        pytest.skip("only Postgres has both")
    # A circle of three nodes: after 3 hops there is nothing new.
    engine.load(Network(nodes=3, links=[(0, 1), (1, 2), (2, 0)], seed=0))
    traversal, recursive = (engine.plan(style, 0, 6) for style in ("traversal", "optimised"))
    # Hops 1 and 2 add a node, hop 3 adds none and ends the search. One more plan is for the start
    # and one for the call. The recursive query goes round the circle until the last hop.
    assert traversal.count("Query Text: INSERT INTO visited") == 4
    assert "Recursive Union" in recursive and "rows=7" in recursive
    assert engine.reached("traversal", 0, 6) == engine.reached("optimised", 0, 6) == 2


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


def test_the_memory_and_disk_settings_are_read_from_the_engine(engine: Engine) -> None:
    expected = {
        "postgres": {"shared_buffers": "1GB", "work_mem": "256MB", "temp_file_limit": "3GB"},
        "duckdb": {"threads": "2"},
        "neo4j": {"server.memory.heap.max_size": "1.00GiB"},
    }[engine.name]
    assert expected.items() <= engine.settings.items()


def test_running_out_of_space_keeps_the_full_error_text(engine: Engine) -> None:
    if engine.name == "neo4j":
        pytest.skip("no query here fills the memory of Neo4j safely")
    query, limit, usual = {
        "postgres": (
            "SELECT count(*) FROM (SELECT g FROM generate_series(1, 100000000) g ORDER BY -g) s",
            "SET temp_file_limit = '10MB'",
            "SET temp_file_limit = '3GB'",
        ),
        "duckdb": (
            "SELECT count(*) FROM (SELECT DISTINCT range + 1 FROM range(50000000))",
            "SET memory_limit = '20MB'",
            "SET memory_limit = '2GB'",
        ),
    }[engine.name]
    connection = getattr(engine, "_connection")  # noqa: B009
    connection.execute(limit)
    if engine.name == "duckdb":
        connection.execute("SET max_temp_directory_size = '1MB'")
    try:
        with pytest.raises(OutOfSpace, match=r"(?i)temporary file size|memory"):
            engine.ask(query)
    finally:
        connection.execute(usual)
        if engine.name == "duckdb":
            connection.execute("SET max_temp_directory_size = '3GB'")
