"""Load the normalised facts into Neo4j, check the counts, and leave it read-only."""

from collections.abc import Iterator, Sequence
from contextlib import AbstractContextManager, contextmanager
from dataclasses import asdict, fields
from itertools import batched
from typing import Any, LiteralString

from neo4j import READ_ACCESS, WRITE_ACCESS, GraphDatabase, ManagedTransaction, Session

from src.config import Neo4jConfig
from src.containers import start_neo4j
from src.load.counts import check_counts
from src.load.normalise import Facts

BATCH_SIZE = 10_000

# These also index the IDs, which the load and the arms need.
CONSTRAINTS: tuple[LiteralString, ...] = (
    "CREATE CONSTRAINT IF NOT EXISTS FOR (n:Company) REQUIRE n.cik IS UNIQUE",
    "CREATE CONSTRAINT IF NOT EXISTS FOR (n:Insider) REQUIRE n.owner_cik IS UNIQUE",
    "CREATE CONSTRAINT IF NOT EXISTS FOR (n:Filing) REQUIRE n.accession_number IS UNIQUE",
    "CREATE CONSTRAINT IF NOT EXISTS FOR (n:Subsidiary) REQUIRE n.subsidiary_id IS UNIQUE",
)

# One statement for each list in Facts, in the same order. Properties match the fields in
# normalise.py, except that an ID of another node becomes a link. Empty fields are left out.
LOAD: dict[str, LiteralString] = {
    "companies": "UNWIND $rows AS row CREATE (n:Company) SET n = row",
    "insiders": "UNWIND $rows AS row CREATE (n:Insider) SET n = row",
    "filings": """
        UNWIND $rows AS row
        MATCH (c:Company {cik: row.company_cik})
        CREATE (c)-[:FILED]->(n:Filing)
        SET n = row REMOVE n.company_cik""",
    # One link per row, so an amended form adds a link but never an insider or a company.
    "insider_links": """
        UNWIND $rows AS row
        MATCH (i:Insider {owner_cik: row.owner_cik})
        MATCH (c:Company {cik: row.issuer_cik})
        CREATE (i)-[l:INSIDER_OF]->(c)
        SET l = row REMOVE l.owner_cik, l.issuer_cik""",
    "subsidiaries": """
        UNWIND $rows AS row
        MATCH (c:Company {cik: row.parent_cik})
        MATCH (f:Filing {accession_number: row.accession_number})
        CREATE (c)-[:HAS_SUBSIDIARY]->(n:Subsidiary)<-[:LISTS]-(f)
        SET n = row REMOVE n.parent_cik, n.accession_number""",
}

# The same names as in postgres.py. Counting through the links proves that the links exist.
COUNTS: dict[str, LiteralString] = {
    "companies in companies.jsonl": "MATCH (c:Company)-[:FILED]->() RETURN count(DISTINCT c)",
    "filings": "MATCH (:Company)-[:FILED]->(f:Filing) RETURN count(f)",
    "insider link rows": "MATCH (:Insider)-[l:INSIDER_OF]->(:Company) RETURN count(l)",
    "insiders": "MATCH (i:Insider) RETURN count(i)",
    "companies with insider links": (
        "MATCH (:Insider)-[:INSIDER_OF]->(c:Company) RETURN count(DISTINCT c)"
    ),
    "subsidiaries": "MATCH (:Company)-[:HAS_SUBSIDIARY]->(s:Subsidiary) RETURN count(s)",
    "parent companies": "MATCH (c:Company)-[:HAS_SUBSIDIARY]->() RETURN count(DISTINCT c)",
}


def admin_session(config: Neo4jConfig) -> AbstractContextManager[Session]:
    return _session(config, WRITE_ACCESS)


def arms_session(config: Neo4jConfig) -> AbstractContextManager[Session]:
    """What the arms use: it cannot write, and the server stops its queries at the limit.

    Community has no user roles, so the arms share the admin user. Read access also blocks
    changes to users and passwords, which the read-only setting does not cover.
    Never pass a timeout with a query: it would replace the server's limit.
    """
    return _session(config, READ_ACCESS)


def load_neo4j(facts: Facts, config: Neo4jConfig, expected: dict[str, int]) -> dict[str, int]:
    """Replace everything in one transaction. If a count is wrong, the earlier data stays.

    Neo4j restarts twice: to lift read-only, and to set it back whether or not the load worked.
    """
    try:
        start_neo4j(config, read_only=False)
        with admin_session(config) as admin:
            for constraint in CONSTRAINTS:
                admin.run(constraint).consume()
            return admin.execute_write(_replace_all, facts, expected)
    finally:
        start_neo4j(config, read_only=True)


@contextmanager
def _session(config: Neo4jConfig, access: str) -> Iterator[Session]:
    with (
        GraphDatabase.driver(
            f"bolt://127.0.0.1:{config.bolt_port}", auth=(config.user, config.password)
        ) as driver,
        driver.session(default_access_mode=access) as session,
    ):
        yield session


def _replace_all(
    tx: ManagedTransaction, facts: Facts, expected: dict[str, int]
) -> dict[str, int]:
    tx.run("MATCH (n) DETACH DELETE n").consume()
    for field in fields(facts):
        rows: Sequence[Any] = getattr(facts, field.name)
        for batch in batched(rows, BATCH_SIZE):
            tx.run(LOAD[field.name], rows=[asdict(row) for row in batch]).consume()
    counts = {name: _count(tx, query) for name, query in COUNTS.items()}
    check_counts("Neo4j", counts, expected)
    return counts


def _count(tx: ManagedTransaction, query: LiteralString) -> int:
    return int(tx.run(query).single(strict=True)[0])
