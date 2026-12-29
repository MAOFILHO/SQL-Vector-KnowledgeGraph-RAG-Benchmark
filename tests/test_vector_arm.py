"""The vector arm on a small real store, with the real embedding model and a fake LLM.

Needs `make up`.
"""

from collections.abc import Iterator
from dataclasses import replace
from typing import Any

import pytest

from src.arms.arm import Answer
from src.arms.llm import FakeLLM, call_tool
from src.arms.vector import vector_arm
from src.config import Config, load_config
from src.load.normalise import Facts
from src.load.postgres import connect_admin
from src.load.vector import Embedder, load_vector
from tests.small_facts import small_counts, small_facts

PROJECT = load_config()
NAME = "benchmark_vector_arm_test"
CONFIG = replace(
    PROJECT, postgres=replace(PROJECT.postgres, vector_database=NAME, arms_user=NAME)
)
DONE = call_tool("answer", {"answer": ["1"], "evidence_ids": [], "abstained": False})


@pytest.fixture(scope="module")
def loaded(facts: Facts) -> Iterator[Config]:
    def remove() -> None:
        with connect_admin(PROJECT.postgres, autocommit=True) as admin:
            admin.execute(f"DROP DATABASE IF EXISTS {NAME} WITH (FORCE)")
            admin.execute(f"DROP ROLE IF EXISTS {NAME}")

    remove()
    small = small_facts(facts)
    embed = Embedder(CONFIG.dataset.model_path)
    load_vector(small, embed, CONFIG.postgres.vector_store, small_counts(small))
    yield CONFIG
    remove()


def run(config: Config, *searches: dict[str, Any]) -> Answer:
    steps = [call_tool("search", arguments) for arguments in searches]
    with vector_arm(config, FakeLLM([*steps, DONE])) as arm:
        return arm.answer("Which one?")


def test_the_closest_passage_comes_first_with_its_evidence_id(loaded: Config) -> None:
    query = "ROGERS JOHN W JR is a director of MCDONALDS CORP"
    [call] = run(loaded, {"query": query}).calls
    assert not call.failed
    assert ':938885:63908"' in call.result.splitlines()[1]
    assert "(Rows: 10)" in call.result


def test_embedding_the_query_counts_as_total_time_but_not_database_time(loaded: Config) -> None:
    answer = run(loaded, {"query": "MCDONALDS CORP"})
    [call] = answer.calls
    assert call.embedding_ms > 0
    assert answer.db_ms == call.ms
    assert answer.total_ms >= call.ms + call.embedding_ms


def test_a_search_can_be_limited_to_one_kind_and_number(loaded: Config) -> None:
    [call] = run(loaded, {"query": "MCDONALDS CORP", "kind": "company", "limit": 3}).calls
    lines = call.result.splitlines()
    assert lines[-1] == "(Rows: 3)"
    assert all(line.startswith('["company:') for line in lines[1:-1])


def test_a_long_result_is_cut_like_in_the_other_arms(loaded: Config) -> None:
    [call] = run(loaded, {"query": "risk", "kind": "chunk", "limit": 60}).calls
    limit = loaded.llm.max_result_characters
    assert call.result_cut and "more rows" in call.result
    assert limit * 0.7 < len(call.result) < limit + 500
    assert call.original_length > limit


@pytest.mark.parametrize(
    "arguments",
    [
        {},
        {"query": " "},
        {"query": "a", "kind": "table"},
        {"query": "a", "kind": ["chunk"]},
        {"query": "a", "limit": 0},
        {"query": "a", "limit": "5"},
        {"query": "a", "limit": 10**30},
    ],
)
def test_a_wrong_search_is_only_a_failed_call(loaded: Config, arguments: dict[str, Any]) -> None:
    calls = run(loaded, arguments, {"query": "MCDONALDS CORP"}).calls
    assert [call.failed for call in calls] == [True, False]


def test_text_that_cannot_be_encoded_does_not_stop_the_arm(loaded: Config) -> None:
    assert not run(loaded, {"query": "steel \ud800"}).calls[0].failed


def test_a_query_is_only_text_so_it_cannot_write(loaded: Config) -> None:
    attack = "'; DELETE FROM passages; --"
    before, _, after = run(
        loaded, {"query": "MCDONALDS CORP"}, {"query": attack}, {"query": "MCDONALDS CORP"}
    ).calls
    assert before.result == after.result


def test_a_search_over_the_time_limit_fails_and_the_arm_goes_on(loaded: Config) -> None:
    short = replace(loaded, postgres=replace(loaded.postgres, arms_timeout_seconds=1))
    search = call_tool("search", {"query": "MCDONALDS CORP"})
    with connect_admin(loaded.postgres.vector_store) as admin:
        admin.execute("LOCK TABLE passages IN ACCESS EXCLUSIVE MODE")

        def unlock(request: Any) -> list[dict[str, Any]]:
            admin.rollback()
            return search(request)

        with vector_arm(short, FakeLLM([search, unlock, DONE])) as arm:
            calls = arm.answer("Which one?").calls
    assert "statement timeout" in calls[0].result and calls[0].ms < 5_000
    assert not calls[1].failed
