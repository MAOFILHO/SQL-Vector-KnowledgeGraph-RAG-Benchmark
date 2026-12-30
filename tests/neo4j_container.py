"""Throwaway Neo4j containers for the tests, which never touch the benchmark one.

Neo4j Community has a single user database, so a test database beside the real one is not possible.
Each test file has its own container, so the files can run at the same time.
"""

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import replace
from typing import Any, LiteralString

import pytest
from neo4j import Query
from neo4j.exceptions import ClientError

from src.config import Neo4jConfig, load_config
from src.containers import temporary_neo4j
from src.load.neo4j import admin_session, arms_session, load_neo4j
from src.load.normalise import Facts

CONFIG = load_config()
EXPECTED = CONFIG.dataset.expected_counts


@contextmanager
def loaded_container(facts: Facts, name: str, port_offset: int) -> Iterator[Neo4jConfig]:
    # A short limit, so that the test of it is quick.
    base = replace(CONFIG.neo4j, arms_timeout_seconds=3)
    with temporary_neo4j(base, name, port_offset) as config:
        result = load_neo4j(facts, config, EXPECTED)
        assert result.counts == EXPECTED
        assert result.seconds > 0
        assert result.storage_bytes > 10_000_000
        yield config


def rows(config: Neo4jConfig, query: LiteralString) -> list[list[Any]]:
    with arms_session(config) as arms:
        # The first query after a restart can pass the short limit of these tests on a busy computer.
        return arms.run(Query(query, timeout=60)).values()


def contents(config: Neo4jConfig) -> list[str]:
    everything = """MATCH (n) RETURN labels(n) AS kind, properties(n) AS a, null AS b, null AS c
        UNION ALL MATCH (x)-[r]->(y)
        RETURN type(r) AS kind, properties(r) AS a, properties(x) AS b, properties(y) AS c"""
    with admin_session(config) as admin:
        # Reading everything takes longer than the arms' limit in these tests.
        found = admin.run(Query(everything, timeout=60)).values()
    # Property order is not part of the content.
    return sorted(
        repr([sorted(x.items()) if isinstance(x, dict) else x for x in row])
        for row in found
    )


def assert_writes_are_rejected(config: Neo4jConfig) -> None:
    # The admin asks for write access, so only the database setting can stop this.
    with admin_session(config) as admin, pytest.raises(ClientError) as error:
        admin.run("CREATE (:Insider {owner_cik: -1})").consume()
    assert error.value.code == "Neo.ClientError.General.WriteOnReadOnlyAccessDatabase"
