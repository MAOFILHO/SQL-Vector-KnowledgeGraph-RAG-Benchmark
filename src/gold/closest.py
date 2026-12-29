"""The passages that are closest in meaning, for the no-answer and the text + links questions.

`uv run python -m src.gold.closest <question ID> ...` prints the 10 closest passages of each
question, to be read by a person, and saves the 3 closest. After reading them, write
`closest_verdict` in the row of the question and run `make questions`. For a text + links question
it does this for each candidate with the verdict no, and the field to write is `why_no`.

It works in memory from the source files. It uses no database and no arm.
"""

import json
import sys
from collections.abc import Sequence
from typing import Any

import numpy as np

from src.config import ROOT, load_config
from src.gold.files import SPLITS
from src.gold.written import CLOSEST_SAVED, OPENING, Row, body
from src.load.chunks import Splitter
from src.load.dataset import DatasetError, ensure_dataset
from src.load.normalise import Chunk, normalise
from src.load.vector import Embed, Embedder

CLOSEST_READ = 10


def closest(row: Row, chunks: Sequence[Chunk], embed: Embed) -> tuple[Row, list[Chunk]]:
    """The question with its closest passages saved, and all the passages to read.

    Searches the text of the company, or all text if it has none. A verdict on other passages, or
    on an earlier wording of the question, is removed.
    """
    own = [chunk for chunk in chunks if chunk.company_cik == row.get("company")]
    places = own or list(chunks)
    read = _nearest(row["text"].removeprefix(OPENING), places, embed)
    found: dict[str, Any] = {
        "closest_question": row["text"],
        "closest_searched": f"{len(places)} chunks: "
        + ("the company's own 10-K text" if own else "all 10-K text, as it has none of its own"),
        "closest_passages": _saved(read),
    }
    return _with(row, found, "closest_verdict"), read


def closest_to_topic(
    row: Row, chunks: Sequence[Chunk], embed: Embed
) -> tuple[Row, dict[int, list[Chunk]]]:
    """The question with the closest passages of each no, and the passages to read by company."""
    candidates, read = [], {}
    for candidate in row["candidates"]:
        if candidate["verdict"] == "no":
            cik = candidate["company"]
            own = [chunk for chunk in chunks if chunk.company_cik == cik]
            read[cik] = _nearest(row["topic"], own, embed)
            found = {"closest_topic": row["topic"], "closest_passages": _saved(read[cik])}
            candidate = _with(candidate, found, "why_no")
        candidates.append(candidate)
    return row | {"candidates": candidates}, read


def _nearest(text: str, places: Sequence[Chunk], embed: Embed) -> list[Chunk]:
    [wanted] = embed([text])
    # The model gives vectors of length 1, so the product is the cosine similarity.
    likeness = embed([body(chunk) for chunk in places]) @ wanted
    return [places[i] for i in np.argsort(-likeness, kind="stable")[:CLOSEST_READ]]


def _saved(read: Sequence[Chunk]) -> list[Row]:
    return [{"chunk_ids": [c.chunk_id], "passage": body(c)} for c in read[:CLOSEST_SAVED]]


def _with(row: Row, found: Row, verdict: str) -> Row:
    """A verdict that was written about other passages is removed."""
    if any(row.get(key) != value for key, value in found.items()):
        row = {key: value for key, value in row.items() if key != verdict}
    return row | found


def main(question_ids: Sequence[str]) -> None:
    dataset = load_config().dataset
    chunks = normalise(ensure_dataset(dataset), Splitter(dataset.model_path).split).chunks
    embed = Embedder(dataset.model_path)
    missing = set(question_ids)
    for split in SPLITS:
        path = ROOT / "questions" / f"{split}.jsonl"
        rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
        for i, row in enumerate(rows):
            if row["question_id"] not in missing or row["type"] not in ("no-answer", "text + links"):
                continue
            missing.remove(row["question_id"])
            print(f"\n{row['question_id']}: {row['text']}")
            if row["type"] == "no-answer":
                rows[i], read = closest(row, chunks, embed)
                to_read = [read]
            else:
                rows[i], by_company = closest_to_topic(row, chunks, embed)
                to_read = list(by_company.values())
            for passages in to_read:
                print(f"\n--- {passages[0].text.splitlines()[0]}")
                for place, chunk in enumerate(passages, 1):
                    print(f"\n{place}. [{chunk.chunk_id}]\n{chunk.text}")
        lines = "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows)
        path.write_text(lines, encoding="utf-8")
    if missing:
        raise ValueError(f"Not a no-answer or text + links question: {', '.join(sorted(missing))}")


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit("Give one or more question IDs, such as dev-no-answer-01.")
    try:
        main(sys.argv[1:])
    except (DatasetError, ValueError) as error:
        sys.exit(str(error))
