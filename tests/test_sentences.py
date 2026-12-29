"""The plain sentence that the vector store holds for each structured row."""

from datetime import date, datetime

from src.load.normalise import Company, Facts, Filing, Insider, InsiderLink, Subsidiary
from src.load.sentences import sentences

FACTS = Facts(
    companies=[
        Company(1, "Alpha Inc", "2834", "PHARMACEUTICAL PREPARATIONS", "1231", "Office of Life Sciences"),
        Company(2, None, None, None, None, None),  # known only from insider forms
    ],
    insiders=[Insider(100, "Doe Jane"), Insider(200, None)],
    filings=[
        Filing(
            "f-1", 1, "10-K", date(2022, 1, 31), date(2021, 12, 31),
            datetime(2022, 1, 31, 17, 29, 22), "001-1", "https://example.test/i", "https://example.test/p",
        )
    ],
    insider_links=[
        InsiderLink(
            "a-1", 100, 1, "Director,Officer", True, True, False, False, "CFO",
            date(2022, 2, 1), date(2022, 1, 31), "4",
        ),
        InsiderLink(
            "a-2", 200, 2, "DirectorOther", False, False, False, False, None,
            date(2022, 2, 1), date(2022, 1, 31), "3/A",
        ),
    ],
    subsidiaries=[Subsidiary(7, "f-1", 1, "Alpha Sub LLC", None)],
    chunks=[],
)


def test_each_row_becomes_one_sentence_with_its_facts() -> None:
    assert {s.passage_id: s.text for s in sentences(FACTS)} == {
        "company:1": (
            "Alpha Inc (CIK 1) is a company in the industry PHARMACEUTICAL PREPARATIONS "
            "(SIC code 2834), with a fiscal year that ends on 12-31 (month-day), "
            "assigned to the SEC Office of Life Sciences."
        ),
        "filing:f-1": (
            "Alpha Inc (CIK 1) filed a Form 10-K on 2022-01-31 for the period 2021-12-31, "
            "accepted at 2022-01-31 17:29:22, with accession number f-1 and file number 001-1."
        ),
        "insider_link:a-1:100:1": (
            "Doe Jane (owner CIK 100) is a director and officer (CFO) of Alpha Inc (CIK 1), "
            "according to a Form 4 filed on 2022-02-01 for the period 2022-01-31 "
            "with accession number a-1."
        ),
        # The form's own wording is kept where the yes/no fields do not cover it.
        "insider_link:a-2:200:2": (
            "An insider without a name (owner CIK 200) is an insider "
            '(relationship given as "DirectorOther") of a company without a name (CIK 2), '
            "according to a Form 3/A filed on 2022-02-01 for the period 2022-01-31 "
            "with accession number a-2."
        ),
        "subsidiary:7": (
            "Alpha Sub LLC is a subsidiary of Alpha Inc (CIK 1), "
            "according to the filing with accession number f-1."
        ),
    }
