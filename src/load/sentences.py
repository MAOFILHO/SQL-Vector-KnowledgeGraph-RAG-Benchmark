"""Write each structured row as one plain sentence, for the vector store.

Every field is included except the two web addresses of a filing: they carry no meaning to
embed, and no question asks for them. Companies known only from insider forms have no row in
companies.jsonl, so they appear in the sentences of their insider links.
"""

from dataclasses import dataclass

from src.load.normalise import Company, Facts, Filing, InsiderLink, Subsidiary


@dataclass(frozen=True, slots=True)
class Sentence:
    passage_id: str
    kind: str
    text: str


def sentences(facts: Facts) -> list[Sentence]:
    companies = {
        c.cik: f"{c.name or 'a company without a name'} (CIK {c.cik})" for c in facts.companies
    }
    insiders = {
        i.owner_cik: f"{i.name or 'An insider without a name'} (owner CIK {i.owner_cik})"
        for i in facts.insiders
    }
    listed = {f.company_cik for f in facts.filings}
    return [
        *(
            Sentence(f"company:{c.cik}", "company", _company(c, companies[c.cik]))
            for c in facts.companies
            if c.cik in listed
        ),
        *(
            Sentence(f"filing:{f.accession_number}", "filing", _filing(f, companies[f.company_cik]))
            for f in facts.filings
        ),
        *(
            Sentence(
                f"insider_link:{x.accession_number}:{x.owner_cik}:{x.issuer_cik}",
                "insider link",
                _insider_link(x, insiders[x.owner_cik], companies[x.issuer_cik]),
            )
            for x in facts.insider_links
        ),
        *(
            Sentence(
                f"subsidiary:{s.subsidiary_id}",
                "subsidiary",
                _subsidiary(s, companies[s.parent_cik]),
            )
            for s in facts.subsidiaries
        ),
    ]


def _company(c: Company, name: str) -> str:
    text = f"{name} is a company"
    if c.sic_description:
        text += f" in the industry {c.sic_description} (SIC code {c.sic})"
    if c.fiscal_year_end:
        month, day = c.fiscal_year_end[:2], c.fiscal_year_end[2:]
        text += f", with a fiscal year that ends on {month}-{day} (month-day)"
    if c.assistant_director:
        text += f", assigned to the SEC {c.assistant_director}"
    return text + "."


def _filing(f: Filing, company: str) -> str:
    period = f" for the period {f.period_of_report}" if f.period_of_report else ""
    return (
        f"{company} filed a Form {f.form_type} on {f.filing_date}{period}, "
        f"accepted at {f.acceptance_dt}, with accession number {f.accession_number} "
        f"and file number {f.file_number}."
    )


def _insider_link(x: InsiderLink, insider: str, company: str) -> str:
    known = {
        "Director": ("director", x.is_director),
        "Officer": ("officer", x.is_officer),
        "TenPercentOwner": ("ten percent owner", x.is_ten_pct_owner),
        "Other": ("person with another relationship", x.is_other),
    }
    roles = [name for name, holds in known.values() if holds]
    role = f"a {' and '.join(roles)}" if roles else "an insider"
    # A few forms say more than the yes/no fields do, such as "DirectorOther".
    covered = {word for word, (_, holds) in known.items() if holds}
    if x.relationship and set(x.relationship.split(",")) != covered:
        role += f' (relationship given as "{x.relationship}")'
    if x.officer_title:
        role += f" ({x.officer_title})"
    return (
        f"{insider} is {role} of {company}, "
        f"according to a Form {x.doc_type} filed on {x.filing_date} "
        f"for the period {x.period_of_report} with accession number {x.accession_number}."
    )


def _subsidiary(s: Subsidiary, parent: str) -> str:
    place = f" with the jurisdiction given as {s.jurisdiction}" if s.jurisdiction else ""
    return (
        f"{s.subsidiary_name} is a subsidiary of {parent}{place}, "
        f"according to the filing with accession number {s.accession_number}."
    )
