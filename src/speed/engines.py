"""The three engines of the speed track, each on its own database for generated data.

The question is always the same: how many nodes can be reached from a start within k hops? It is
written in two styles. The SQL is ported from references/bench_sparse.py. Neo4j replaces Kuzu.
"""

import tempfile
import threading
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from itertools import batched
from pathlib import Path
from typing import Literal, Protocol

import duckdb
import psycopg
from neo4j import Query
from neo4j.exceptions import Neo4jError

from src.config import Neo4jConfig
from src.containers import compose, start_neo4j, temporary_neo4j, temporary_postgres
from src.load.neo4j import open_driver
from src.load.postgres import Connection, connect_admin
from src.speed.network import Network

Style = Literal["simple", "optimised"]
STYLES: tuple[Style, ...] = ("simple", "optimised")
# The start is always a parameter, as in a real application. Written into the query text, it
# would make Neo4j plan every query again, which adds about 40 ms.
Parameters = dict[str, int]

DUCKDB_THREADS = 2  # as in the earlier scripts
# The Docker disk also holds the benchmark databases, so a query must never fill it.
TEMPORARY_SPACE_GB = 3
DUCKDB_MEMORY_GB = 2
# Closer to DuckDB's 2 GB than the defaults (128 MB and 4 MB), which run 1 used.
POSTGRES_MEMORY = {"shared_buffers": "1GB", "work_mem": "256MB"}
WARM_UP_QUERIES = 500
BATCH_SIZE = 10_000


class QueryTimeout(Exception):
    """The query was stopped at the time limit."""


class OutOfSpace(Exception):
    """The query needed more memory or temporary disk space than it may use."""


class Engine(Protocol):
    name: str
    version: str
    settings: dict[str, str]  # as the engine reports them

    def load(self, network: Network) -> None:
        """Replace what is there."""

    def ask(self, query: str, parameters: Parameters | None = None) -> int:
        """Run a query that returns one number, within the limits."""

    def reached(self, style: Style, start: int, hops: int) -> int:
        """Count the nodes within `hops` of `start`, without the start itself."""


def _text(error: Exception) -> str:
    return f"{type(error).__name__}: {error}"


def _sql(style: Style, hops: int, start: str) -> str:
    """`start` is the parameter, as this engine writes it."""
    # UNION ALL follows every route. UNION drops repeated nodes at each depth.
    union = {"simple": "UNION ALL", "optimised": "UNION"}[style]
    return f"""
        WITH RECURSIVE reached(id, depth) AS (
            SELECT {start}::integer, 0
            {union}
            SELECT links.target, reached.depth + 1
            FROM reached JOIN links ON links.source = reached.id
            WHERE reached.depth < {hops:d}
        )
        SELECT count(DISTINCT id) FROM reached WHERE id <> {start}"""


class Postgres:
    name = "postgres"

    def __init__(self, connection: Connection, limit_seconds: float) -> None:
        self._connection = connection
        self._limit_ms = int(limit_seconds * 1000)
        self.version = connection.info.parameter_status("server_version") or "unknown"
        connection.execute(f"SET temp_file_limit = '{TEMPORARY_SPACE_GB}GB'".encode())
        names = (
            "shared_buffers",
            "work_mem",
            "hash_mem_multiplier",
            "temp_file_limit",
            "max_parallel_workers_per_gather",
        )
        self.settings = {
            name: str(value)
            for name in names
            for [value] in connection.execute(f"SHOW {name}".encode())
        }

    def load(self, network: Network) -> None:
        run = self._connection.execute
        run("SET statement_timeout = 0")
        run("DROP TABLE IF EXISTS links")
        run("CREATE TABLE links (source integer, target integer)")
        with self._connection.cursor().copy("COPY links FROM STDIN") as copy:
            for link in network.links:
                copy.write_row(link)
        run("ALTER TABLE links ADD PRIMARY KEY (source, target)")
        run("VACUUM ANALYZE links")
        run(f"SET statement_timeout = {self._limit_ms:d}".encode())

    def ask(self, query: str, parameters: Parameters | None = None) -> int:
        try:
            row = self._connection.execute(query.encode(), parameters).fetchone()
        except psycopg.errors.QueryCanceled as error:
            raise QueryTimeout(_text(error)) from error
        except (psycopg.errors.ConfigurationLimitExceeded, psycopg.errors.DiskFull) as error:
            raise OutOfSpace(_text(error)) from error
        assert row is not None
        return int(row[0])

    def reached(self, style: Style, start: int, hops: int) -> int:
        return self.ask(_sql(style, hops, "%(start)s"), {"start": start})


