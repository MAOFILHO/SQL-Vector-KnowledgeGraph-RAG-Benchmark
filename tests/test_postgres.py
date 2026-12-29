"""These tests need `make up`. They use their own database, never the benchmark one."""

from collections.abc import Iterator
from dataclasses import replace
from typing import Any

import psycopg
import pytest

from src.config import PostgresConfig, load_config
from src.load.counts import CountMismatch
from src.load.normalise import Facts
from src.load.postgres import connect_admin, connect_arms, load_postgres, set_up_arms_user

CONFIG = load_config()
EXPECTED = CONFIG.dataset.expected_counts
TEST_DB = replace(CONFIG.postgres, database="benchmark_test")
TABLES = ["companies", "insiders", "filings", "insider_links", "subsidiaries", "chunks"]


@pytest.fixture(scope="module")
def loaded(facts: Facts) -> Iterator[PostgresConfig]:
    def recreate(create: bool) -> None:
        with connect_admin(CONFIG.postgres, autocommit=True) as admin:
            admin.execute("DROP DATABASE IF EXISTS benchmark_test WITH (FORCE)")
            if create:
                admin.execute("CREATE DATABASE benchmark_test")

    recreate(create=True)
    result = load_postgres(facts, TEST_DB, EXPECTED)
    assert result.counts == EXPECTED
    assert result.seconds > 0
    assert result.storage_bytes > 10_000_000
    yield TEST_DB
    recreate(create=False)


def one(connection: psycopg.Connection[Any], query: str) -> Any:
    row = connection.execute(query).fetchone()
    assert row is not None
    return row[0]


def contents(config: PostgresConfig) -> dict[str, Any]:
    with connect_admin(config) as admin:
        return {
            t: one(admin, f"SELECT md5(string_agg(t::text, '|' ORDER BY t::text)) FROM {t} t")
            for t in TABLES
        }


def test_loaded_facts_answer_the_worked_examples_in_the_spec(loaded: PostgresConfig) -> None:
    with connect_arms(loaded) as arms:
        most_directors = arms.execute(
            """SELECT c.name, count(DISTINCT l.owner_cik)
               FROM insider_links l JOIN companies c ON c.cik = l.issuer_cik
               WHERE l.is_director GROUP BY c.cik, c.name ORDER BY 2 DESC LIMIT 1"""
        ).fetchone()
        pharma = one(
            arms,
            "SELECT count(*) FROM companies WHERE sic_description ILIKE 'Pharmaceutical Preparations'",
        )
    assert most_directors is not None
    assert (most_directors[0].casefold(), most_directors[1]) == ("ncino, inc.", 29)
    assert pharma == 336


def test_chunks_are_the_shared_ones(facts: Facts, loaded: PostgresConfig) -> None:
    with connect_arms(loaded) as arms:
        found = arms.execute("SELECT chunk_id, text FROM chunks").fetchall()
    assert sorted(found) == sorted((c.chunk_id, c.text) for c in facts.chunks)


def test_chunks_can_be_searched_by_word(loaded: PostgresConfig) -> None:
    with connect_arms(loaded) as arms:
        found = arms.execute(
            "SELECT text FROM chunks WHERE search @@ websearch_to_tsquery('english', 'hurricane')"
        ).fetchall()
    assert found
    assert all("hurricane" in text.casefold() for (text,) in found)


def test_loading_twice_gives_the_same_result(facts: Facts, loaded: PostgresConfig) -> None:
    before = contents(loaded)
    load_postgres(facts, loaded, EXPECTED)
    assert contents(loaded) == before


def test_wrong_counts_fail_clearly_and_keep_the_earlier_data(
    facts: Facts, loaded: PostgresConfig
) -> None:
    before = contents(loaded)
    short = replace(facts, filings=facts.filings[:-1])
    with pytest.raises(CountMismatch, match=r"(?s)Postgres.*filings: loaded 5,731, expected 5,732"):
        load_postgres(short, loaded, EXPECTED)
    assert contents(loaded) == before


def test_corrected_roles_are_loaded_and_web_addresses_are_not(loaded: PostgresConfig) -> None:
    with connect_arms(loaded) as arms:
        joined = arms.execute(
            """SELECT count(*), count(*) FILTER (WHERE is_director AND is_other)
               FROM insider_links WHERE relationship = 'DirectorOther'"""
        ).fetchone()
        addresses = one(
            arms,
            """SELECT count(*) FROM information_schema.columns
               WHERE table_schema = 'public' AND column_name LIKE '%url%'""",
        )
    assert joined == (238, 238)
    assert addresses == 0


def test_auditors_are_not_loaded(loaded: PostgresConfig) -> None:
    with connect_admin(loaded) as admin:
        rows = admin.execute(
            "SELECT table_name FROM information_schema.tables WHERE table_schema = 'public'"
        ).fetchall()
    assert sorted(name for (name,) in rows) == sorted(TABLES)


@pytest.mark.parametrize(
    "statement",
    [
        "INSERT INTO insiders VALUES (1, 'x')",
        "UPDATE companies SET name = 'x'",
        "DELETE FROM filings",
        "TRUNCATE subsidiaries",
        "DROP TABLE insider_links",
        "CREATE TABLE extra (x int)",
        "CREATE TEMP TABLE extra (x int)",
    ],
)
def test_arms_user_cannot_write(loaded: PostgresConfig, statement: str) -> None:
    with connect_arms(loaded) as arms:
        with pytest.raises(psycopg.errors.ReadOnlySqlTransaction):
            arms.execute(statement)
        arms.rollback()
        # LLM-written SQL could switch read-only mode off. The user must still lack the right.
        arms.execute("SET TRANSACTION READ WRITE")
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            arms.execute(statement)


def test_arms_queries_have_a_30_second_limit(loaded: PostgresConfig) -> None:
    with connect_arms(loaded) as arms:
        assert one(arms, "SHOW statement_timeout") == "30s"


def test_arms_user_cannot_change_the_limits_of_later_connections(loaded: PostgresConfig) -> None:
    settings = ["statement_timeout", "default_transaction_read_only"]
    try:
        with connect_arms(loaded) as arms:
            arms.execute("SET TRANSACTION READ WRITE")
            arms.execute("ALTER ROLE CURRENT_USER SET statement_timeout = 0")
            arms.execute("ALTER ROLE CURRENT_USER SET default_transaction_read_only = off")
        with connect_arms(loaded) as arms:
            assert [one(arms, f"SHOW {s}") for s in settings] == ["30s", "on"]
    finally:
        # The user is shared with the benchmark database, so put its defaults back.
        with connect_admin(loaded) as admin:
            set_up_arms_user(admin, loaded)
