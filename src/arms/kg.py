"""The kg arm: the LLM writes Cypher for the Neo4j graph."""

import asyncio
import logging
import time
from collections import deque
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import replace
from typing import Any
from uuid import uuid4

from neo4j import READ_ACCESS, AsyncGraphDatabase, AsyncSession, Query, Record, ResultSummary
from neo4j.exceptions import DriverError, Neo4jError
from neo4j.graph import Node, Path, Relationship

from src.arms.arm import (
    Arm,
    EngineNotIdle,
    QueryFailed,
    Result,
    Tool,
    finish,
    format_rows,
    query_text,
)
from src.arms.llm import LLM
from src.arms.templates import template_tools
from src.config import Config, LLMConfig, Neo4jConfig
from src.load.neo4j import address

SCHEMA = """\
The data is in a Neo4j graph database. These are the nodes and their properties:

Company(cik, name, sic, sic_description, fiscal_year_end, assistant_director)
  sic_description is the industry. fiscal_year_end is MMDD.
Insider(owner_cik, name)
  Two insiders can share a name.
Filing(accession_number, form_type, filing_date, period_of_report, acceptance_dt, file_number)
Subsidiary(subsidiary_id, subsidiary_name, jurisdiction)
Chunk(chunk_id, item_code, item_title, position, text)
  Pieces of 10-K text. For a word search use:
  CALL db.index.fulltext.queryNodes('chunk_text', 'your AND words') YIELD node, score
  Put OR between words to match any of them.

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

# The query templates. The sql arm has the same ones in TEMPLATES in src/load/postgres.py.
FIND_COMPANY = """
MATCH (c:Company)
WITH c, reduce(t = toLower(c.name), x IN [',', '&', '/', '\\\\', '-', '(', ')'] | replace(t, x, ' '))
  AS spaced
