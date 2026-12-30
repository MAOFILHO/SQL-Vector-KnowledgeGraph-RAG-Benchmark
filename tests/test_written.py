"""The questions written by hand. Only the development questions are opened here."""

import json
from datetime import date
from typing import Any

import pytest

from src.config import ROOT
from src.gold.written import NO_ANSWER, TYPES, WAITING, Row, Sources, complete, problems
from src.load.normalise import Chunk, Company, Facts, Insider, InsiderLink, Subsidiary

HEADER = "ACME CORP | 10-K filed 2022-01-05 | Item 1 Business\n"


def chunk(chunk_id: str, cik: int, text: str) -> Chunk:
    return Chunk(chunk_id, "a", cik, "1", "Business", 1, HEADER + text)


@pytest.fixture(scope="module")
def acme() -> Sources:
    link = InsiderLink(
        "x", 9, 1, "Officer", True, False, False, False, "Chief Solar Officer",
        date(2022, 1, 5), date(2022, 1, 4), "4",
    )  # fmt: skip
    return Sources(
        Facts(
            companies=[
                Company(1, "ACME CORP", None, None, None, None),
                Company(2, "Bolt Inc", None, None, None, None),
            ],
            insiders=[Insider(9, "DOE JANE")],
            filings=[],
            insider_links=[link],
            subsidiaries=[Subsidiary(1, "a", 2, "Acme Solar LLC", None)],
            chunks=[
                chunk("a:1:0001", 1, "We shut the mill\nafter a flood ruined the main motor."),
                chunk("a:1:0002", 1, "Our roofs have solar panels."),
                chunk("b:1:0001", 2, "We buy solar panels from Acme."),
                chunk("b:1:0002", 2, "Our own solar farm is small."),
            ],
        )
    )


MEANING: Row = {
    "question_id": "dev-meaning-01",
    "type": "meaning",
    "text": "In this dataset, why did Acme stop work at its factory?",
    "gold_in_words": "Water damaged its engine.",
    "must_include": ["water damage"],
    "optional": ["that it was the engine"],
    "company": 1,
    "called": "Acme",
    "passages": ["We shut the mill after a flood ruined the main motor."],
}
ABSENT: Row = {
    "question_id": "dev-no-answer-01",
    "type": "no-answer",
    "text": "In this dataset, how many solar panels does Acme own?",
    "company": 1,
    "called": "Acme",
    "keywords": ["solar"],
    "why_no_answer": "No number is given.",
    "closest_question": "In this dataset, how many solar panels does Acme own?",
    "closest_passages": [
        {"chunk_ids": ["a:1:0002"], "passage": "Our roofs have solar panels."},
        {"chunk_ids": ["b:1:0001"], "passage": "We buy solar panels from Acme."},
        {"chunk_ids": ["b:1:0002"], "passage": "Our own solar farm is small."},
    ],
    "closest_verdict": "None gives a number.",
}


def test_a_passage_is_saved_as_it_stands_in_the_text_with_its_chunk(acme: Sources) -> None:
    done = complete(MEANING, acme)
    assert done["evidence"] == [
        {
            "chunk_ids": ["a:1:0001"],
            "passage": "We shut the mill\nafter a flood ruined the main motor.",
        }
    ]
    assert done["owner_review"] == WAITING


def test_a_passage_that_is_not_in_the_text_of_the_company_is_refused(acme: Sources) -> None:
    for passage in ("We shut the mill after a fire", "Our own solar farm is small."):
        with pytest.raises(ValueError, match="dev-meaning-01") as error:
            complete({**MEANING, "passages": [passage]}, acme)
        assert passage not in str(error.value)  # it could be a hidden test question


def test_every_keyword_match_is_listed_from_tables_and_text(acme: Sources) -> None:
    """Its own rows and text, and those of others that name it. Not the rest."""
    done = complete(ABSENT, acme)
    assert [match["where"] for match in done["matches"]] == [
        "insider_link:x:9:1",
        "subsidiary:1",
        "a:1:0002",
        "b:1:0001",
    ]
    assert done["searched"] == {"table_rows": 2, "own_chunks": 2, "other_chunks_naming_it": 1}
    assert done["gold"] == []
    assert done["rule"] == NO_ANSWER


def test_an_insider_is_searched_by_id_and_by_name(acme: Sources) -> None:
    row = {**ABSENT, "called": "Jane Doe", "insider": 9, "keywords": ["chief"]}
    del row["company"]
    done = complete(row, acme)
    assert [match["where"] for match in done["matches"]] == ["insider_link:x:9:1"]
    assert done["searched"]["own_chunks"] == 0


def test_completing_twice_changes_nothing(acme: Sources) -> None:
    for row in (MEANING, ABSENT):
        done = complete(row, acme)
        approved = {**done, "owner_review": "approved"}
        assert complete(done, acme) == done
        assert complete(approved, acme) == approved


