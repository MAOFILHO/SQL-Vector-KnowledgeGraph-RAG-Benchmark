"""What the vector store holds after a load. Needs `make up`. Uses its own database and user."""

from collections.abc import Iterator, Sequence
from dataclasses import replace

import numpy as np
import psycopg
import pytest

from src.config import PostgresConfig, load_config
from src.load.counts import CountMismatch
from src.load.normalise import Facts
from src.load.postgres import connect_admin, connect_arms
from src.load.sentences import sentences
from src.load.vector import Embedder, Vectors, load_vector
from tests.model_limit import longest

CONFIG = load_config()
EXPECTED = CONFIG.dataset.expected_counts
# Its own user, because test files run at the same time and each load changes its user.
TEST_DB = replace(
    CONFIG.postgres, database="benchmark_vector_test", arms_user="benchmark_vector_test"
)


def fake_embed(texts: Sequence[str]) -> Vectors:
    """Quick stand-in for the model: the same text always gets the same vector."""
    vectors = np.ones((len(texts), 384), dtype=np.float32)
    vectors[:, 0] = [len(text) for text in texts]
    return vectors


@pytest.fixture(scope="module")
def loaded(facts: Facts) -> Iterator[PostgresConfig]:
    def remove() -> None:
        with connect_admin(CONFIG.postgres, autocommit=True) as admin:
            admin.execute("DROP DATABASE IF EXISTS benchmark_vector_test WITH (FORCE)")
            admin.execute("DROP ROLE IF EXISTS benchmark_vector_test")

    remove()
    result = load_vector(facts, fake_embed, TEST_DB, EXPECTED)
    assert result.counts.items() <= EXPECTED.items()
    assert result.seconds > 0
    assert result.storage_bytes > 10_000_000
    yield TEST_DB
    remove()


def contents(config: PostgresConfig) -> list[tuple[str, str, str]]:
    with connect_arms(config) as arms:
        return arms.execute(
            "SELECT passage_id, text, md5(embedding::text) FROM passages ORDER BY passage_id"
        ).fetchall()


def test_chunks_are_the_shared_ones(facts: Facts, loaded: PostgresConfig) -> None:
    with connect_arms(loaded) as arms:
        found = arms.execute(
            "SELECT passage_id, text FROM passages WHERE kind = 'chunk'"
        ).fetchall()
    assert sorted(found) == sorted((c.chunk_id, c.text) for c in facts.chunks)


def test_every_structured_row_in_the_spec_has_one_sentence(loaded: PostgresConfig) -> None:
    with connect_arms(loaded) as arms:
        found = arms.execute(
            "SELECT kind, count(*) FROM passages WHERE kind <> 'chunk' GROUP BY kind"
        ).fetchall()
    assert dict(found) == {
        "company": 3_554,
        "filing": 5_732,
        "insider link": 76_260,
        "subsidiary": 3_815,
    }


def test_loading_twice_gives_the_same_result(facts: Facts, loaded: PostgresConfig) -> None:
    before = contents(loaded)
    load_vector(facts, fake_embed, loaded, EXPECTED)
    assert contents(loaded) == before


def test_wrong_counts_keep_the_earlier_data(facts: Facts, loaded: PostgresConfig) -> None:
    before = contents(loaded)
    short = replace(facts, subsidiaries=facts.subsidiaries[:-1])
    with pytest.raises(CountMismatch, match=r"(?s)vector.*subsidiaries: loaded 3,814"):
        load_vector(short, fake_embed, loaded, EXPECTED)
    assert contents(loaded) == before


def test_arms_user_cannot_write(loaded: PostgresConfig) -> None:
    with connect_arms(loaded) as arms:
        arms.execute("SET TRANSACTION READ WRITE")
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            arms.execute("DELETE FROM passages")


def test_no_sentence_is_longer_than_the_embedding_model_reads(facts: Facts) -> None:
    assert longest(CONFIG.dataset.model_path, [s.text for s in sentences(facts)]) <= 256


def test_the_model_from_the_dataset_puts_related_texts_closest() -> None:
    supply, storm, question = Embedder(CONFIG.dataset.model_path)(
        [
            "We cannot get enough steel from our suppliers.",
            "A hurricane damaged our plant in Florida.",
            "Which companies have supply shortages?",
        ]
    )
    assert supply.shape == (384,)
    assert question @ supply > question @ storm
