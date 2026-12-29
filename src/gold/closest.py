"""The second check of the no-answer questions: the passages that are closest in meaning.

`uv run python -m src.gold.closest <question ID> ...` prints the 10 closest passages of each
question, to be read by a person, and saves the 3 closest. After reading them, write
`closest_verdict` in the row of the question and run `make questions`.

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
    [question] = embed([row["text"].removeprefix(OPENING)])
    # The model gives vectors of length 1, so the product is the cosine similarity.
    likeness = embed([body(chunk) for chunk in places]) @ question
    order = np.argsort(-likeness, kind="stable")[:CLOSEST_READ]
    read = [places[i] for i in order]
    found: dict[str, Any] = {
        "closest_question": row["text"],
        "closest_searched": f"{len(places)} chunks: "
        + ("the company's own 10-K text" if own else "all 10-K text, as it has none of its own"),
        "closest_passages": [
            {"chunk_ids": [chunk.chunk_id], "passage": body(chunk)}
            for chunk in read[:CLOSEST_SAVED]
        ],
    }
    if any(row.get(key) != value for key, value in found.items()):
        row = {key: value for key, value in row.items() if key != "closest_verdict"}
    return row | found, read


def main(question_ids: Sequence[str]) -> None:
    dataset = load_config().dataset
    chunks = normalise(ensure_dataset(dataset), Splitter(dataset.model_path).split).chunks
    embed = Embedder(dataset.model_path)
    missing = set(question_ids)
    for split in SPLITS:
        path = ROOT / "questions" / f"{split}.jsonl"
        rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
        for i, row in enumerate(rows):
            if row["question_id"] not in missing or row["type"] != "no-answer":
                continue
            missing.remove(row["question_id"])
            rows[i], read = closest(row, chunks, embed)
            print(f"\n{row['question_id']}: {row['text']}")
            for place, chunk in enumerate(read, 1):
                print(f"\n{place}. [{chunk.chunk_id}]\n{chunk.text}")
        lines = "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows)
        path.write_text(lines, encoding="utf-8")
    if missing:
        raise ValueError(f"Not a no-answer question: {', '.join(sorted(missing))}")


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit("Give one or more question IDs, such as dev-no-answer-01.")
    try:
        main(sys.argv[1:])
    except (DatasetError, ValueError) as error:
        sys.exit(str(error))
