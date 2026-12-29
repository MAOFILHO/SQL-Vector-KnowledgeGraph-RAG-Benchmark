"""A small part of the real facts, for tests that need real embeddings but not all of them."""

from dataclasses import replace

from src.load.normalise import Facts

# McDonald's, New York Times and Ryan Specialty, of the example question.
COMPANIES = {63908, 71691, 1849253}


def small_facts(facts: Facts) -> Facts:
    links = [x for x in facts.insider_links if x.issuer_cik in COMPANIES]
    owners = {x.owner_cik for x in links}
    chunks = facts.chunks[:60]
    kept = COMPANIES | {c.company_cik for c in chunks}
    # Some more companies, so that a search has something to choose from.
    kept |= {f.company_cik for f in facts.filings[:50]}
    filings = [f for f in facts.filings if f.company_cik in kept]
    numbers = {f.accession_number for f in filings}
    return replace(
        facts,
        companies=[c for c in facts.companies if c.cik in kept],
        insiders=[i for i in facts.insiders if i.owner_cik in owners],
        filings=filings,
        insider_links=links,
        subsidiaries=[s for s in facts.subsidiaries if s.accession_number in numbers][:50],
        chunks=chunks,
    )


def small_counts(facts: Facts) -> dict[str, int]:
    """What the vector store counts. See COUNTS in src/load/vector.py."""
    return {
        "companies in companies.jsonl": len({f.company_cik for f in facts.filings}),
        "filings": len(facts.filings),
        "insider link rows": len(facts.insider_links),
        "subsidiaries": len(facts.subsidiaries),
        "10-K sections": len({(c.accession_number, c.item_code) for c in facts.chunks}),
    }
