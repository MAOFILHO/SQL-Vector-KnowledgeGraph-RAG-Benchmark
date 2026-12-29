"""Read-only Postgres queries for the sql and vector arms."""

from collections.abc import Generator, Iterator, Sequence
from itertools import chain, islice
from typing import Any, cast

import psycopg

from src.arms.arm import QueryFailed, Result, finish, format_rows
from src.config import LLMConfig, PostgresConfig
from src.load.postgres import connect_arms


class ReadOnlyPostgres:
    """One connection for all queries, replaced if a statement breaks it."""

    def __init__(self, config: PostgresConfig, limits: LLMConfig) -> None:
        self._config = config
        self._limits = limits
        self._connection = connect_arms(config)

    def close(self) -> None:
        self._connection.close()

    def run(self, query: str, parameters: Sequence[Any] | None = None) -> Result:
        cursor = self._connection.cursor()
        # stream() accepts only one statement, and lets us stop reading a very long result.
        statement = query.encode()
        rows = cast(Generator[tuple[Any, ...]], cursor.stream(statement, parameters))
        try:
            readable = _with_query_errors(rows)
            first = list(islice(readable, 1))  # the column names are known once a row arrives
            columns = [column.name for column in cursor.description or []]
            result = format_rows(
                columns,
                chain(first, readable),
                self._limits.max_result_characters,
                self._limits.max_measured_characters,
            )
        except BaseException:
            self._end(rows)
            raise
        return finish(result, lambda: self._end(rows))

    def _end(self, rows: Generator[tuple[Any, ...]]) -> None:
        rows.close()
        self._reset()

    def _reset(self) -> None:
        """Undo any setting that the statement changed, such as the time limit."""
        try:
            self._connection.rollback()
        except psycopg.Error:
            # Fails if the database itself is gone, which is not the LLM's mistake.
            self._connection.close()
            self._connection = connect_arms(self._config)


def _with_query_errors(rows: Iterator[tuple[Any, ...]]) -> Iterator[tuple[Any, ...]]:
    try:
        yield from rows
    except psycopg.Error as error:
        raise QueryFailed(str(error)) from error