def test_other_types_stay_as_they_are(acme: Sources) -> None:
    row = {"question_id": "dev-lookup-01", "type": "lookup"}
    assert complete(row, acme) == row


@pytest.mark.parametrize(
    ("row", "change", "problem"),
    [
        (MEANING, {}, None),
        (ABSENT, {}, None),
        (MEANING, {"text": "Why did Acme stop work?"}, "In this dataset"),
        (MEANING, {"text": "In this dataset, who is the auditor of Acme?"}, "banned word"),
        (MEANING, {"text": "In this dataset, who are the auditors of Acme?"}, "banned word"),
        (MEANING, {"text": "In this dataset, which jurisdictions is Acme in?"}, "banned word"),
        (MEANING, {"text": "In this dataset, why did it stop work?"}, "name"),
        (MEANING, {"text": "In this dataset, did a flood ruined the main motor hurt Acme?"}, "cop"),
        (MEANING, {"gold_in_words": ""}, "answer"),
        (MEANING, {"passages": []}, "passage"),
        (MEANING, {"must_include": []}, "must include"),
        (MEANING, {"must_include": [" "]}, "must include"),
        (MEANING, {"optional": []}, None),
        (ABSENT, {"keywords": []}, "keyword"),
        (ABSENT, {"why_no_answer": ""}, "why"),
        (ABSENT, {"closest_verdict": ""}, "verdict"),
        (ABSENT, {"closest_passages": []}, "found again"),
        (ABSENT, {"text": "In this dataset, how many roofs does Acme own?"}, "found again"),
        (
            ABSENT,
            {"closest_passages": [{"chunk_ids": ["a:1:0002"], "passage": "No."}] * 3},
            "not in the 10-K text",
        ),
        (MEANING, {"company": 2}, "one record"),
    ],
)
def test_rules(acme: Sources, row: Row, change: dict[str, Any], problem: str | None) -> None:
    changed = {**row, **change}
    if change != {"company": 2}:
        changed = complete(changed, acme)
    found = problems({"dev": [changed]}, acme, counts={})
    if problem is None:
        assert found == []
    else:
        assert any(problem in line for line in found), found
        assert not any(changed["text"] in line for line in found)


def test_counts_and_repeated_companies_are_checked(acme: Sources) -> None:
    rows = {"dev": [complete(MEANING, acme)], "test": [complete(ABSENT, acme)]}
    found = problems(rows, acme)
    assert any("8 meaning questions" in line for line in found)
    assert any("asked about twice" in line for line in found)


def test_letter_case_does_not_matter(acme: Sources) -> None:
    assert len(complete({**ABSENT, "keywords": ["SOLAR"]}, acme)["matches"]) == 4


def test_the_saved_development_questions_follow_the_rules(facts: Facts) -> None:
    lines = (ROOT / "questions/dev.jsonl").read_text("utf-8").splitlines()
    rows = [row for row in map(json.loads, lines) if row["type"] in TYPES]
    sources = Sources(facts)
    assert [complete(row, sources) for row in rows] == rows
    counts = {("dev", "meaning"): 8, ("dev", "no-answer"): 4, ("dev", "text + links"): 4}
    assert problems({"dev": rows}, sources, counts) == []


# --- Text + links ---


def director(owner: int, company: int) -> InsiderLink:
    return InsiderLink(
        f"{owner}-{company}", owner, company, "Director", False, True, False, False, None,
        date(2022, 1, 5), date(2022, 1, 4), "4",
    )  # fmt: skip


@pytest.fixture(scope="module")
def chain() -> Sources:
    """Start - One - Two - Three - Four, each joined to the next by one director. All have text."""
    names = {1: "Start Inc", 2: "One Inc", 3: "Two Inc", 4: "Three Inc", 5: "Four Inc", 6: "No Text"}
    names[7] = "Alone Inc"  # without a director
    links = [director(10 + n, n) for n in range(1, 5)] + [director(10 + n, n + 1) for n in range(1, 5)]
    links += [director(11, 6)]
    texts = {
        1: ["Start sees floods in one big old barn."],
        2: ["Floods closed our\nplant.", "We sell cups.", "We sell mugs."],
        3: ["A flood of orders came.", "We sell pens.", "We sell ink."],
        4: ["Floods may hit us.", "We sell hats.", "We sell caps."],
        5: ["Floods hurt us."],
    }
    return Sources(
        Facts(
            companies=[Company(cik, name, None, None, None, None) for cik, name in names.items()],
            insiders=[Insider(10 + n, f"DOE {n}") for n in range(1, 5)],
            filings=[],
            insider_links=links,
            subsidiaries=[],
            chunks=[
                chunk(f"{cik}:{i}", cik, text)
                for cik, some in texts.items()
                for i, text in enumerate(some)
            ],
        )
    )