@contextmanager
def open_postgres(
    limit_seconds: float, name: str = "speed-postgres", port_offset: int = 2
) -> Iterator[Postgres]:
    """A new container, so that the benchmark's own Postgres keeps its settings. Removed at the end.

    `shared_buffers` is read only when the server starts.
    """
    with temporary_postgres(name, port_offset) as (config, restart):
        with connect_admin(config, autocommit=True) as connection:
            for setting, value in POSTGRES_MEMORY.items():
                connection.execute(f"ALTER SYSTEM SET {setting} = '{value}'".encode())
        restart()
        with connect_admin(config, autocommit=True) as connection:
            yield Postgres(connection, limit_seconds)


class DuckDB:
    name = "duckdb"
    version = duckdb.__version__

    def __init__(self, connection: duckdb.DuckDBPyConnection, limit_seconds: float) -> None:
        self._connection = connection
        self._limit_seconds = limit_seconds
        self.settings = {}
        for name in ("memory_limit", "max_temp_directory_size", "threads"):
            row = connection.execute(f"SELECT current_setting('{name}')").fetchone()
            assert row is not None
            self.settings[name] = str(row[0])

    def load(self, network: Network) -> None:
        self._connection.execute("CREATE OR REPLACE TABLE links (source INTEGER, target INTEGER)")
        with tempfile.NamedTemporaryFile("w", suffix=".csv") as file:
            file.writelines(f"{source},{target}\n" for source, target in network.links)
            file.flush()
            self._connection.execute(f"COPY links FROM '{file.name}' (HEADER false)")

    def ask(self, query: str, parameters: Parameters | None = None) -> int:
        # DuckDB has no time limit of its own.
        timer = threading.Timer(self._limit_seconds, self._connection.interrupt)
        timer.start()
        try:
            row = self._connection.execute(query, parameters).fetchone()
        except duckdb.InterruptException as error:
            raise QueryTimeout(_text(error)) from error
        except duckdb.OutOfMemoryException as error:
            raise OutOfSpace(_text(error)) from error
        finally:
            timer.cancel()
            timer.join()  # so that a late interrupt cannot hit the next query
        assert row is not None
        return int(row[0])

    def reached(self, style: Style, start: int, hops: int) -> int:
        return self.ask(_sql(style, hops, "$start"), {"start": start})


@contextmanager
def open_duckdb(limit_seconds: float) -> Iterator[DuckDB]:
    """A new database file in a temporary folder. It runs in this process, not in Docker."""
    with (
        tempfile.TemporaryDirectory() as folder,
        duckdb.connect(Path(folder) / "speed.duckdb") as connection,
    ):
        connection.execute(f"SET threads = {DUCKDB_THREADS}")
        connection.execute(f"SET memory_limit = '{DUCKDB_MEMORY_GB}GB'")
        connection.execute(f"SET max_temp_directory_size = '{TEMPORARY_SPACE_GB}GB'")
        yield DuckDB(connection, limit_seconds)


