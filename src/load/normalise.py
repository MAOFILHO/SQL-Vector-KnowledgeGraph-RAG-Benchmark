"""Turn the staged SEC files into the one set of facts that every engine loads.

The web addresses of filings are left out, so no engine holds them (SPEC section 3).
"""

import json
import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Any

Row = dict[str, Any]
ROLE = re.compile(r"Director|Officer|TenPercentOwner|Other|,")
Split = Callable[[str, str], list[str]]  # header and text in, chunks out


@dataclass(frozen=True, slots=True)
class Company:
    cik: int
    name: str | None
    sic: str | None
    sic_description: str | None
    fiscal_year_end: str | None
    assistant_director: str | None


@dataclass(frozen=True, slots=True)
class Insider:
    owner_cik: int
    name: str | None


@dataclass(frozen=True, slots=True)
class Filing:
    accession_number: str
    company_cik: int
    form_type: str
    filing_date: date
    period_of_report: date | None
    acceptance_dt: datetime
    file_number: str


@dataclass(frozen=True, slots=True)
class InsiderLink:
    """One insider on one Form 3, 4 or 5. Names live on Insider and Company only."""

    accession_number: str
    owner_cik: int
    issuer_cik: int
    relationship: str | None
    is_officer: bool
    is_director: bool
    is_ten_pct_owner: bool
    is_other: bool
    officer_title: str | None
    filing_date: date
    period_of_report: date
    doc_type: str


@dataclass(frozen=True, slots=True)
class Subsidiary:
    subsidiary_id: int  # line number in the source file, which has no key of its own
    accession_number: str
    parent_cik: int
    subsidiary_name: str
    jurisdiction: str | None  # unreliable: sometimes holds a company name


@dataclass(frozen=True, slots=True)
class Chunk:
    """A piece of one 10-K section. The text starts with a line that says where it is from."""

    chunk_id: str  # accession number, item code and position in the section
    accession_number: str
    company_cik: int
    item_code: str
    item_title: str
    position: int
    text: str


@dataclass(frozen=True, slots=True)
class Facts:
    companies: list[Company]
    insiders: list[Insider]
    filings: list[Filing]
    insider_links: list[InsiderLink]
    subsidiaries: list[Subsidiary]
    chunks: list[Chunk]


def normalise(staging: Path, split: Split) -> Facts:
    company_rows = _read(staging / "companies.jsonl")
    filing_rows = _read(staging / "filings.jsonl")
    link_rows = _read(staging / "owner_edges.jsonl")
    subsidiary_rows = _read(staging / "subsidiaries.jsonl")
    section_rows = _read(staging / "sections.jsonl")
    _check_same_companies(company_rows, filing_rows)
    companies = _companies(company_rows, link_rows)
    filings = sorted((_filing(r) for r in filing_rows), key=lambda f: f.accession_number)

    return Facts(
        companies=companies,
        insiders=[
            Insider(owner_cik, name)
            for owner_cik, name in sorted(
                _latest_names(link_rows, "owner_cik", "owner_name").items()
            )
        ],
        filings=filings,
        insider_links=sorted(
            (_insider_link(r) for r in link_rows),
            key=lambda x: (x.accession_number, x.owner_cik, x.issuer_cik),
        ),
        subsidiaries=[
            Subsidiary(
                subsidiary_id=line,
                accession_number=r["accession_number"],
                parent_cik=r["parent_cik"],
                subsidiary_name=r["subsidiary_name"],
                jurisdiction=r["jurisdiction"],
            )
            for line, r in enumerate(subsidiary_rows, start=1)
        ],
        chunks=_chunks(section_rows, companies, filings, split),
    )


def _read(path: Path) -> list[Row]:
    with path.open(encoding="utf-8") as lines:
        return [json.loads(line) for line in lines]


