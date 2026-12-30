"""`make judge`: an LLM judge scores the answers to the development meaning questions, in batches.

Without a flag it is free: both the answers and the judge are pretend ones. For real answers:

    uv run python -m src.judge --sheet --round 1              write the sheet for the 30 scores
    uv run python -m src.judge --paid --round 1 --calls 10    a first batch of 10: ask the owner first
    uv run python -m src.judge --paid --round 1               the rest
    uv run python -m src.judge --check --round 1              compare the judge with the sheet

`--round` names the tuning round whose answers are judged. Without it, `--sheet` and `--check` use
the pretend answers. `--paid` and `--check` refuse to start before the owner has confirmed the whole
sheet, so that no score of the judge can be seen before that.
"""

import argparse
import json
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import anthropic

from src.arms.arm import Answer, Tokens
from src.arms.llm import BatchResult, Reply, Request, SentBatch
from src.attempts import Attempt, Attempts
from src.config import ROOT, Config, load_config
from src.development import development_questions, meaning_questions, proving_chunks
from src.estimate import show
from src.gold.network import Network
from src.gold.records import Records
from src.load.chunks import Splitter
from src.load.normalise import Facts, normalise
from src.lock import AlreadyRunning, run_alone
from src.paid import ClaudeBatches, MissingKey, read_key
from src.score.correct import Scorer
from src.score.development import show_scores
from src.score.judge import Item, Judge, Verdicts, evidence_texts, items_to_judge
from src.score.judge_check import (
    CheckNotReady,
    check_judge,
    on_sheet_first,
    read_sheet,
    read_written,
    show_check,
    write_sheet,
)
from src.spending import SAVED as SPENDING
from src.spending import PaidCallsStopped, Spending

RESULTS = ROOT / "results"
PRETEND_ARMS = ("sql", "vector", "kg", "router")
PRETEND_WRITTEN = "A pretend wrong answer, written to check the judge."
INCOMPLETE = "The filing gives a reason, but I am not sure which one."


@dataclass(frozen=True)
class Files:
    attempts: Path
    verdicts: Path
    sheet: Path
    written: Path  # wrong answers, written to check the judge


def files(round_: int | None, folder: Path = RESULTS) -> Files:
    name = "judge-fake" if round_ is None else f"tuning-round-{round_}"
    return Files(
        folder / f"attempts/{name}.jsonl",
        folder / f"verdicts/{name}.jsonl",
        folder / f"judge-check/{name}.csv",
        folder / f"judge-check/{name}-written.jsonl",
    )


def save_pretend_answers(path: Path) -> None:
    """In turn: right with proof, right without proof, incomplete, and abstained."""
    saved, proof = Attempts(path), proving_chunks()
    for number, question in enumerate(meaning_questions()):
        for position, arm in enumerate(PRETEND_ARMS):
            if saved.find(question.question_id, arm, 1):
                continue
            turn = (number + position) % 4
            answer = Answer(
                answer=[[question.gold_in_words], [question.gold_in_words], [INCOMPLETE], []][turn],
                evidence_ids=proof[question.question_id] if turn == 0 else [],
                abstained=turn == 3,
                tokens=Tokens(0, 0),
                db_ms=0,
                total_ms=0,
                model="pretend",
                reply_cut_off=False,
                calls=[],
            )
            saved.save(Attempt(question.question_id, arm, 1, None, answer))


