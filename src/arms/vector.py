"""The vector arm: the LLM searches the passages by meaning."""

import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import replace
from typing import Any

from src.arms.arm import Arm, QueryFailed, Result, Tool, query_text
from src.arms.llm import LLM
from src.arms.postgres import ReadOnlyPostgres
from src.config import Config
from src.load.vector import Embedder

KINDS = ("chunk", "company", "filing", "insider link", "subsidiary")
DEFAULT_LIMIT = 10

SCHEMA = """\
The data is in a vector store of short passages. Each has a passage_id, which is its
evidence ID, and a text. `search` returns the passages closest in meaning to your query,
closest first: 10 unless you set `limit`. These are the kinds of passage:

chunk: a piece of 10-K text, below a line with its company, form, filing date and section.

The other kinds have one sentence for each row of data, such as:
company: <name> (CIK <cik>) is a company in the industry <industry> (SIC code <sic>), with a
  fiscal year that ends on <MM-DD> (month-day), assigned to the SEC <office>.
filing: <company> (CIK <cik>) filed a Form <type> on <date> for the period <date>, accepted
  at <time>, with accession number <number> and file number <number>.
insider link: <insider> (owner CIK <cik>) is a director of <company> (CIK <cik>), according to
  a Form <type> filed on <date> for the period <date> with accession number <number>.
  Other roles are officer (<title>) and ten percent owner.
  Names are mostly written as LAST FIRST MIDDLE. Two insiders can share a name.
  The same fact can be in several passages, so count distinct insiders or companies.
subsidiary: <name> is a subsidiary of <company> (CIK <cik>) with the jurisdiction given as
  <place>, according to the filing with accession number <number>.
"""

# There is no index on the embeddings, so this compares every passage and misses none.
SEARCH = """
SELECT passage_id, round((1 - distance)::numeric, 3)::float AS similarity, text
FROM (
    SELECT passage_id, text, embedding <=> %s::vector AS distance
    FROM passages WHERE kind = ANY(%s)
) AS compared
ORDER BY distance, passage_id LIMIT %s"""


@contextmanager
def vector_arm(config: Config, llm: LLM) -> Iterator[Arm]:
    embed = Embedder(config.dataset.model_path)
    embed(["The first use of the model is slow, so it happens before any question."])
    database = ReadOnlyPostgres(config.postgres.vector_store, config.llm)

    def search(arguments: dict[str, Any]) -> Result:
        query = query_text(arguments)
        kind, limit = arguments.get("kind"), arguments.get("limit", DEFAULT_LIMIT)
        if kind is not None and kind not in KINDS:
            raise QueryFailed(f"`kind` must be one of: {', '.join(KINDS)}.")
        if type(limit) is not int or limit < 1:
            raise QueryFailed("`limit` must be a whole number above 0.")
        start = time.perf_counter()
        [vector] = embed([query])
        embedding_ms = (time.perf_counter() - start) * 1000
        kinds = [kind] if kind else list(KINDS)
        result = database.run(SEARCH, [str(vector.tolist()), kinds, limit])
        return replace(result, embedding_ms=embedding_ms)

    try:
        tool = Tool(
            name="search",
            description="Get the passages closest in meaning to the query.",
            input_schema={
                "type": "object",
                "properties": {
                    "query": {"type": "string"},
                    "kind": {"type": "string", "enum": list(KINDS)},
                    "limit": {"type": "integer", "minimum": 1},
                },
                "required": ["query"],
            },
            run=search,
        )
        yield Arm("vector", SCHEMA, [tool], llm, config.llm)
    finally:
        database.close()
