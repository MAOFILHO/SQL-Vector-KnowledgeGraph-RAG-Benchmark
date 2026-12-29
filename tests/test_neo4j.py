"""What Neo4j holds and allows after a load. Needs Docker."""

import time
from collections.abc import Iterator
from typing import LiteralString

import pytest
from neo4j.exceptions import ClientError

from src.config import Neo4jConfig
from src.load.neo4j import arms_session
from src.load.normalise import Facts
from tests.neo4j_container import assert_writes_are_rejected, loaded_container, rows


@pytest.fixture(scope="module")
def loaded(facts: Facts) -> Iterator[Neo4jConfig]:
    with loaded_container(facts, "test", port_offset=1) as config:
        yield config


def test_every_fact_is_loaded_once(facts: Facts, loaded: Neo4jConfig) -> None:
    assert dict(rows(loaded, "MATCH (n) RETURN labels(n)[0], count(*)")) == {
        "Company": len(facts.companies),
        "Insider": len(facts.insiders),
        "Filing": len(facts.filings),
        "Subsidiary": len(facts.subsidiaries),
        "Chunk": len(facts.chunks),
    }
    assert dict(rows(loaded, "MATCH ()-[r]->() RETURN type(r), count(*)")) == {
        "INSIDER_OF": len(facts.insider_links),
        "FILED": len(facts.filings),
        "HAS_SUBSIDIARY": len(facts.subsidiaries),
        "LISTS": len(facts.subsidiaries),
        "HAS_CHUNK": len(facts.chunks),
        "CONTAINS": len(facts.chunks),
    }


def test_chunks_are_the_shared_ones(facts: Facts, loaded: Neo4jConfig) -> None:
    found = rows(
        loaded,
        """MATCH (c:Company)-[:HAS_CHUNK]->(n:Chunk)<-[:CONTAINS]-(f:Filing)
           RETURN n.chunk_id, n.text, c.cik, f.accession_number""",
    )
    assert sorted(found) == sorted(
        [c.chunk_id, c.text, c.company_cik, c.accession_number] for c in facts.chunks
    )


def test_chunks_can_be_searched_by_word_but_not_by_vector(loaded: Neo4jConfig) -> None:
    found = rows(
        loaded,
        "CALL db.index.fulltext.queryNodes('chunk_text', 'hurricane') YIELD node RETURN node.text",
    )
    assert found
    assert all("hurricane" in text.casefold() for [text] in found)
    types = {kind for [kind] in rows(loaded, "SHOW INDEXES YIELD type RETURN type")}
    assert "FULLTEXT" in types
    assert "VECTOR" not in types


def test_corrected_roles_are_loaded_and_web_addresses_are_not(loaded: Neo4jConfig) -> None:
    [joined] = rows(
        loaded,
        """MATCH ()-[l:INSIDER_OF {relationship: 'DirectorOther'}]->()
           RETURN count(l), count(CASE WHEN l.is_director AND l.is_other THEN 1 END)""",
    )
    assert joined == [238, 238]
    [[addresses]] = rows(
        loaded,
        """MATCH (f:Filing) WHERE any(key IN keys(f) WHERE key CONTAINS 'url')
           RETURN count(f)""",
    )
    assert addresses == 0


def test_amended_forms_do_not_duplicate_insiders_or_companies(loaded: Neo4jConfig) -> None:
    [[amended]] = rows(
        loaded, "MATCH ()-[l:INSIDER_OF]->() WHERE l.doc_type ENDS WITH '/A' RETURN count(l)"
    )
    assert amended > 0
    [[insiders, insider_ids]] = rows(
        loaded, "MATCH (i:Insider) RETURN count(i), count(DISTINCT i.owner_cik)"
    )
    [[companies, company_ids]] = rows(
        loaded, "MATCH (c:Company) RETURN count(c), count(DISTINCT c.cik)"
    )
    assert insiders == insider_ids == 37_704
    assert companies == company_ids


def test_loaded_facts_answer_the_worked_examples_in_the_spec(loaded: Neo4jConfig) -> None:
    [[name, directors]] = rows(
        loaded,
        """MATCH (i:Insider)-[l:INSIDER_OF]->(c:Company) WHERE l.is_director
           RETURN c.name, count(DISTINCT i) AS directors ORDER BY directors DESC LIMIT 1""",
    )
    assert (name.casefold(), directors) == ("ncino, inc.", 29)

    [[pharma]] = rows(
        loaded,
        """MATCH (c:Company) WHERE toLower(c.sic_description) = 'pharmaceutical preparations'
           RETURN count(c)""",
    )
    assert pharma == 336

    # From Lockheed Martin to Cheniere Energy.
    [[links]] = rows(
        loaded,
        """MATCH (a:Company {cik: 936468}), (b:Company {cik: 3570})
           MATCH p = SHORTEST 1 (a)(()-[r:INSIDER_OF WHERE r.is_director]-())+(b)
           RETURN length(p)""",
    )
    assert links == 4  # 2 board hops


def test_database_rejects_writes_after_loading(loaded: Neo4jConfig) -> None:
    assert_writes_are_rejected(loaded)


@pytest.mark.parametrize(
    "statement",
    [
        "CREATE (:Insider {owner_cik: -1})",
        "MATCH (c:Company) SET c.name = 'x'",
        "MATCH (f:Filing) DETACH DELETE f",
        "CREATE INDEX extra FOR (c:Company) ON (c.name)",
        # Users live in another database, which the read-only setting does not cover.
        "CREATE USER extra SET PASSWORD 'extra-extra'",
    ],
)
def test_arms_cannot_write(loaded: Neo4jConfig, statement: LiteralString) -> None:
    with arms_session(loaded) as arms, pytest.raises(ClientError) as error:
        arms.run(statement).consume()
    assert error.value.code in {
        "Neo.ClientError.Statement.AccessMode",
        "Neo.ClientError.General.WriteOnReadOnlyAccessDatabase",
    }


def test_arms_queries_are_stopped_at_the_time_limit(loaded: Neo4jConfig) -> None:
    start = time.monotonic()
    with arms_session(loaded) as arms, pytest.raises(ClientError, match="terminated"):
        # Would take hours.
        arms.run(
            "UNWIND range(1, 1000000000) AS a UNWIND range(1, 1000) AS b RETURN count(*)"
        ).consume()
    assert 2 < time.monotonic() - start < 15
