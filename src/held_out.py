"""The 140 test questions, and where everything about them is saved.

Only code reads them. No command prints a test question or a right answer, except the second check
of the judge, which shows the owner the questions that it needs. `src.tune` and `src.judge` must
never open the file: tests watch that.
"""

import json
from dataclasses import dataclass
from pathlib import Path

from src.attempts import Question
from src.config import ROOT
from src.score.correct import MEANING, MULTI_HOP
from src.score.judge import MeaningQuestion

FILE = ROOT / "questions/test.jsonl"


class NotReady(Exception):
    """The message says what must happen first."""


@dataclass(frozen=True)
class HeldOut:
    questions: list[Question]
    meaning: list[MeaningQuestion]
    hops: dict[str, int]  # board hops of each multi-hop question
    proof: dict[str, list[str]]  # chunks that prove a meaning answer. For the rehearsal only


def read_questions(path: Path = FILE) -> HeldOut:
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    meaning = [row for row in rows if row["type"] == MEANING]
    return HeldOut(
        [Question(r["question_id"], r["text"], r["gold"], r["type"]) for r in rows],
        [MeaningQuestion.from_row(row) for row in meaning],
        {r["question_id"]: r["board_hops"] for r in rows if r["type"] == MULTI_HOP},
        {r["question_id"]: [e["chunk_ids"][0] for e in r["evidence"]] for r in meaning},
    )


@dataclass(frozen=True)
class Files:
    folder: Path

    @property
    def spending(self) -> Path:
        return self.folder / "spending.jsonl"

    @property
    def attempts(self) -> Path:
        return self.folder / "attempts/test-run.jsonl"

    @property
    def without_templates(self) -> Path:
        return self.folder / "attempts/test-run-no-templates.jsonl"

    @property
    def verdicts(self) -> Path:
        return self.folder / "verdicts/test-run.jsonl"

    @property
    def second_check(self) -> Path:
        return self.folder / "second-check/test-run.jsonl"


REAL = Files(ROOT / "results")
# Outside results/, because the spending check adds up every saved answer in there. Not in git.
REHEARSAL = Files(ROOT / "rehearsal")
