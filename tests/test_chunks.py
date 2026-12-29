"""How the 10-K text is split. The real sections are used, because their layout is messy."""

import json
from pathlib import Path

import pytest

from src.config import load_config
from src.load.chunks import Splitter
from src.load.normalise import Facts, normalise
from tests.model_limit import longest

DATASET = load_config().dataset


def without_spaces(text: str) -> str:
    return "".join(text.split())


def test_chunks_cover_all_text_of_every_section(facts: Facts) -> None:
    kept: dict[tuple[str, str], list[str]] = {}
    for chunk in facts.chunks:
        _, body = chunk.text.split("\n", 1)
        kept.setdefault((chunk.accession_number, chunk.item_code), []).append(body)
    with (DATASET.staging_path / "sections.jsonl").open(encoding="utf-8") as lines:
        sections = [json.loads(line) for line in lines]

    assert len(kept) == len(sections) == 409
    assert len({c.company_cik for c in facts.chunks}) == 115
    for s in sections:
        bodies = kept[s["accession_number"], s["item_code"]]
        assert without_spaces("".join(bodies)) == without_spaces(s["section_text"])


def test_no_chunk_is_longer_than_the_embedding_model_reads(facts: Facts) -> None:
    assert longest(DATASET.model_path, [c.text for c in facts.chunks]) <= 256


def test_chunk_ids_are_unique_and_stay_the_same(facts: Facts) -> None:
    ids = [c.chunk_id for c in facts.chunks]
    assert len(set(ids)) == len(ids)
    again = normalise(DATASET.staging_path, Splitter(DATASET.model_path).split)
    assert again.chunks == facts.chunks


@pytest.fixture(scope="module")
def splitter() -> Splitter:
    return Splitter(DATASET.model_path)


def test_every_chunk_starts_with_the_header(splitter: Splitter) -> None:
    chunks = splitter.split("Alpha Inc | Risk Factors", "Supply is short. " * 200)
    assert len(chunks) > 1
    assert all(c.startswith("Alpha Inc | Risk Factors\n") for c in chunks)


def test_chunks_end_at_the_end_of_a_sentence(splitter: Splitter) -> None:
    chunks = splitter.split("Alpha Inc", "Our supply of steel is short this year. " * 100)
    assert all(c.endswith("this year.") for c in chunks)


def test_text_without_sentences_is_cut_between_words(splitter: Splitter) -> None:
    chunks = splitter.split("Alpha Inc", "steel " * 1000)
    assert len(chunks) > 1
    assert all(set(c.split("\n", 1)[1].split()) == {"steel"} for c in chunks)
