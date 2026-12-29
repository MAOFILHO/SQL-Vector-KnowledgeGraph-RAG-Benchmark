"""The sql arm: the LLM writes SQL for the Postgres tables."""

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from src.arms.arm import Arm, Result, Tool, query_text
from src.arms.llm import LLM
from src.arms.postgres import ReadOnlyPostgres
from src.config import Config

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
"""


@contextmanager
def sql_arm(config: Config, llm: LLM) -> Iterator[Arm]:
    database = ReadOnlyPostgres(config.postgres, config.llm)

    def run(arguments: dict[str, Any]) -> Result:
        return database.run(query_text(arguments))

    try:
        tool = Tool(
            name="run_sql",
            description="Run one read-only SQL statement and get its rows.",
            input_schema={
                "type": "object",
                "properties": {"query": {"type": "string"}},
                "required": ["query"],
            },
            run=run,
        )
        yield Arm("sql", SCHEMA, [tool], llm, config.llm)
    finally:
        database.close()