TOPIC = "say that high water could harm them"
LINKED: Row = {
    "question_id": "dev-text-links-01",
    "type": "text + links",
    "text": f"In this dataset, of the companies near Start, which ones {TOPIC}?",
    "company": 1,
    "called": "Start",
    "topic": TOPIC,
    "topic_words": ["flood"],
    "keywords": ["flood", "storm"],
    "candidates": [
        {"company": 2, "verdict": "yes", "passages": ["Floods closed our plant."]},
        {
            "company": 3,
            "verdict": "no",
            "why_no": "The flood is a flood of orders.",
            "closest_topic": TOPIC,
            "closest_passages": [
                {"chunk_ids": ["3:0"], "passage": "A flood of orders came."},
                {"chunk_ids": ["3:1"], "passage": "We sell pens."},
                {"chunk_ids": ["3:2"], "passage": "We sell ink."},
            ],
        },
        {"company": 4, "verdict": "yes", "passages": ["Floods may hit us."]},
    ],
}


def with_candidate(place: int, change: Row) -> Row:
    changed = [c | change if i == place else c for i, c in enumerate(LINKED["candidates"])]
    return {"candidates": changed}


def test_each_candidate_gets_its_passage_or_its_search(chain: Sources) -> None:
    done = complete(LINKED, chain)
    one, two, three = done["candidates"]
    assert [c["board_hops"] for c in done["candidates"]] == [1, 2, 3]
    assert one["evidence"] == [{"chunk_ids": ["2:0"], "passage": "Floods closed our\nplant."}]
    assert two["matches"] == [
        {"where": "3:0", "found": "flood", "text": "A flood of orders came."}
    ]
    assert two["searched"] == 3
    assert done["gold"] == ["2", "4"]
    assert done["gold_in_words"] == "One Inc (2); Three Inc (4)"
    assert done["topic_companies"] == 5  # each of the five is a candidate of some other company
    assert complete(done, chain) == done


@pytest.mark.parametrize(
    ("change", "problem"),
    [
        ({}, None),
        ({"candidates": LINKED["candidates"][:2]}, "not the companies"),
        (with_candidate(0, {"company": 5, "passages": ["Floods hurt us."]}), "not the companies"),
        (with_candidate(0, {"passages": []}), "candidate 1 needs"),
        (with_candidate(0, {"verdict": "maybe"}), "yes or no"),
        (with_candidate(1, {"why_no": ""}), "candidate 2 needs"),
        (with_candidate(1, {"closest_topic": "old"}), "found again"),
        (with_candidate(1, {"verdict": "yes", "passages": ["We sell ink."]}), "both"),
        ({"keywords": []}, "keyword"),
        ({"topic": "fear storms"}, "topic"),
        ({"topic_words": ["orders"]}, "of the possible companies"),
        ({"text": f"In this dataset, are cyber attacks near Start, or who {TOPIC}?"}, "cyber"),
        ({"text": f"In this dataset, a flood of orders came near Start, who {TOPIC}?"}, "cop"),
        ({"text": f"In this dataset, near Start or in one big old barn, who {TOPIC}?"}, "cop"),
        ({"company": 7, "called": "Alone"}, "not the companies"),
    ],
)
def test_text_and_links_rules(
    chain: Sources, monkeypatch: pytest.MonkeyPatch, change: Row, problem: str | None
) -> None:
    monkeypatch.setattr("src.gold.written.TOPIC_COMPANIES", range(4, 6))
    found = problems({"dev": [complete({**LINKED, **change}, chain)]}, chain, counts={})
    if problem is None:
        assert found == []
    else:
        assert any(problem in line for line in found), found
        assert not any(TOPIC in line for line in found)


def test_no_two_questions_share_a_candidate_group_or_topic(chain: Sources) -> None:
    done = complete(LINKED, chain)
    found = problems({"dev": [done], "test": [done | {"question_id": "x"}]}, chain, counts={})
    assert any("same candidate group" in line for line in found)
    assert any("same topic" in line for line in found)


def test_a_question_about_a_company_without_text_does_not_make_it_a_candidate(
    chain: Sources,
) -> None:
    complete({**ABSENT, "company": 6, "called": "No Text"}, chain)
    assert sorted(chain.candidates(1)) == [2, 3, 4]
    assert 6 not in chain.possible_candidates


def test_a_changed_verdict_leaves_nothing_of_the_old_one(chain: Sources) -> None:
    done = complete(LINKED, chain)
    one, two, three = done["candidates"]
    changed = [one | {"verdict": "no"}, two | {"verdict": "yes", "passages": ["We sell ink."]}, three]
    now_no, now_yes, _ = complete(done | {"candidates": changed}, chain)["candidates"]
    assert not {"passages", "evidence"} & {*now_no}
    assert not {"matches", "searched", "why_no", "closest_topic", "closest_passages"} & {*now_yes}
