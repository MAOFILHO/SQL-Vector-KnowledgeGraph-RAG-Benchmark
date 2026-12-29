"""`make questions`: write the questions and their gold answers from the source files.

It also checks the questions that are written by hand, and adds their evidence.

It prints counts only, because the test questions must stay hidden during tuning.
"""

import sys
from collections import Counter

from src.config import ROOT, load_config
from src.gold.files import save_questions, written_by_hand
from src.gold.questions import write_questions
from src.gold.records import Records
from src.gold.written import Sources, complete, problems
from src.load.chunks import Splitter
from src.load.dataset import DatasetError, ensure_dataset
from src.load.normalise import normalise

FOLDER = ROOT / "questions"


def main() -> None:
    dataset = load_config().dataset
    staging = ensure_dataset(dataset)
    facts = normalise(staging, Splitter(dataset.model_path).split)
    development, test = write_questions(Records(facts))
    sources = Sources(facts)
    by_hand = {
        split: [complete(row, sources) for row in rows]
        for split, rows in written_by_hand(FOLDER).items()
    }
    if found := problems(by_hand, sources):
        raise ValueError("Nothing was saved.\n" + "\n".join(found))
    save_questions(FOLDER, development, test, by_hand)
    print(f"{'':<12}{'development':>12}{'test':>6}")
    counts = [
        Counter([q.type for q in questions] + [row["type"] for row in by_hand[split]])
        for split, questions in (("dev", development), ("test", test))
    ]
    for type_ in counts[1]:
        print(f"{type_:<12}{counts[0][type_]:>12}{counts[1][type_]:>6}")
    print(f"\nSaved in {FOLDER}. To review them, open questions.csv.")


if __name__ == "__main__":
    try:
        main()
    except (DatasetError, ValueError) as error:
        sys.exit(f"Could not write the questions. {error}")
