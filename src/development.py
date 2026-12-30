"""The 28 development questions, the only ones that tuning may use.

The test questions stay hidden until the prompts are frozen, so nothing here knows their file.
"""

import json
from typing import Any

from src.attempts import Question
from src.config import ROOT
from src.score.correct import MEANING
from src.score.judge import MeaningQuestion

FILE = ROOT / "questions/dev.jsonl"


def development_questions() -> list[Question]:
    return [Question(r["question_id"], r["text"], r["gold"], r["type"]) for r in _rows()]


def meaning_questions() -> list[MeaningQuestion]:
    """The ones that the LLM judge scores, with what it needs for that."""
    return [MeaningQuestion.from_row(row) for row in _rows() if row["type"] == MEANING]


def proving_chunks() -> dict[str, list[str]]:
    """The chunks that hold the passages of each meaning question. For the pretend run only."""
    return {
        row["question_id"]: [evidence["chunk_ids"][0] for evidence in row["evidence"]]
        for row in _rows()
        if row["type"] == MEANING
    }


def _rows() -> list[dict[str, Any]]:
    return [json.loads(line) for line in FILE.read_text(encoding="utf-8").splitlines()]
