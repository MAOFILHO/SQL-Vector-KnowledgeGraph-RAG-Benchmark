import json
from pathlib import Path
from typing import Any

import pytest

from src.load.normalise import Facts
from src.load.normalise import normalise as normalise_with

COMPANY = {
    "cik": 1,
    "name": "Alpha Inc",
    "sic": "2834",
    "sic_description": "PHARMACEUTICAL PREPARATIONS",
    "fiscal_year_end": "1231",
    "assistant_director": None,
}
FILING = {
    "accession_number": "f-1",
    "company_cik": 1,
    "form_type": "8-K",
    "filing_date": "2022-01-31",
    "period_of_report": None,
    "acceptance_dt": "2022-01-31 17:29:22",
    "file_number": "001-1",
    "index_url": "https://example.test/i",
    "primary_doc_url": "https://example.test/p",
}
SUBSIDIARY = {
    "accession_number": "f-1",
    "parent_cik": 1,
    "subsidiary_name": "Alpha Sub LLC",
    "name_normalized": "alpha sub",
    "jurisdiction": None,
}
SECTION = {
    "accession_number": "f-1",
    "company_cik": 1,
    "item_code": "1A",
    "item_title": "Risk Factors",
    "section_text": "Supply is short.|Prices rise.",
}


def split_at_bars(header: str, body: str) -> list[str]:
    return [f"{header}\n{part}" for part in body.split("|")]


def normalise(folder: Path) -> Facts:
    return normalise_with(folder, split_at_bars)


def link(accession: str, **changes: Any) -> dict[str, Any]:
    return {
        "accession_number": accession,
        "owner_cik": 100,
        "owner_name": "Doe Jane",
        "issuer_cik": 1,
        "issuer_name": "ALPHA INC /DE/",
        "relationship": "Director",
        "is_officer": False,
        "is_director": True,
        "is_ten_pct_owner": False,
        "is_other": False,
        "officer_title": None,
        "filing_date": "2022-02-01",
        "period_of_report": "2022-01-31",
        "doc_type": "4",
    } | changes


def staging(folder: Path, links: list[dict[str, Any]]) -> Path:
    files = {
        "companies": [COMPANY],
        "filings": [FILING],
        "owner_edges": links,
        "subsidiaries": [SUBSIDIARY],
        "sections": [SECTION],
    }
    for name, rows in files.items():
        text = "".join(json.dumps(row) + "\n" for row in rows)
        (folder / f"{name}.jsonl").write_text(text)
    return folder


def test_company_name_comes_from_companies_file_first(tmp_path: Path) -> None:
    facts = normalise(staging(tmp_path, [link("a")]))
    assert [(c.cik, c.name) for c in facts.companies] == [(1, "Alpha Inc")]


def test_other_companies_take_their_latest_non_blank_name(tmp_path: Path) -> None:
    links = [
        link("a", issuer_cik=2, issuer_name="New Name", filing_date="2022-03-01"),
        link("b", issuer_cik=2, issuer_name="Old Name", filing_date="2022-01-05"),
        link("c", issuer_cik=2, issuer_name="", filing_date="2022-03-30"),
    ]
    facts = normalise(staging(tmp_path, links))
    assert [(c.cik, c.name) for c in facts.companies] == [(1, "Alpha Inc"), (2, "New Name")]


def test_insiders_have_one_name_chosen_the_same_way(tmp_path: Path) -> None:
    links = [
        link("a", owner_name="Doe Jane Q", filing_date="2022-03-01"),
        link("b", owner_name="Doe Jane", filing_date="2022-01-05"),
    ]
    facts = normalise(staging(tmp_path, links))
    assert [(i.owner_cik, i.name) for i in facts.insiders] == [(100, "Doe Jane Q")]


def test_rows_with_blank_names_are_kept_without_a_name(tmp_path: Path) -> None:
    links = [link("a", owner_cik=200, owner_name="", issuer_cik=3, issuer_name=" ")]
    facts = normalise(staging(tmp_path, links))
    assert [(x.owner_cik, x.issuer_cik) for x in facts.insider_links] == [(200, 3)]
    assert [(i.owner_cik, i.name) for i in facts.insiders] == [(200, None)]
    assert (3, None) in [(c.cik, c.name) for c in facts.companies]


def test_result_does_not_depend_on_the_order_of_insider_rows(tmp_path: Path) -> None:
    # Same day, two names: the later accession number decides.
    links = [
        link("a", issuer_cik=2, issuer_name="First"),
        link("b", issuer_cik=2, issuer_name="Second"),
    ]
    forward = normalise(staging(tmp_path, links))
    backward = normalise(staging(tmp_path, links[::-1]))
    assert forward == backward
    assert forward.companies[1].name == "Second"


def test_missing_staging_file_is_named(tmp_path: Path) -> None:
    staging(tmp_path, [link("a")])
    (tmp_path / "filings.jsonl").unlink()
    with pytest.raises(FileNotFoundError, match="filings.jsonl"):
        normalise(tmp_path)


def test_filing_company_missing_from_companies_file_is_an_error(tmp_path: Path) -> None:
    # Company 1 also has insider links, which must not hide the missing row.
    staging(tmp_path, [link("a")])
    (tmp_path / "companies.jsonl").write_text("")
    with pytest.raises(ValueError, match=r"companies.jsonl.*\b1\b"):
        normalise(tmp_path)


def test_chunks_say_where_they_are_from(tmp_path: Path) -> None:
    facts = normalise(staging(tmp_path, [link("a")]))
    assert [(c.chunk_id, c.company_cik, c.text) for c in facts.chunks] == [
        ("f-1:1A:0001", 1, "Alpha Inc | 8-K filed 2022-01-31 | Item 1A Risk Factors\nSupply is short."),
        ("f-1:1A:0002", 1, "Alpha Inc | 8-K filed 2022-01-31 | Item 1A Risk Factors\nPrices rise."),
    ]


@pytest.mark.parametrize(
    ("relationship", "roles"),
    [
        ("Director", ["is_director"]),
        ("DirectorOther", ["is_director", "is_other"]),
        ("OfficerOther", ["is_officer", "is_other"]),
        ("TenPercentOwnerOther", ["is_ten_pct_owner", "is_other"]),
        (
            "Director,Officer,TenPercentOwnerOther",
            ["is_director", "is_officer", "is_ten_pct_owner", "is_other"],
        ),
        (None, []),
    ],
)
def test_roles_come_from_the_relationship_text(
    tmp_path: Path, relationship: str | None, roles: list[str]
) -> None:
    # The fields in the source say the opposite, so using them would fail.
    fields = ["is_director", "is_officer", "is_ten_pct_owner", "is_other"]
    source = {field: field not in roles for field in fields}
    facts = normalise(staging(tmp_path, [link("a", relationship=relationship, **source)]))
    [found] = facts.insider_links
    assert [field for field in fields if getattr(found, field)] == roles
    assert found.relationship == relationship


def test_unknown_role_is_an_error(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="DirectorTrustee"):
        normalise(staging(tmp_path, [link("a", relationship="DirectorTrustee")]))


def test_web_addresses_are_left_out(tmp_path: Path) -> None:
    facts = normalise(staging(tmp_path, [link("a")]))
    assert "https://" not in repr(facts)