WITH c, ' ' + reduce(t = spaced, x IN ['.', '\\'', '\u2019'] | replace(t, x, '')) AS plain
WHERE all(word IN $words WHERE plain CONTAINS ' ' + word)
RETURN c.cik AS cik, c.name AS name ORDER BY size(c.name), cik"""
SHORTEST_PATH = """
MATCH p = shortestPath((:Company {cik: $from_cik})-[:INSIDER_OF*]-(:Company {cik: $to_cik}))
WHERE all(link IN relationships(p) WHERE link.is_director)
UNWIND range(0, length(p)) AS step
WITH step, nodes(p)[step] AS node, CASE step WHEN 0 THEN null ELSE relationships(p)[step - 1] END AS link
RETURN step, CASE WHEN node:Company THEN 'company' ELSE 'insider' END AS kind,
       coalesce(node.cik, node.owner_cik) AS cik, node.name AS name,
       'insider_link:' + link.accession_number + ':' + startNode(link).owner_cik + ':'
         + endNode(link).cik AS evidence_id
ORDER BY step"""
# Cypher takes no parameter for the number of links. Two links make one board hop.
WITHIN_HOPS = """
MATCH p = (start:Company {{cik: $cik}})-[:INSIDER_OF*1..{links:d} {{is_director: true}}]-(c:Company)
WHERE c <> start
WITH c, min(length(p)) AS links
RETURN c.cik AS cik, c.name AS name, links / 2 AS board_hops ORDER BY board_hops, cik"""

# Rows are read in small groups, because entering the event loop for each one is slow.
GROUP_ROWS = 100
GROUP_SECONDS = 0.01

IDLE_CHECK_SECONDS = 0.25
WATCH = "watch"  # the tag of our own look at what is running

# Unknown label, link type and property. The LLM gets these warnings, so the driver need not log them.
UNKNOWN_NAMES = {"01N50", "01N51", "01N52"}
logging.getLogger("neo4j.notifications").setLevel(logging.ERROR)


@contextmanager
def kg_arm(config: Config, llm: LLM) -> Iterator[Arm]:
    with asyncio.Runner() as runner:
        database = _ReadOnlyNeo4j(config.neo4j, config.llm, runner)

        def run(arguments: dict[str, Any]) -> Result:
            return database.run(query_text(arguments))

        try:
            database.check()
            database.wait_until_idle()  # an interrupted run can leave a search behind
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
            templates = template_tools(
                find_company=lambda words: database.run(FIND_COMPANY, {"words": words}),
                shortest_path=lambda start, end: database.run(
                    SHORTEST_PATH, {"from_cik": start, "to_cik": end}
                ),
                within_hops=lambda start, hops: database.run(
                    WITHIN_HOPS.format(links=2 * hops), {"cik": start}
                ),
            )
            yield Arm("kg", SCHEMA, [tool, *templates], llm, config.llm)
        finally:
            database.close()


class _ReadOnlyNeo4j:
    """Runs each query in its own read session, with a time limit on this side too.

    Some path searches ignore the server's limit while they run. The async driver can drop
    the connection in the middle of a query, which the normal one cannot do. Such a search
    goes on in the server even then, so nothing else may run until it has ended.
    """

    def __init__(self, config: Neo4jConfig, limits: LLMConfig, runner: asyncio.Runner) -> None:
        self._config = config
        self._limits = limits
        self._runner = runner
        self._driver = AsyncGraphDatabase.driver(
            address(config), auth=(config.user, config.password)
        )

    def check(self) -> None:
        """Connect now. Fails if the database is not there."""
        self._runner.run(self._driver.verify_connectivity())

    def wait_until_idle(self) -> None:
        self._runner.run(self._until_idle())

    def close(self) -> None:
        self._runner.run(self._driver.close())

    def run(self, query: str, parameters: dict[str, Any] | None = None) -> Result:
        running = _Running(self._session(), self._config.arms_timeout_seconds)
        try:
            columns = self._runner.run(running.start(query, parameters))
            result = format_rows(
                columns,
                self._rows(running),
                self._limits.max_result_characters,
                self._limits.max_measured_characters,
            )
        except QueryFailed as failed:
            self._runner.run(running.close(read_warnings=False))
            waiting_ms = self._settle(running, query)
            message = _with_warnings(str(failed), running.warnings)
            raise QueryFailed(message, waiting_ms) from failed
        except BaseException:
            self._runner.run(running.close(read_warnings=False))
            raise
        result = finish(result, lambda: self._runner.run(running.close(read_warnings=True)))
        waiting_ms = self._settle(running, query)
        text = _with_warnings(result.text, running.warnings)
        return replace(result, text=text, waiting_ms=waiting_ms)

    def _session(self) -> AsyncSession:
        return self._driver.session(default_access_mode=READ_ACCESS)

    def _rows(self, running: "_Running") -> Iterator[list[Any]]:
        more = True
        while more:
            error = None
            try:
                more = self._runner.run(running.read_group())
            except QueryFailed as failed:
                error = failed
            # Rows that arrived before an error still count, as they do in Postgres.
            while running.ready:
                yield [_plain(value) for value in running.ready.popleft().values()]
            if error:
                raise error

    def _settle(self, running: "_Running", query: str) -> float:
        """After a dropped connection, end the query in the server too. Returns the time spent."""
        if not running.dropped:
            return 0
        start = time.perf_counter()
        self.check()  # fails if the database is gone, which is not the LLM's mistake
        self._runner.run(self._terminate(running.tag))
        self._runner.run(self._until_idle())
        running.warnings = self._runner.run(self._warnings_without_running(query))
        return (time.perf_counter() - start) * 1000

    async def _terminate(self, tag: str) -> None:
        """Only our own query, never one of somebody else."""
        async with self._session() as session:
            result = await session.run(
                """SHOW TRANSACTIONS YIELD transactionId, metaData WHERE metaData.tag = $tag
                   TERMINATE TRANSACTIONS transactionId YIELD message RETURN message""",
                tag=tag,
            )
            await result.consume()

    async def _until_idle(self) -> None:
        """Wait until the server runs nothing else. A terminated search can take a while to end."""
        limit = self._config.idle_wait_seconds
        others: list[str] = []
        try:
            async with asyncio.timeout(limit), self._session() as session:
                while others := await _other_queries(session):
                    await asyncio.sleep(IDLE_CHECK_SECONDS)
        except TimeoutError as error:
            raise EngineNotIdle(
                f"Neo4j is still busy after {limit} seconds of waiting, and that would slow down "
                f"the next queries. Still running: {'; '.join(others) or 'unknown'}"
            ) from error

    async def _warnings_without_running(self, query: str) -> list[str]:
        """EXPLAIN gives the same warnings as the query, whose own were lost."""
        try:
            async with self._session() as session:
                result = await session.run(f"EXPLAIN {query}")
                return _unknown_names(await result.consume())
        except (Neo4jError, DriverError):
            return []


class _Running:
    """One query, from its start until its session is closed."""

    def __init__(self, session: AsyncSession, seconds: int) -> None:
        self.tag = uuid4().hex  # to find the query in the server again
        self.ready: deque[Record] = deque()
        self.warnings: list[str] = []
        self.dropped = False  # the connection was lost or cut, so the server may still be busy
        self._session = session
        self._seconds = seconds
        self._deadline = time.monotonic() + seconds

    async def start(self, query: str, parameters: dict[str, Any] | None) -> list[str]:
        """Returns the column names."""
        with self._query_errors():
            async with asyncio.timeout(self._deadline - time.monotonic()):
                # Never pass a timeout here: it would replace the server's limit.
                self._result = await self._session.run(
                    Query(query, metadata={"tag": self.tag}), parameters
                )
                self._records = aiter(self._result)
                return list(self._result.keys())

    async def read_group(self) -> bool:
        """Add the next rows to `ready`. False if there are no more."""
        start = time.monotonic()
        with self._query_errors():
            async with asyncio.timeout(self._deadline - start):
                while len(self.ready) < GROUP_ROWS and time.monotonic() - start < GROUP_SECONDS:
                    try:
                        self.ready.append(await anext(self._records))
                    except StopAsyncIteration:
                        return False
        return True

    async def close(self, read_warnings: bool) -> None:
        """Leave the rest of a cut result unread. Drops the connection if that takes too long."""
        try:
            async with asyncio.timeout(1):
                if read_warnings and not self.dropped:
                    self.warnings = _unknown_names(await self._result.consume())
                await self._session.close()
        except (TimeoutError, Neo4jError, DriverError):
            self._session.cancel()
            self.dropped = True

    @contextmanager
    def _query_errors(self) -> Iterator[None]:
        try:
            yield
        except TimeoutError as error:
            self.dropped = True
            message = f"The query was stopped at the limit of {self._seconds} seconds."
            raise QueryFailed(message) from error
        except Neo4jError as error:
            raise QueryFailed(str(error)) from error
        except DriverError as error:
            self.dropped = True
            raise QueryFailed(str(error)) from error


async def _other_queries(session: AsyncSession) -> list[str]:
    result = await session.run(
        Query(
            """SHOW TRANSACTIONS YIELD currentQuery, metaData
               WHERE coalesce(metaData.tag, '') <> $watch RETURN currentQuery""",
            metadata={"tag": WATCH},
        ),
        watch=WATCH,
    )
    # An open transaction can be between two queries.
    return [" ".join(str(row[0]).split())[:200] or "(no query)" for row in await result.values()]


def _unknown_names(summary: ResultSummary) -> list[str]:
    """The warnings about names that are not in the graph. SQL gives an error for these."""
    return [
        status.status_description
        for status in summary.gql_status_objects
        if status.gql_status in UNKNOWN_NAMES
    ]


def _with_warnings(text: str, warnings: Sequence[str]) -> str:
    return "\n".join([text, *(f"({warning})" for warning in warnings)])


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
