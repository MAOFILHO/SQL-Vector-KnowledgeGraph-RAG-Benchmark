"""`make score`: the results table of the test run, from saved answers. No LLM and no database.

    uv run python -m src.score                the real test run
    uv run python -m src.score --rehearsal    the pretend one of `make rehearsal`
"""

import argparse
import json
import sys

from src.attempts import Attempts
from src.config import ROOT, Config, load_config
from src.gold.network import Network
from src.gold.records import Records
from src.held_out import REAL, REHEARSAL, Files, HeldOut, NotReady, read_questions
from src.load.chunks import Splitter
from src.load.dataset import DatasetError, ensure_dataset
from src.load.normalise import Facts, normalise
from src.score.correct import Scorer
from src.score.judge import Item, Verdicts, evidence_texts, items_to_judge
from src.score.results import Judged, show_results
from src.score.second_check import SecondCheck, agreement

PRETEND = "PRETEND ANSWERS, PRETEND JUDGE AND PRETEND COSTS. They say NOTHING about the arms.\n"
BUILD_EFFORT = ROOT / "results/build_effort.json"


def judged_items(config: Config, files: Files, held: HeldOut, facts: Facts) -> list[Item]:
    """Every saved answer to a meaning question. All of them must be there."""
    saved = Attempts(files.attempts).all()
    items = items_to_judge(config, held.meaning, saved, [], evidence_texts(facts))
    plan = config.spending.plan
    if len(items) != (wanted := len(held.meaning) * plan.arms * plan.test_runs):
        raise NotReady(f"The test run must finish first: {len(items)} of {wanted} meaning answers are saved.")
    return items


def score(config: Config, files: Files, held: HeldOut, facts: Facts) -> None:
    if not files.attempts.exists():
        raise NotReady(f"There is no test run yet: {files.attempts}")
    main, extra = Attempts(files.attempts).all(), Attempts(files.without_templates).all()
    check = SecondCheck(files.second_check)
    meaning: Judged | str = "the owner must score 15 answers first, with `make second-check`."
    if check.finished:
        items, verdicts = judged_items(config, files, held, facts), Verdicts(files.verdicts)
        by_attempt = {
            (item.question_id, item.arm, item.run): verdict
            for item in items
            if (verdict := verdicts.find(item))
        }
        meaning = Judged(by_attempt, agreement(check, items, verdicts))
    effort = json.loads(BUILD_EFFORT.read_text(encoding="utf-8"))
    scorer = Scorer(Network(Records(facts)))
    runs = config.spending.plan.test_runs
    show_results(held, runs, main, extra, scorer, effort, meaning)


def load_facts(config: Config) -> Facts:
    """In a fresh copy of the repo, this downloads the dataset first."""
    try:
        staging = ensure_dataset(config.dataset)
    except DatasetError as error:
        raise NotReady(str(error)) from error
    return normalise(staging, Splitter(config.dataset.model_path).split)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(prog="python -m src.score")
    parser.add_argument("--rehearsal", action="store_true", help="the pretend answers")
    rehearsal = parser.parse_args().rehearsal
    try:
        settings = load_config()
        if rehearsal:
            print(PRETEND)
        score(settings, REHEARSAL if rehearsal else REAL, read_questions(), load_facts(settings))
    except NotReady as error:
        sys.exit(str(error))
