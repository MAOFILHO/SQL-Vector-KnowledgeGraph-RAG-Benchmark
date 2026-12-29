"""The kg arm: the LLM writes Cypher for the Neo4j graph."""

import asyncio
import time
from collections import deque
from collections.abc import AsyncIterator, Iterator
from contextlib import contextmanager
from typing import Any

from neo4j import READ_ACCESS, AsyncGraphDatabase, AsyncSession, Record
from neo4j.exceptions import DriverError, Neo4jError
from neo4j.graph import Node, Path, Relationship

from src.arms.arm import Arm, QueryFailed, Result, Tool, finish, format_rows, query_text
from src.arms.llm import LLM
from src.config import Config, LLMConfig, Neo4jConfig
from src.load.neo4j import address

SCHEMA = """\
The data is in a Neo4j graph database. These are the nodes and their properties:

Company(cik, name, sic, sic_description, fiscal_year_end, assistant_director)
  sic_description is the industry. fiscal_year_end is MMDD.
Insider(owner_cik, name)
  Names are mostly written as LAST FIRST MIDDLE. Two insiders can share a name.
Filing(accession_number, form_type, filing_date, period_of_report, acceptance_dt, file_number)
Subsidiary(subsidiary_id, subsidiary_name, jurisdiction)
Chunk(chunk_id, item_code, item_title, position, text)
  Pieces of 10-K text. For a word search use:
  CALL db.index.fulltext.queryNodes('chunk_text', 'your AND words') YIELD node, score

These are the links:

(:Insider)-[:INSIDER_OF]->(:Company)
  with accession_number, relationship, is_officer, is_director, is_ten_pct_owner, is_other,
  officer_title, filing_date, period_of_report and doc_type on the link.
  One link per insider form: the insider has these roles at the company.
  The issuer_cik in its evidence ID is the cik of the company.
  The same fact can be in several links, so count distinct insiders or companies.
(:Company)-[:FILED]->(:Filing)
(:Company)-[:HAS_SUBSIDIARY]->(:Subsidiary)<-[:LISTS]-(:Filing)
(:Company)-[:HAS_CHUNK]->(:Chunk)<-[:CONTAINS]-(:Filing)

cik and owner_cik are numbers. Compare names with toLower(...) CONTAINS.
"""

# Rows are read in small groups, because entering the event loop for each one is slow.
GROUP_ROWS = 100
GROUP_SECONDS = 0.01


@contextmanager
def kg_arm(config: Config, llm: LLM) -> Iterator[Arm]:
    with asyncio.Runner() as runner:
        database = _ReadOnlyNeo4j(config.neo4j, config.llm, runner)

        def run(arguments: dict[str, Any]) -> Result:
            return database.run(query_text(arguments))

        try:
            database.check()
            tool = Tool(
                name="run_cypher",
                description="Run one read-only Cypher statement and get its rows.",
                input_schema={
                    "type": "object",
                    "properties": {"query": {"type": "string"}},
                    "required": ["query"],
                },
                run=run,
            )
            yield Arm("kg", SCHEMA, [tool], llm, config.llm)
        finally:
            database.close()


class _ReadOnlyNeo4j:
    """Runs each query in its own read session, with a time limit on this side too.

    Some path searches ignore the server's limit while they run. The async driver can drop
    the connection in the middle of a query, which the normal one cannot do.
    Never pass a timeout with a query: it would replace the server's limit.
    """

    def __init__(self, config: Neo4jConfig, limits: LLMConfig, runner: asyncio.Runner) -> None:
        self._seconds = config.arms_timeout_seconds
        self._limits = limits
        self._runner = runner
        self._driver = AsyncGraphDatabase.driver(
            address(config), auth=(config.user, config.password)
        )

    def check(self) -> None:
        """Connect now. Fails if the database is not there."""
        self._runner.run(self._driver.verify_connectivity())

    def close(self) -> None:
        self._runner.run(self._driver.close())

    def run(self, query: str) -> Result:
        deadline = time.monotonic() + self._seconds
        session = self._driver.session(default_access_mode=READ_ACCESS)
        try:
            columns, records = self._runner.run(self._start(session, query, deadline))
            result = format_rows(
                columns,
                self._rows(records, deadline),
                self._limits.max_result_characters,
                self._limits.max_measured_characters,
            )
        except BaseException as failed:
            self._runner.run(_close(session))
            if isinstance(failed, QueryFailed) and isinstance(failed.__cause__, DriverError):
                self.check()  # fails if the database is gone, which is not the LLM's mistake
            raise
        return finish(result, lambda: self._runner.run(_close(session)))

    async def _start(
        self, session: AsyncSession, query: str, deadline: float
    ) -> tuple[list[str], AsyncIterator[Record]]:
        with _query_errors(self._seconds):
            async with asyncio.timeout(deadline - time.monotonic()):
                result = await session.run(query)
                return list(result.keys()), aiter(result)

    def _rows(self, records: AsyncIterator[Record], deadline: float) -> Iterator[list[Any]]:
        ready: deque[Record] = deque()
        more = True
        while more:
            error = None
            try:
                more = self._runner.run(self._read_group(records, ready, deadline))
            except QueryFailed as failed:
                error = failed
            # Rows that arrived before an error still count, as they do in Postgres.
            while ready:
                yield [_plain(value) for value in ready.popleft().values()]
            if error:
                raise error

    async def _read_group(
        self, records: AsyncIterator[Record], ready: deque[Record], deadline: float
    ) -> bool:
        """Add the next rows to `ready`. False if there are no more."""
        start = time.monotonic()
        with _query_errors(self._seconds):
            async with asyncio.timeout(deadline - start):
                while len(ready) < GROUP_ROWS and time.monotonic() - start < GROUP_SECONDS:
                    try:
                        ready.append(await anext(records))
                    except StopAsyncIteration:
                        return False
        return True


@contextmanager
def _query_errors(seconds: int) -> Iterator[None]:
    try:
        yield
    except TimeoutError as error:
        raise QueryFailed(f"The query was stopped at the limit of {seconds} seconds.") from error
    except (Neo4jError, DriverError) as error:
        cause = error.__cause__ if isinstance(error.__cause__, Neo4jError) else error
        raise QueryFailed(str(cause)) from error


async def _close(session: AsyncSession) -> None:
    """Leave the rest of a cut result unread. Drops the connection if that takes too long."""
    try:
        async with asyncio.timeout(1):
            await session.close()
    except (TimeoutError, Neo4jError, DriverError):
        session.cancel()


def _plain(value: Any) -> Any:
    """Nodes, links and paths as plain data, so that they can be read and cited."""
    match value:
        case Node():
            return {"node": "/".join(sorted(value.labels)), **_plain(dict(value))}
        case Relationship():
            return {"link": value.type, **_plain(dict(value))}
        case Path():
            steps: list[Any] = [value.start_node]
            for link, node in zip(value.relationships, value.nodes[1:], strict=True):
                steps += [link, node]
            return _plain(steps)
        case dict():
            return {key: _plain(item) for key, item in value.items()}
        case list():
            return [_plain(item) for item in value]
        case _:
            return value
