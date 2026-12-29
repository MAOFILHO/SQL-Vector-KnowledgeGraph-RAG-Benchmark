"""Load the normalised facts into Postgres and check the counts."""

import time
from collections.abc import Sequence
from dataclasses import astuple, fields, replace
from typing import Any

import psycopg
from psycopg import sql

from src.config import PostgresConfig
from src.load.counts import check_counts
from src.load.normalise import Facts
from src.load.result import LoadResult

Connection = psycopg.Connection[tuple[Any, ...]]

# Column names match the fields in normalise.py, in any order.
SCHEMA = """
DROP TABLE IF EXISTS companies, insiders, filings, insider_links, subsidiaries, chunks CASCADE;

CREATE TABLE companies (
    cik                bigint PRIMARY KEY,
    name               text,
    sic                text,
    sic_description    text,
    fiscal_year_end    text,
    assistant_director text
);
CREATE TABLE insiders (
    owner_cik bigint PRIMARY KEY,
    name      text
);
CREATE TABLE filings (
    accession_number text PRIMARY KEY,
    company_cik      bigint NOT NULL REFERENCES companies,
    form_type        text NOT NULL,
    filing_date      date NOT NULL,
    period_of_report date,
    acceptance_dt    timestamp NOT NULL,
    file_number      text NOT NULL,
    index_url        text NOT NULL,
    primary_doc_url  text NOT NULL
);
CREATE TABLE insider_links (
    accession_number text NOT NULL,
    owner_cik        bigint NOT NULL REFERENCES insiders,
    issuer_cik       bigint NOT NULL REFERENCES companies,
    relationship     text,
    is_officer       boolean NOT NULL,
    is_director      boolean NOT NULL,
    is_ten_pct_owner boolean NOT NULL,
    is_other         boolean NOT NULL,
    officer_title    text,
    filing_date      date NOT NULL,
    period_of_report date NOT NULL,
    doc_type         text NOT NULL,
    PRIMARY KEY (accession_number, owner_cik, issuer_cik)
);
CREATE TABLE subsidiaries (
    subsidiary_id    integer PRIMARY KEY,
    accession_number text NOT NULL REFERENCES filings,
    parent_cik       bigint NOT NULL REFERENCES companies,
    subsidiary_name  text NOT NULL,
    jurisdiction     text
);
CREATE TABLE chunks (
    chunk_id         text PRIMARY KEY,
    accession_number text NOT NULL REFERENCES filings,
    company_cik      bigint NOT NULL REFERENCES companies,
    item_code        text NOT NULL,
    item_title       text NOT NULL,
    position         integer NOT NULL,
    text             text NOT NULL,
    search           tsvector GENERATED ALWAYS AS (to_tsvector('english', text)) STORED
);
"""

# Built after the rows are in, which is faster.
INDEXES = """
CREATE INDEX ON filings (company_cik);
CREATE INDEX ON insider_links (owner_cik);
CREATE INDEX ON insider_links (issuer_cik);
CREATE INDEX ON subsidiaries (parent_cik);
CREATE INDEX ON chunks (company_cik);
CREATE INDEX ON chunks USING gin (search);
ANALYZE companies, insiders, filings, insider_links, subsidiaries, chunks;
"""

# normalise.py checks that companies.jsonl and filings.jsonl cover the same companies,
# so counting the companies with filings counts the rows of companies.jsonl.
COUNTS = {
    "companies in companies.jsonl": "SELECT count(DISTINCT company_cik) FROM filings",
    "filings": "SELECT count(*) FROM filings",
    "insider link rows": "SELECT count(*) FROM insider_links",
    "insiders": "SELECT count(*) FROM insiders",
    "companies with insider links": "SELECT count(DISTINCT issuer_cik) FROM insider_links",
    "subsidiaries": "SELECT count(*) FROM subsidiaries",
    "parent companies": "SELECT count(DISTINCT parent_cik) FROM subsidiaries",
    "10-K sections": "SELECT count(DISTINCT (accession_number, item_code)) FROM chunks",
    "companies with 10-K text": "SELECT count(DISTINCT company_cik) FROM chunks",
}


