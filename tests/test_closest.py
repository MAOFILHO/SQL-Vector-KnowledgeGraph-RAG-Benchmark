"""The search for the closest passages. Only the development questions are opened here."""

import json
from collections.abc import Sequence

import numpy as np

from src.config import ROOT, load_config
from src.gold.closest import closest, closest_to_topic
from src.gold.written import Row
from src.load.normalise import Chunk, Facts
from src.load.vector import Embedder, Vectors

WORDS = ("roof", "solar", "panel", "coffee")


def embed(texts: Sequence[str]) -> Vectors:
    """Stands in for the model: texts are close if they share these words."""
    counts = np.array([[word in text.lower() for word in WORDS] for text in texts], np.float32)
    return counts / np.maximum(np.linalg.norm(counts, axis=1, keepdims=True), 1)


def chunk(chunk_id: str, cik: int, text: str) -> Chunk:
    return Chunk(chunk_id, "a", cik, "1", "Business", 1, f"COFFEE CORP | 10-K\n{text}")


CHUNKS = [
    chunk("a1", 1, "We sell coffee."),
    chunk("a2", 1, "A roof with a solar panel."),
    chunk("a3", 1, "A roof."),
    chunk("a4", 1, "Nothing."),
    *(chunk(f"b{i}", 2, "Roof, solar, panel.") for i in range(12)),
]
ROW: Row = {"text": "In this dataset, how many a roof solar panel has Acme?", "company": 1}


def ids(row: Row) -> list[str]:
    return [passage["chunk_ids"][0] for passage in row["closest_passages"]]


def test_only_the_text_of_the_company_is_searched_when_it_has_any() -> None:
    row, read = closest(ROW, CHUNKS, embed)
    assert ids(row) == ["a2", "a3", "a1"]
    assert [c.chunk_id for c in read] == ["a2", "a3", "a1", "a4"]
    assert row["closest_passages"][0]["passage"] == "A roof with a solar panel."
    assert row["closest_searched"].startswith("4 chunks: the company's own")


def test_all_text_is_searched_for_a_company_without_text_and_for_a_person() -> None:
    for about in ({"company": 3}, {"insider": 9}):
        row, read = closest({"text": ROW["text"], **about}, CHUNKS, embed)
        assert len(read) == 10
        assert row["closest_searched"].startswith("16 chunks: all")


def test_a_verdict_is_removed_when_the_question_changes() -> None:
    judged = closest(ROW, CHUNKS, embed)[0] | {"closest_verdict": "None answers it."}
    assert closest(judged, CHUNKS, embed)[0] == judged
    changed = judged | {"text": "In this dataset, how many cups of coffee?"}
    assert "closest_verdict" not in closest(changed, CHUNKS, embed)[0]


def test_only_the_noes_of_a_topic_are_searched_each_in_its_own_text() -> None:
    row: Row = {
        "topic": "talk about a solar roof",
        "candidates": [
            {"company": 1, "verdict": "no", "why_no": "Old."},
            {"company": 2, "verdict": "yes", "passages": ["Roof, solar, panel."]},
        ],
    }
    found, read = closest_to_topic(row, CHUNKS, embed)
    no, yes = found["candidates"]
    assert ids(no)[:2] == ["a2", "a3"]
    assert no["closest_topic"] == row["topic"]
    assert "why_no" not in no  # it was not written about these passages
    assert yes == row["candidates"][1]
    assert [c.chunk_id for c in read[1]][:2] == ["a2", "a3"]
    judged = {**found, "candidates": [no | {"why_no": "Read."}, yes]}
    assert closest_to_topic(judged, CHUNKS, embed)[0] == judged


def test_the_saved_passages_are_what_the_real_model_finds(facts: Facts) -> None:
    """For the development questions about companies with text, which take a few seconds."""
    lines = (ROOT / "questions/dev.jsonl").read_text("utf-8").splitlines()
    rows = [row for row in map(json.loads, lines) if row["type"] == "no-answer"]
    model = Embedder(load_config().dataset.model_path)
    own = [r for r in rows if any(c.company_cik == r.get("company") for c in facts.chunks)]
    assert len(own) == 2
    for row in own:
        assert closest(row, facts.chunks, model)[0] == row


def test_the_saved_passages_of_a_topic_are_what_the_real_model_finds(facts: Facts) -> None:
    """For the development question with the fewest candidates."""
    lines = (ROOT / "questions/dev.jsonl").read_text("utf-8").splitlines()
    rows = [row for row in map(json.loads, lines) if row["type"] == "text + links"]
    row = min(rows, key=lambda row: len(row["candidates"]))
    model = Embedder(load_config().dataset.model_path)
    assert closest_to_topic(row, facts.chunks, model)[0] == row