class Neo4j:
    name = "neo4j"

    def __init__(
        self, config: Neo4jConfig, limit_seconds: float, cut_off_seconds: float
    ) -> None:
        self._config = config
        self._limit_seconds = limit_seconds
        self._cut_off_seconds = cut_off_seconds
        self._nodes = 1
        self._worker = ThreadPoolExecutor(1)
        self._connect()
        with self._driver.session() as session:
            found = session.run(
                "CALL dbms.components() YIELD name, versions "
                "WHERE name = 'Neo4j Kernel' RETURN versions[0]"
            )
            self.version = str(found.single(strict=True)[0])
            shown = session.run(
                "SHOW SETTINGS 'server.memory.heap.max_size', 'server.memory.pagecache.size' "
                "YIELD name, value"
            )
            self.settings = {str(row["name"]): str(row["value"]) for row in shown}

    def load(self, network: Network) -> None:
        with self._driver.session() as session:
            session.run(
                "MATCH (n) CALL (n) { DETACH DELETE n } IN TRANSACTIONS OF 1000 ROWS"
            ).consume()
            session.run(
                "CREATE CONSTRAINT IF NOT EXISTS FOR (n:Node) REQUIRE n.id IS UNIQUE"
            ).consume()
            session.run(
                "UNWIND range(0, $last) AS id CREATE (:Node {id: id})", last=network.nodes - 1
            ).consume()
            for batch in batched(network.links, BATCH_SIZE):
                session.run(
                    """UNWIND $links AS link
                       MATCH (a:Node {id: link[0]}) MATCH (b:Node {id: link[1]})
                       CREATE (a)-[:LINK]->(b)""",
                    links=[list(link) for link in batch],
                ).consume()
            # Like ANALYZE in Postgres. Otherwise the first queries get plans for an empty database.
            session.run("CALL db.prepareForReplanning()").consume()
        self._nodes = network.nodes
        self._warm_up()

    def ask(self, query: str, parameters: Parameters | None = None) -> int:
        """The server stops most queries at the limit, but some path searches ignore it.

        Those keep running and would slow down everything after them, so Neo4j is restarted.
        """
        answer = self._worker.submit(self._run, query, parameters)
        try:
            return answer.result(timeout=self._cut_off_seconds)
        except TimeoutError as error:
            self._restart()
            answer.exception()  # the lost connection has ended the query; wait for its thread
            raise QueryTimeout(
                f"No answer after {self._cut_off_seconds} seconds. Neo4j was restarted."
            ) from error
        except Neo4jError as error:
            code = error.code or ""
            if code.startswith("Neo.ClientError.Transaction.TransactionTimedOut"):
                raise QueryTimeout(_text(error)) from error
            if "OutOfMemory" in code:
                raise OutOfSpace(_text(error)) from error
            raise

    def reached(self, style: Style, start: int, hops: int) -> int:
        return self.ask(_cypher(style, hops), {"start": start})

    def close(self) -> None:
        self._worker.shutdown()
        self._session.close()
        self._driver.close()

    def _connect(self) -> None:
        self._driver = open_driver(self._config)
        self._session = self._driver.session()  # kept open, like the connections of the others

    def _run(self, query: str, parameters: Parameters | None) -> int:
        limited = Query(query, timeout=self._limit_seconds)
        return int(self._session.run(limited, parameters).single(strict=True)[0])

    def _restart(self) -> None:
        compose(["kill", "neo4j"], self._config, neo4j_read_only=False)
        start_neo4j(self._config, read_only=False)
        self._driver.close()
        self._connect()
        self._warm_up()

    def _warm_up(self) -> None:
        """Neo4j compiles its code while it runs, so its first queries are many times slower."""
        for number in range(WARM_UP_QUERIES):
            style = STYLES[number % len(STYLES)]
            hops = number // len(STYLES) % 2 + 1
            self._session.run(_cypher(style, hops), start=number % self._nodes).consume()


def _cypher(style: Style, hops: int) -> str:
    # Neo4j's planner makes both visit each node once, so they are close. That is a finding, not
    # a mistake: a simple query is not slow here. The optimised one reads no properties of `b`.
    if style == "simple":
        return f"""
            MATCH (:Node {{id: $start}})-[:LINK*1..{hops:d}]->(b:Node)
            WHERE b.id <> $start RETURN count(DISTINCT b.id)"""
    return f"""
        MATCH (a:Node {{id: $start}})-[:LINK*1..{hops:d}]->(b)
        WHERE b <> a RETURN count(DISTINCT b)"""


@contextmanager
def open_neo4j(
    config: Neo4jConfig,
    limit_seconds: float,
    name: str = "speed",
    port_offset: int = 4,
    cut_off_seconds: float | None = None,
) -> Iterator[Neo4j]:
    """A new container, because Community has one user database. Removed at the end.

    `cut_off_seconds` is when to stop waiting for a query that ignores the limit.
    """
    cut_off = limit_seconds + 5 if cut_off_seconds is None else cut_off_seconds
    with temporary_neo4j(config, name, port_offset) as own:
        start_neo4j(own, read_only=False)
        engine = Neo4j(own, limit_seconds, cut_off)
        try:
            yield engine
        except BaseException:
            # A query may still be running, after Ctrl-C for example. Do not wait for it.
            compose(["kill", "neo4j"], own, neo4j_read_only=False)
            raise
        finally:
            engine.close()