def _check_same_companies(company_rows: list[Row], filing_rows: list[Row]) -> None:
    """Insider links can also create a company, which would hide a missing row."""
    differ = {r["cik"] for r in company_rows} ^ {r["company_cik"] for r in filing_rows}
    if differ:
        raise ValueError(
            "companies.jsonl and filings.jsonl must cover the same companies. "
            f"{len(differ)} differ, for example cik {min(differ)}."
        )


def _latest_names(link_rows: Iterable[Row], id_key: str, name_key: str) -> dict[int, str | None]:
    """The latest non-blank name for each ID, or None if every row is blank."""
    names: dict[int, str | None] = {}
    for row in sorted(link_rows, key=lambda r: (r["filing_date"], r["accession_number"])):
        name = row[name_key].strip() or None
        names[row[id_key]] = name or names.get(row[id_key])
    return names


def _companies(company_rows: list[Row], link_rows: list[Row]) -> list[Company]:
    listed = {
        r["cik"]: Company(
            cik=r["cik"],
            name=r["name"],
            sic=r["sic"],
            sic_description=r["sic_description"],
            fiscal_year_end=r["fiscal_year_end"],
            assistant_director=r["assistant_director"],
        )
        for r in company_rows
    }
    # Many companies appear only as the subject of insider forms.
    from_links = {
        cik: Company(cik, name, None, None, None, None)
        for cik, name in _latest_names(link_rows, "issuer_cik", "issuer_name").items()
    }
    return [company for _, company in sorted((from_links | listed).items())]


def _filing(r: Row) -> Filing:
    period = r["period_of_report"]
    return Filing(
        accession_number=r["accession_number"],
        company_cik=r["company_cik"],
        form_type=r["form_type"],
        filing_date=date.fromisoformat(r["filing_date"]),
        period_of_report=date.fromisoformat(period) if period else None,
        acceptance_dt=datetime.fromisoformat(r["acceptance_dt"]),
        file_number=r["file_number"],
    )


def _roles(relationship: str | None) -> set[str]:
    """The roles in the text. The source joins some without a comma, such as "DirectorOther",
    and its own yes/no fields are wrong on those rows.
    """
    text = relationship or ""
    if ROLE.sub("", text):
        raise ValueError(f"owner_edges.jsonl has an unknown relationship: {text!r}")
    return set(ROLE.findall(text))


def _insider_link(r: Row) -> InsiderLink:
    roles = _roles(r["relationship"])
    return InsiderLink(
        accession_number=r["accession_number"],
        owner_cik=r["owner_cik"],
        issuer_cik=r["issuer_cik"],
        relationship=r["relationship"],
        is_officer="Officer" in roles,
        is_director="Director" in roles,
        is_ten_pct_owner="TenPercentOwner" in roles,
        is_other="Other" in roles,
        officer_title=r["officer_title"],
        filing_date=date.fromisoformat(r["filing_date"]),
        period_of_report=date.fromisoformat(r["period_of_report"]),
        doc_type=r["doc_type"],
    )


def _chunks(
    section_rows: list[Row], companies: list[Company], filings: list[Filing], split: Split
) -> list[Chunk]:
    names = {c.cik: c.name for c in companies}
    by_accession = {f.accession_number: f for f in filings}
    chunks = []
    for r in sorted(section_rows, key=lambda r: (r["accession_number"], r["item_code"])):
        filing = by_accession[r["accession_number"]]
        # Without this line, a chunk on its own does not say which company it is about.
        header = (
            f"{names[r['company_cik']]} | {filing.form_type} filed {filing.filing_date} | "
            f"Item {r['item_code']} {r['item_title']}"
        )
        for position, text in enumerate(split(header, r["section_text"]), start=1):
            chunks.append(
                Chunk(
                    chunk_id=f"{r['accession_number']}:{r['item_code']}:{position:04}",
                    accession_number=r["accession_number"],
                    company_cik=r["company_cik"],
                    item_code=r["item_code"],
                    item_title=r["item_title"],
                    position=position,
                    text=text,
                )
            )
    return chunks
