"""`make second-check`: the owner scores 15 meaning answers alone, without help from any AI.

    uv run python -m src.second_check               the real one, after the test run and the judge
    uv run python -m src.second_check --practice    15 pretend answers of `make rehearsal`

It shows no arm and no verdict before all 15 are scored. You can stop at any time and go on later.
"""

import argparse
import sys

from src.config import load_config
from src.held_out import REAL, REHEARSAL, NotReady, read_questions
from src.score.__main__ import PRETEND, judged_items, load_facts
from src.score.judge import Verdicts
from src.score.second_check import (
    SIZE,
    SecondCheck,
    agreement,
    pick,
    score_by_hand,
    show_agreement,
    show_disagreements,
)

PRACTICE = REHEARSAL.folder / "second-check/practice.jsonl"


def main(practice: bool) -> None:
    if not sys.stdin.isatty():
        raise NotReady("Run this command yourself, in your own terminal. No AI may do it for you.")
    config, held = load_config(), read_questions()
    files = REHEARSAL if practice else REAL
    if practice:
        print(PRETEND)
    if not files.attempts.exists():
        raise NotReady(f"The {'rehearsal' if practice else 'test run'} must finish first.")
    print("Loading. This takes a moment.")
    items = judged_items(config, files, held, load_facts(config))
    verdicts = Verdicts(files.verdicts)
    check = SecondCheck(PRACTICE if practice else files.second_check)
    if not check.picked:
        check.start(pick(items, verdicts))
    if not check.finished:
        print(
            f"\nYou score {SIZE} answers, without help from any AI. The arm and the judge's score "
            "stay hidden\nuntil the end. Every score is saved at once."
        )
    if not score_by_hand(check, items, held.meaning, input):
        print(f"\nStopped. {len(check.scores)} of {SIZE} are scored. Run the same command to go on.")
        return
    print()
    found = agreement(check, items, verdicts)
    show_agreement(found)
    show_disagreements(found)
    print(f"\nFinished. `make score{'-rehearsal' if practice else ''}` shows the meaning results.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(prog="python -m src.second_check")
    parser.add_argument("--practice", action="store_true", help="with the pretend answers")
    try:
        main(parser.parse_args().practice)
    except NotReady as error:
        sys.exit(str(error))
    except (KeyboardInterrupt, EOFError):
        sys.exit("\nStopped. The scores so far are saved. Run the same command to go on.")
