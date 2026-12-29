"""The sql arm: the LLM writes SQL for the Postgres tables."""

from collections.abc import Generator, Iterator
from contextlib import contextmanager
from itertools import chain, islice
from typing import Any, cast

import psycopg

from src.arms.arm import Arm, QueryFailed, Result, Tool, format_rows
from src.arms.llm import LLM
from src.config import Config
from src.load.postgres import Connection, connect_arms

SCHEMA = """\
The data is in a Postgres 17 database. These are the tables:

companies(cik, name, sic, sic_description, fiscal_year_end, assistant_director)
  sic_description is the industry. fiscal_year_end is MMDD.
insiders(owner_cik, name)
  Names are mostly written as LAST FIRST MIDDLE. Two insiders can share a name.
filings(accession_number, company_cik, form_type, filing_date, period_of_report,
        acceptance_dt, file_number)
insider_links(accession_number, owner_cik, issuer_cik, relationship, is_officer,
              is_director, is_ten_pct_owner, is_other, officer_title, filing_date,
              period_of_report, doc_type)
  One row per insider form: insider owner_cik has these roles at company issuer_cik.
  The same fact can be in several rows, so count distinct insiders or companies.
subsidiaries(subsidiary_id, accession_number, parent_cik, subsidiary_name, jurisdiction)
chunks(chunk_id, accession_number, company_cik, item_code, item_title, position, text, search)
  Pieces of 10-K text. For a word search use:
  search @@ websearch_to_tsquery('english', 'your words')

company_cik, issuer_cik and parent_cik refer to companies.cik. Compare names with ILIKE.

Evidence IDs:
  a text chunk: its chunk_id
  a company: company:<cik>
  a filing: filing:<accession_number>
  an insider link: insider_link:<accession_number>:<owner_cik>:<issuer_cik>
  a subsidiary: subsidiary:<subsidiary_id>
"""


@contextmanager
def sql_arm(config: Config, llm: LLM) -> Iterator[Arm]:
    database = _Database(config)
    try:
        tool = Tool(
            name="run_sql",
            description="Run one read-only SQL statement and get its rows.",
            input_schema={
                "type": "object",
                "properties": {"query": {"type": "string"}},
                "required": ["query"],
            },
            run=database.run,
        )
        yield Arm("sql", SCHEMA, [tool], llm, config.llm)
    finally:
        database.close()


class _Database:
    """One connection for all queries, replaced if a statement from the LLM breaks it."""

    def __init__(self, config: Config) -> None:
        self._config = config
        self._connection = connect_arms(config.postgres)

    def close(self) -> None:
        self._connection.close()

    def run(self, arguments: dict[str, Any]) -> Result:
        query = arguments.get("query")
        if not isinstance(query, str):
            raise QueryFailed("The tool needs a `query` with the SQL text.")
        cursor = self._connection.cursor()
        # stream() accepts only one statement, and lets us stop reading a very long result.
        statement = query.encode(errors="replace")
        rows = cast(Generator[tuple[Any, ...]], cursor.stream(statement))
        try:
            readable = _with_query_errors(rows)
            first = list(islice(readable, 1))  # the column names are known once a row arrives
            columns = [column.name for column in cursor.description or []]
            llm = self._config.llm
            return format_rows(
                columns,
                chain(first, readable),
                llm.max_result_characters,
                llm.max_measured_characters,
            )
        finally:
            rows.close()
            self._reset()

    def _reset(self) -> None:
        """Undo any setting that the statement changed, such as the time limit."""
        try:
            self._connection.rollback()
        except psycopg.Error:
            # Fails if the database itself is gone, which is not the LLM's mistake.
            self._connection.close()
            self._connection = connect_arms(self._config.postgres)


def _with_query_errors(rows: Iterator[tuple[Any, ...]]) -> Iterator[tuple[Any, ...]]:
    try:
        yield from rows
    except psycopg.Error as error:
        raise QueryFailed(str(error)) from error
