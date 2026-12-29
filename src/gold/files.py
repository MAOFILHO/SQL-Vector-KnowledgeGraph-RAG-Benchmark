"""Save the questions: one file per split for the code, and one CSV for a person to read."""

import csv
import json
from collections.abc import Sequence
from dataclasses import asdict
from pathlib import Path
from typing import Any

from src.gold.questions import TYPES, GoldQuestion

COLUMNS = {
    "question_id": "question_id",
    "type": "type",
    "board_hops": "board_hops",
    "question": "text",
    "correct_answer": "gold_in_words",
    "correct_answer_ids": "gold",
    "how_it_is_checked": "rule",
}


def save_questions(
    folder: Path, development: Sequence[GoldQuestion], test: Sequence[GoldQuestion]
) -> None:
    """Questions of other types that are already in the files stay as they are."""
    folder.mkdir(parents=True, exist_ok=True)
    splits = {"dev": development, "test": test}
    rows = {
        split: [asdict(q) for q in questions] + _of_other_types(folder / f"{split}.jsonl")
        for split, questions in splits.items()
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
                table.writerow([split, *(_cell(row.get(key)) for key in COLUMNS.values())])


def _of_other_types(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    return [row for row in rows if row["type"] not in TYPES]


def _cell(value: Any) -> str:
    if isinstance(value, list):
        return " ".join(value)
    return "" if value is None else str(value)
