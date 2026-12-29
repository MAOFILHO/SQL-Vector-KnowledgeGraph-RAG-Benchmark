"""The sql arm and `make ask`, on a real database with a fake LLM. Needs `make up`."""

import re
from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path

import pytest

from src.arms.arm import Answer
from src.arms.llm import FakeLLM, call_tool
from src.arms.sql import sql_arm
from src.ask import EXAMPLE, ask
from src.config import Config, load_config
from src.load.normalise import Facts
from src.load.postgres import connect_admin, load_postgres

PROJECT = load_config()
NAME = "benchmark_sql_arm_test"
# Its own database and user, because test files run at the same time.
CONFIG = replace(PROJECT, postgres=replace(PROJECT.postgres, database=NAME, arms_user=NAME))
DONE = call_tool("answer", {"answer": ["1"], "evidence_ids": [], "abstained": False})


@pytest.fixture(scope="module")
def loaded(facts: Facts) -> Iterator[Config]:
    def remove() -> None:
        with connect_admin(PROJECT.postgres, autocommit=True) as admin:
            admin.execute(f"DROP DATABASE IF EXISTS {NAME} WITH (FORCE)")
            admin.execute(f"DROP ROLE IF EXISTS {NAME}")

    remove()
    with connect_admin(PROJECT.postgres, autocommit=True) as admin:
        admin.execute(f"CREATE DATABASE {NAME}")
    load_postgres(facts, CONFIG.postgres, CONFIG.dataset.expected_counts)
    yield CONFIG
    remove()


def run(config: Config, *queries: str) -> Answer:
    steps = [call_tool("run_sql", {"query": query}) for query in queries]
    with sql_arm(config, FakeLLM([*steps, DONE])) as arm:
        return arm.answer("Which one?")


def test_the_example_command_shows_and_saves_a_correct_answer(
    loaded: Config, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = tmp_path / "example.jsonl"
    ask(loaded, path)
    shown = capsys.readouterr().out
    assert "MCDONALDS CORP" in shown.upper()
    assert "Correct:      yes" in shown
    assert "fake" in shown
    saved = path.read_text()
    ask(loaded, path)
    assert "already saved" in capsys.readouterr().out
    assert path.read_text() == saved


def test_the_right_answer_of_the_example_agrees_with_the_source_facts(facts: Facts) -> None:
    insiders = {i.owner_cik for i in facts.insiders if i.name == "ROGERS JOHN W JR"}
    boards = {x.issuer_cik for x in facts.insider_links if x.owner_cik in insiders and x.is_director}
    assert {int(cik) for cik in EXAMPLE.gold} == boards


def test_a_failed_query_gives_the_database_error_and_the_next_one_works(loaded: Config) -> None:
    calls = run(loaded, "SELECT nme FROM companies", "SELECT 40 + 2 AS n").calls
    assert [c.failed for c in calls] == [True, False]
    assert 'column "nme" does not exist' in calls[0].result
    assert "42" in calls[1].result


def test_sql_from_the_llm_cannot_change_the_time_limit(loaded: Config) -> None:
    calls = run(
        loaded,
        "SET statement_timeout = 0",
        "SET statement_timeout = 0; SELECT 1",
        "SHOW statement_timeout",
    ).calls
    assert calls[1].failed
    assert "30s" in calls[2].result
    calls = run(
        loaded,
        "SELECT set_config('statement_timeout', '0', false)",
        "COMMIT",
        "SHOW statement_timeout",
    ).calls
    assert "30s" in calls[2].result


def test_a_query_over_the_time_limit_fails_and_the_arm_goes_on(loaded: Config) -> None:
    short = replace(loaded, postgres=replace(loaded.postgres, arms_timeout_seconds=1))
    calls = run(short, "SELECT pg_sleep(20)", "SELECT 7 AS n").calls
    assert "statement timeout" in calls[0].result and calls[0].ms < 5_000
    assert "7" in calls[1].result


def test_a_long_result_is_cut_and_its_original_length_is_saved(loaded: Config) -> None:
    many, wide, short = run(
        loaded,
        "SELECT * FROM insider_links",
        "SELECT string_agg(text, ' ') FROM chunks WHERE company_cik = 936468",
        "SELECT sum(length(text) + 1) - 1 FROM chunks WHERE company_cik = 936468",
    ).calls
    limit = loaded.llm.max_result_characters
    assert all(limit * 0.9 < len(call.result) < limit + 500 for call in (many, wide))
    assert "more rows" in many.result
    assert "Lockheed Martin" in wide.result and "row was too long" in wide.result
    assert [call.result_cut for call in (many, wide, short)] == [True, True, False]
    assert (many.original_length, many.original_length_at_least) == (1_000_000, True)
    assert not wide.original_length_at_least
    # JSON adds the column name, quotes, and a backslash before some characters.
    characters = int(re.findall(r"\d+", short.result)[0])
    assert characters < wide.original_length < characters * 1.1


def test_a_result_of_billions_of_rows_is_cut_and_does_not_fail(loaded: Config) -> None:
    calls = run(loaded, "SELECT * FROM insider_links a, insider_links b", "SELECT 7 AS n").calls
    huge = calls[0]
    assert not huge.failed and huge.result_cut and "more rows" in huge.result
    assert loaded.llm.max_result_characters * 0.9 < len(huge.result)
    assert (huge.original_length, huge.original_length_at_least) == (1_000_000, True)
    assert huge.ms + huge.measuring_ms < 5_000
    assert "7" in calls[1].result


def test_the_time_limit_stops_measuring_without_failing_the_query(loaded: Config) -> None:
    quick = replace(loaded, postgres=replace(loaded.postgres, arms_timeout_seconds=1))
    slow_rows = "SELECT repeat('x', 20000), pg_sleep(0.3) FROM generate_series(1, 100)"
    calls = run(quick, slow_rows, "SELECT 7 AS n").calls
    assert not calls[0].failed and calls[0].result_cut
    assert calls[0].original_length >= 20_000 and calls[0].original_length_at_least
    assert "7" in calls[1].result


@pytest.mark.parametrize(
    "query",
    [
        "COPY (SELECT 1) TO STDOUT",
        "SELECT pg_terminate_backend(pg_backend_pid())",
        "SELECT '\ud800' FROM no_such_table",
    ],
)
def test_sql_that_breaks_the_connection_is_only_a_failed_call(loaded: Config, query: str) -> None:
    calls = run(loaded, query, "SELECT 40 + 2 AS n", "SHOW statement_timeout").calls
    assert [c.failed for c in calls] == [True, False, False]
    assert "42" in calls[1].result and "30s" in calls[2].result


def test_the_arm_cannot_write(loaded: Config) -> None:
    calls = run(loaded, "DELETE FROM filings RETURNING *", "SELECT count(*) FROM filings").calls
    assert calls[0].failed
    assert "5732" in calls[1].result