def save_pretend_written(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = [
        json.dumps({"question_id": question.question_id, "answer": PRETEND_WRITTEN})
        for question in meaning_questions()
    ]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


class PretendBatches:
    """Accepts the right answer word for word. It also accepts one incomplete answer by mistake,
    so that the check of the judge has something to find."""

    def __init__(self) -> None:
        self._sent: dict[str, dict[str, Request]] = {}
        self._mistake_made = False

    def send(self, requests: dict[str, Request]) -> str:
        # Unlike the real service, it forgets its batches when the program ends.
        batch_id = f"pretend-{datetime.now().isoformat()}"
        self._sent[batch_id] = requests
        return batch_id

    def ended(self, batch_id: str) -> bool:
        return True

    def results(self, batch_id: str) -> list[BatchResult]:
        return [BatchResult(id_, self._reply(r)) for id_, r in self._sent.get(batch_id, {}).items()]

    def sent_since(self, time: datetime) -> list[SentBatch]:
        return []

    def _reply(self, request: Request) -> Reply:
        message = request.messages[0]["content"]
        answer = _part(message, "answer_to_check")
        correct = answer == _part(message, "right_answer")
        if answer == INCOMPLETE and not self._mistake_made:
            self._mistake_made = correct = True
        supported = correct and _part(message, "cited_evidence") != "(none)"
        text = (
            f'{{"reason": "A pretend reason.", "correct": {str(correct).lower()}, '
            f'"supported": {str(supported).lower()}}}'
        )
        return Reply([{"type": "text", "text": text}], 0, 0, "pretend", "end_turn")


def _part(message: str, name: str) -> str:
    return message.partition(f"<{name}>\n")[2].partition(f"\n</{name}>")[0]


def load_items(config: Config, paths: Files, facts: Facts) -> list[Item]:
    questions = meaning_questions()
    attempts, written = Attempts(paths.attempts).all(), read_written(paths.written, questions)
    items = items_to_judge(config, questions, attempts, written, evidence_texts(facts))
    wanted = len(questions) * config.spending.plan.arms
    if (found := sum(not item.written_to_check for item in items)) != wanted:
        raise CheckNotReady(
            f"The arms must answer all meaning questions first. {found} of {wanted} answers are in "
            f"{paths.attempts}"
        )
    return items


def pretend(config: Config, paths: Files, facts: Facts) -> None:
    save_pretend_answers(paths.attempts)
    save_pretend_written(paths.written)
    items, verdicts = load_items(config, paths, facts), Verdicts(paths.verdicts)
    before = len(items) - len(verdicts.missing(items))
    Judge(config, PretendBatches(), verdicts, None).run(items)
    print("This is all that the judge gets about one answer, after its fixed instructions:\n")
    print(items[0].request.messages[0]["content"])
    if verdict := verdicts.find(items[0]):
        print(f"\nIts verdict: correct {verdict.correct}, with proof {verdict.supported}")
    print(f"\nJudged now: {len(items) - before}. Judged before, so not sent again: {before}.")
    print(f"The verdicts are in {paths.verdicts}")
    if not paths.sheet.exists():
        write_sheet(paths.sheet, meaning_questions(), items)
    print(f"The sheet to score is {paths.sheet}")


def pay(config: Config, paths: Files, facts: Facts, given: argparse.Namespace) -> None:
    scores = read_sheet(paths.sheet)  # first: the sheet is complete before the judge starts
    items = on_sheet_first(load_items(config, paths, facts), scores)
    verdicts = Verdicts(paths.verdicts)
    spending = Spending(SPENDING, config.spending)
    judge = Judge(config, ClaudeBatches(read_key()), verdicts, spending)
    try:
        judge.run(items, given.calls, given.send_again)
    finally:
        print(f"\n{judge.report()} Still to judge: {len(verdicts.missing(items))}.\n")
        show(config, spending)


def check(config: Config, paths: Files, facts: Facts) -> None:
    scores = read_sheet(paths.sheet)  # first, so that nothing is shown before it is complete
    items, verdicts = load_items(config, paths, facts), Verdicts(paths.verdicts)
    show_check(check_judge(scores, items, verdicts))
    found = {
        (item.question_id, item.arm, item.run): verdict
        for item in items
        if not item.written_to_check and (verdict := verdicts.find(item))
    }
    print()
    scorer = Scorer(Network(Records(facts)))
    show_scores(development_questions(), Attempts(paths.attempts).all(), scorer, found)


def _from_one(text: str) -> int:
    if (number := int(text)) < 1:
        raise argparse.ArgumentTypeError("it must be 1 or more")
    return number


def parse(arguments: Sequence[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="python -m src.judge")
    how = parser.add_mutually_exclusive_group()
    how.add_argument("--paid", action="store_true", help="the real judge. It costs money")
    how.add_argument("--sheet", action="store_true", help="write the sheet for the 30 scores")
    how.add_argument("--check", action="store_true", help="compare the judge with the sheet")
    parser.add_argument("--round", type=_from_one, help="the tuning round whose answers to judge")
    parser.add_argument("--calls", type=_from_one, help="stop after judging this many answers")
    parser.add_argument(
        "--send-again", action="store_true", help="send a lost batch once more: ask the owner first"
    )
    given = parser.parse_args(arguments)
    if given.paid and given.round is None:
        parser.error("--paid needs --round")
    if given.round is not None and not (given.paid or given.sheet or given.check):
        parser.error("--round needs --paid, --sheet or --check")
    if given.calls is not None and not given.paid:
        parser.error("--calls needs --paid")
    if given.send_again and not given.paid:
        parser.error("--send-again needs --paid")
    return given


def main(given: argparse.Namespace, folder: Path = RESULTS) -> None:
    config, paths = load_config(), files(given.round, folder)
    if given.round is None:
        print("The answers and the judge are pretend ones. They say NOTHING about the arms.\n")
    dataset = config.dataset
    facts = normalise(dataset.staging_path, Splitter(dataset.model_path).split)
    if given.sheet:
        write_sheet(paths.sheet, meaning_questions(), load_items(config, paths, facts))
        print(f"Write right or wrong for each answer in this sheet:\n{paths.sheet}")
    elif given.check:
        check(config, paths, facts)
    elif given.paid:
        pay(config, paths, facts, given)
    else:
        pretend(config, paths, facts)


if __name__ == "__main__":
    try:
        with run_alone("judge", ROOT / ".judge.lock", "the same answers could be paid for twice"):
            main(parse(sys.argv[1:]))
    except (PaidCallsStopped, MissingKey, CheckNotReady, AlreadyRunning) as error:
        sys.exit(f"\n{error}")
    except anthropic.APIError as error:
        sys.exit(
            "\nNo clear reply from Anthropic. Run the same command again: it first looks for a "
            f"batch that was already sent, so nothing is paid for twice.\n{error}"
        )
    except KeyboardInterrupt:
        sys.exit("\nStopped. The next run collects a batch that was already sent.")
