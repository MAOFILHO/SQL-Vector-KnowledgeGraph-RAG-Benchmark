"""Save the questions: one file per split for the code, and one CSV for a person to read.

The questions that are written by hand live in the split files only, so saving keeps them.
"""

import csv
import json
from collections.abc import Mapping, Sequence
from dataclasses import asdict
from pathlib import Path
from typing import Any

from src.gold.questions import TYPES, GoldQuestion
from src.gold.written import Row

COLUMNS = {
    "question_id": "question_id",
    "type": "type",
    "board_hops": "board_hops",
    "question": "text",
    "correct_answer": "gold_in_words",
    "correct_answer_ids": "gold",
    "how_it_is_checked": "rule",
    "owner_review": "owner_review",
    "evidence": "evidence",
    "words_searched": "keywords",
    "places_searched": "searched",
    "matches_found": "matches",
    "why_no_answer": "why_no_answer",
    "closest_passages_searched": "closest_searched",
    "closest_passages": "closest_passages",
    "closest_passages_verdict": "closest_verdict",
}
SPLITS = ("dev", "test")


def written_by_hand(folder: Path) -> dict[str, list[Row]]:
    """The saved questions of each split that `write_questions` does not write."""
    return {split: _of_other_types(folder / f"{split}.jsonl") for split in SPLITS}


def save_questions(
    folder: Path,
    development: Sequence[GoldQuestion],
    test: Sequence[GoldQuestion],
    by_hand: Mapping[str, Sequence[Row]],
) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    rows = {
        split: [*map(asdict, questions), *by_hand[split]]
        for split, questions in zip(SPLITS, (development, test), strict=True)
    }
    for split, found in rows.items():
        lines = "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in found)
        (folder / f"{split}.jsonl").write_text(lines, encoding="utf-8")
    # The mark at the start of the file makes Excel read it as UTF-8.
    with (folder / "questions.csv").open("w", encoding="utf-8-sig", newline="") as file:
        table = csv.writer(file, lineterminator="\n")
        table.writerow(["split", *COLUMNS])
        for split, found in rows.items():
            for row in found:
                table.writerow([split, *(_cell(row.get(key), key) for key in COLUMNS.values())])


def _of_other_types(path: Path) -> list[Row]:
    if not path.exists():
        return []
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    return [row for row in rows if row["type"] not in TYPES]


def _cell(value: Any, key: str) -> str:
    if isinstance(value, dict):
        return "\n".join(f"{place.replace('_', ' ')}: {count}" for place, count in value.items())
    if isinstance(value, list) and value and isinstance(value[0], dict):
        return "\n\n".join(map(_evidence_or_match, value))
    if isinstance(value, list):
        return ("; " if key == "keywords" else " ").join(value)
    return "" if value is None else str(value)


def _evidence_or_match(item: Row) -> str:
    if "passage" in item:
        return f"[{', '.join(item['chunk_ids'])}]\n{item['passage']}"
    return f"[{item['where']}] \"{item['found']}\" in: ... {item['text']} ..."