def connect_admin(config: PostgresConfig, autocommit: bool = False) -> Connection:
    return _connect(config, config.admin_user, config.admin_password, autocommit=autocommit)


def connect_arms(config: PostgresConfig) -> Connection:
    """Connect as the user that the arms use: it cannot write, and its queries time out."""
    # Set here as well as on the user, because a user may change its own stored defaults.
    limits = (
        f"-c statement_timeout={config.arms_timeout_seconds}s "
        "-c default_transaction_read_only=on"
    )
    return _connect(config, config.arms_user, config.arms_password, options=limits)


def create_database_if_missing(config: PostgresConfig) -> None:
    # "postgres" is the maintenance database, which every Postgres server has.
    with connect_admin(replace(config, database="postgres"), autocommit=True) as admin:
        if not admin.execute(
            "SELECT 1 FROM pg_database WHERE datname = %s", [config.database]
        ).fetchone():
            admin.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(config.database)))


def load_postgres(
    facts: Facts, config: PostgresConfig, expected: dict[str, int]
) -> LoadResult:
    """Replace everything in one transaction. If a count is wrong, the earlier data stays."""
    start = time.perf_counter()
    with connect_admin(config) as admin:
        admin.execute(SCHEMA)
        for table in fields(facts):
            _copy(admin, table.name, getattr(facts, table.name))
        admin.execute(INDEXES)
        counts = {name: count(admin, query) for name, query in COUNTS.items()}
        check_counts("Postgres", counts, expected)
        set_up_arms_user(admin, config)
        size = storage_bytes(admin)
    return LoadResult(counts, time.perf_counter() - start, size)


def _connect(
    config: PostgresConfig, user: str, password: str, autocommit: bool = False, options: str = ""
) -> Connection:
    return psycopg.connect(
        host="127.0.0.1",
        port=config.port,
        dbname=config.database,
        user=user,
        password=password,
        autocommit=autocommit,
        options=options,
        connect_timeout=5,
    )


def _copy(admin: Connection, table: str, rows: Sequence[Any]) -> None:
    columns = [sql.Identifier(f.name) for f in fields(rows[0])]
    statement = sql.SQL("COPY {} ({}) FROM STDIN").format(
        sql.Identifier(table), sql.SQL(", ").join(columns)
    )
    with admin.cursor().copy(statement) as copy:
        for row in rows:
            copy.write_row(astuple(row))


def count(admin: Connection, query: str) -> int:
    row = admin.execute(query.encode()).fetchone()
    assert row is not None
    return int(row[0])


def storage_bytes(admin: Connection) -> int:
    """The tables with their indexes."""
    return count(
        admin,
        """SELECT coalesce(sum(pg_total_relation_size(oid)), 0) FROM pg_class
           WHERE relkind = 'r' AND relnamespace = 'public'::regnamespace""",
    )


def set_up_arms_user(admin: Connection, config: PostgresConfig) -> None:
    user = sql.Identifier(config.arms_user)
    exists = admin.execute(
        "SELECT 1 FROM pg_roles WHERE rolname = %s", [config.arms_user]
    ).fetchone()
    if not exists:
        admin.execute(sql.SQL("CREATE ROLE {}").format(user))
    names = {
        "user": user,
        "database": sql.Identifier(config.database),
        "password": sql.Literal(config.arms_password),
        "timeout": sql.Literal(f"{config.arms_timeout_seconds}s"),
    }
    for statement in (
        "ALTER ROLE {user} LOGIN PASSWORD {password}",
        "ALTER ROLE {user} SET statement_timeout = {timeout}",
        "ALTER ROLE {user} SET default_transaction_read_only = on",
        # Every user may create temporary tables unless this is taken away.
        "REVOKE TEMPORARY ON DATABASE {database} FROM PUBLIC",
        "GRANT SELECT ON ALL TABLES IN SCHEMA public TO {user}",
    ):
        admin.execute(sql.SQL(statement).format(**names))
