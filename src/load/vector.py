"""Load the vector arm's store: chunks and sentences, each with its embedding."""

import time
from collections.abc import Callable, Sequence
from pathlib import Path

import numpy as np
from numpy.typing import NDArray
from pgvector.psycopg import register_vector
from sentence_transformers import SentenceTransformer
from transformers.utils.logging import disable_progress_bar

from src.config import PostgresConfig
from src.load.counts import check_counts
from src.load.normalise import Facts
from src.load.postgres import (
    connect_admin,
    count,
    create_database_if_missing,
    set_up_arms_user,
    storage_bytes,
)
from src.load.result import LoadResult
from src.load.sentences import sentences

Vectors = NDArray[np.float32]
Embed = Callable[[Sequence[str]], Vectors]

# No index on the embeddings: a search then compares all rows and always finds the closest ones.
SCHEMA = """
CREATE EXTENSION IF NOT EXISTS vector;
DROP TABLE IF EXISTS passages;
CREATE TABLE passages (
    passage_id text PRIMARY KEY,
    kind       text NOT NULL,
    text       text NOT NULL,
    embedding  vector(384) NOT NULL
);
"""

# The same names as in postgres.py, for the counts that can be read from the passages.
COUNTS = {
    "companies in companies.jsonl": "SELECT count(*) FROM passages WHERE kind = 'company'",
    "filings": "SELECT count(*) FROM passages WHERE kind = 'filing'",
    "insider link rows": "SELECT count(*) FROM passages WHERE kind = 'insider link'",
    "subsidiaries": "SELECT count(*) FROM passages WHERE kind = 'subsidiary'",
    "10-K sections": """
        SELECT count(DISTINCT (split_part(passage_id, ':', 1), split_part(passage_id, ':', 2)))
        FROM passages WHERE kind = 'chunk'""",
}


class Embedder:
    """The model from the dataset. It runs on this machine and never uses the network."""

    def __init__(self, model_path: Path) -> None:
        # For the whole program: the bar would show in the output of every command.
        disable_progress_bar()  # type: ignore[no-untyped-call]
        self._model = SentenceTransformer(str(model_path), local_files_only=True)

    def __call__(self, texts: Sequence[str]) -> Vectors:
        vectors = self._model.encode(list(texts), batch_size=128, convert_to_numpy=True)
        return np.asarray(vectors, dtype=np.float32)


def load_vector(
    facts: Facts, embed: Embed, config: PostgresConfig, expected: dict[str, int]
) -> LoadResult:
    """Replace everything in one transaction. If a count is wrong, the earlier data stays."""
    create_database_if_missing(config)
    start = time.perf_counter()
    passages = [
        *((c.chunk_id, "chunk", c.text) for c in facts.chunks),
        *((s.passage_id, s.kind, s.text) for s in sentences(facts)),
    ]
    vectors = embed([text for _, _, text in passages])
    with connect_admin(config) as admin:
        admin.execute(SCHEMA)
        register_vector(admin)
        statement = "COPY passages (passage_id, kind, text, embedding) FROM STDIN (FORMAT BINARY)"
        with admin.cursor().copy(statement) as copy:
            copy.set_types(["text", "text", "text", "vector"])
            for passage, vector in zip(passages, vectors, strict=True):
                copy.write_row((*passage, vector))
        admin.execute("ANALYZE passages")
        counts = {name: count(admin, query) for name, query in COUNTS.items()}
        check_counts("the vector store", counts, {k: v for k, v in expected.items() if k in COUNTS})
        set_up_arms_user(admin, config)
        size = storage_bytes(admin)
    return LoadResult(counts, time.perf_counter() - start, size)
