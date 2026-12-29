"""The rules for the questions (SPEC sections 3 and 5).

These tests write questions with another seed, or read the development questions. They never
open the test questions, because tests also run while the arms are tuned.
"""

import json
import re
from collections import Counter
from dataclasses import asdict
from pathlib import Path

import pytest

from src.config import ROOT
from src.gold.files import save_questions
from src.gold.names import FirmNames
from src.gold.network import Network
from src.gold.questions import (
    ANY_SHORTEST_PATH,
    NEVER_USE,
    SAME_NUMBER,
    GoldQuestion,
    write_questions,
)
from src.gold.records import Records, clear_names
from src.load.normalise import Facts

OTHER_SEED = 1
Split = tuple[list[GoldQuestion], list[GoldQuestion]]


@pytest.fixture(scope="module")
def records(facts: Facts) -> Records:
    return Records(facts)


@pytest.fixture(scope="module")
def split(records: Records) -> Split:
    return write_questions(records, OTHER_SEED)


@pytest.fixture(scope="module")
def questions(split: Split) -> list[GoldQuestion]:
    return split[0] + split[1]


def test_counts_per_type_and_board_hops(split: Split) -> None:
    development, test = (Counter((q.type, q.board_hops) for q in part) for part in split)
    hops = range(1, 5)
    assert development == {("lookup", None): 4, ("totals", None): 4} | {
        ("multi-hop", n): 1 for n in hops
    }
    assert test == {("lookup", None): 20, ("totals", None): 20} | {
        ("multi-hop", n): 10 for n in hops
    }


def test_no_question_is_asked_twice(questions: list[GoldQuestion]) -> None:
    assert len({q.text for q in questions}) == len({q.question_id for q in questions}) == 92


def test_the_same_seed_gives_the_same_questions(records: Records, split: Split) -> None:
    assert write_questions(records, OTHER_SEED) == split


def test_wording(questions: list[GoldQuestion]) -> None:
    banned = re.compile(
        r"\b(sql|postgres|neo4j|cypher|vector|graph|table|column|node|edge|database|auditor|"
        r"jurisdiction|url|board hops?)\b|\w_\w",
        re.I,
    )
    for q in questions:
        assert q.text.startswith("In this dataset, ")
        assert not banned.search(q.text), q.text
        # Stored forms: "SKYWORKS SOLUTIONS, INC." and "/DE/". Only a shared name keeps its own.
        if "an insider named" not in q.text:
            stored = r"[A-Z]{4,} [A-Z]{2,}|\b(Inc|INC|CORP|LLC|Ltd)\b|/"
            assert not re.search(stored, q.text.replace("8-K/A", "")), q.text


def test_no_company_or_person_is_in_two_questions(
    records: Records, questions: list[GoldQuestion]
) -> None:
    """Neither in the text nor in the answer. Also covers the examples in the spec."""
    everyday = FirmNames({cik: c.name for cik, c in records.companies.items()})
    by_name = {everyday.of(cik): cik for cik in records.companies}
    seen: Counter[int] = Counter()
    for q in questions:
        used = set() if q.rule == SAME_NUMBER else {int(item) for item in q.gold}
        if asked := re.search(r"(?:director of|officer of|\" at) (.+)\?$", q.text):
            used.add(by_name[asked[1]])
        seen.update(used)
    assert max(seen.values()) == 1
    assert not NEVER_USE & seen.keys()


def test_every_path_is_a_shortest_path(records: Records, questions: list[GoldQuestion]) -> None:
    network = Network(records)
    paths = [q for q in questions if q.rule == ANY_SHORTEST_PATH]
    assert len(paths) == 44
    for q in paths:
        start, end = int(q.gold[0]), int(q.gold[-1])
        assert network.board_hops(start, end) == q.board_hops
        assert network.is_shortest_path(q.gold, start, end)


def test_shared_names_ask_for_the_companies_of_every_insider_with_that_name(
    facts: Facts, questions: list[GoldQuestion]
) -> None:
    shared = [q for q in questions if "an insider named" in q.text]
    assert len(shared) == 5
    for q in shared:
        name = q.text.split('"')[1].lower()
        ciks = {i.owner_cik for i in facts.insiders if (i.name or "").lower() == name}
        assert len(ciks) > 1
        assert set(q.gold) == {str(x.issuer_cik) for x in facts.insider_links if x.owner_cik in ciks}


def test_a_clear_name_points_to_one_company_only() -> None:
    names = {1: "Ares Inc", 2: "ARES CAPITAL CORP", 3: "Blue Bird Corp", 4: "FNB CORP/PA/"}
    names |= {5: "Quotient Ltd", 6: "Quotient, Inc.", 7: "The Company"}
    assert clear_names({**names, 8: None}) == {2: "ARES CAPITAL CORP", 3: "Blue Bird Corp"}


def test_saving_keeps_the_questions_of_other_types(tmp_path: Path, split: Split) -> None:
    development, test = split
    other = {"question_id": "dev-meaning-01", "type": "meaning", "text": "Why?", "gold": ["é"]}
    (tmp_path / "dev.jsonl").write_text(json.dumps(other) + "\n", encoding="utf-8")
    for _ in range(2):
        save_questions(tmp_path, development, test)
    saved = [json.loads(line) for line in (tmp_path / "dev.jsonl").read_text("utf-8").splitlines()]
    assert len(saved) == len(development) + 1
    assert saved[-1] == other
    assert (tmp_path / "questions.csv").read_text("utf-8-sig").count("\n") == 1 + 92 + 1


def test_the_saved_development_questions_are_the_ones_the_code_writes(records: Records) -> None:
    lines = (ROOT / "questions/dev.jsonl").read_text("utf-8").splitlines()
    saved = {row["question_id"]: row for row in map(json.loads, lines)}
    for q in write_questions(records)[0]:
        assert saved[q.question_id] == asdict(q)
