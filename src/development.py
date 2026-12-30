"""The 28 development questions, the only ones that tuning may use.

The test questions stay hidden until the prompts are frozen, so nothing here knows their file.
"""

import json

from src.attempts import Question
from src.config import ROOT

FILE = ROOT / "questions/dev.jsonl"


def development_questions() -> list[Question]:
    rows = map(json.loads, FILE.read_text(encoding="utf-8").splitlines())
    return [Question(row["question_id"], row["text"], row["gold"], row["type"]) for row in rows]
