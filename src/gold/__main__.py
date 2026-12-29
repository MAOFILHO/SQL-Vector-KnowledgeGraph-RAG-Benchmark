"""`make questions`: write the questions and their gold answers from the source files.

It prints counts only, because the test questions must stay hidden during tuning.
"""

import sys
from collections import Counter

from src.config import ROOT, load_config
from src.gold.files import save_questions
from src.gold.questions import write_questions
from src.gold.records import Records
from src.load.dataset import DatasetError, ensure_dataset
from src.load.normalise import normalise

FOLDER = ROOT / "questions"


def main() -> None:
    staging = ensure_dataset(load_config().dataset)
    # The 10-K text is not needed here, so it is not split into chunks.
    records = Records(normalise(staging, lambda header, text: []))
    development, test = write_questions(records)
    save_questions(FOLDER, development, test)
    print(f"{'':<12}{'development':>12}{'test':>6}")
    counts = Counter(q.type for q in development), Counter(q.type for q in test)
    for type_ in counts[1]:
        print(f"{type_:<12}{counts[0][type_]:>12}{counts[1][type_]:>6}")
    print(f"\nSaved in {FOLDER}. To review them, open questions.csv.")


if __name__ == "__main__":
    try:
        main()
    except (DatasetError, ValueError) as error:
        sys.exit(f"Could not write the questions. {error}")
