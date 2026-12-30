"""`make tune`: every arm answers the development questions, and code scores the answers.

Without a flag it is free: the LLM is a pretend one, and only the database queries are real. Its
scores say nothing about the arms. The other ways to run it:

    uv run python -m src.tune --paid --round 1 --calls 10    real LLM calls: ask the owner first
    uv run python -m src.tune --score --round 1              only score what is saved

A paid run can be smaller: `--questions dev-lookup-01 dev-text-links-01` asks only these, and
`--most-usd 0.60` stops before this run can spend more than that.

Every round has its own file. Use a new round after each change, because saved answers are never
asked again.
"""

import argparse
import sys
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import replace
from decimal import Decimal, InvalidOperation
from pathlib import Path

import psycopg
from neo4j.exceptions import DriverError, Neo4jError

from src.arms.arm import Answer, EngineNotIdle
from src.arms.kg import kg_arm
from src.arms.llm import LLM, Block, Reply, Request, call_tool
from src.arms.router import router_arm
from src.arms.sql import sql_arm
from src.arms.vector import vector_arm
from src.attempts import AnyArm, Attempts, Question, run_attempts
from src.config import ROOT, Config, load_config
from src.development import development_questions
from src.estimate import left_for_tuning
from src.gold.network import Network
from src.gold.records import Records
from src.load.normalise import normalise
from src.paid import Claude, MissingKey, PaidRun, read_key
from src.score.correct import MEANING, MULTI_HOP, TEXT_LINKS, Outcome, Scorer
from src.score.development import show_scores
from src.spending import SAVED as SPENDING
from src.spending import PaidCallsStopped, Part, Spending, SpendingLimitReached

FOLDER = ROOT / "results/attempts"


class PretendLLM:
    """Makes one small query, and then an answer that is right, right, wrong or abstained in turn.

    It knows the right answers, so its scores only show that the scoring works.
    """

    QUERIES = {
        "run_sql": "SELECT count(*) FROM companies",
        "search": "companies",
        "run_cypher": "MATCH (c:Company) RETURN count(c)",
    }

    def __init__(self, questions: Sequence[Question]) -> None:
        self._questions = {question.text: question for question in questions}

    def reply(self, request: Request) -> Reply:
        content = self._content(request)
        sent = len(str([request.system, request.messages, request.tools]))
        return Reply(content, sent // 4, len(str(content)) // 4, "pretend", "tool_use")

    def _content(self, request: Request) -> list[Block]:
        question = self._questions[request.messages[0]["content"]]
        tool = request.tools[0]["name"]
        if tool == "choose_engines":
            engines = {MEANING: ["vector"], MULTI_HOP: ["kg"], TEXT_LINKS: ["sql", "kg"]}
            return call_tool(tool, {"engines": engines.get(question.type, ["sql"])})(request)
        if len(request.messages) == 1:
            return call_tool(tool, {"query": self.QUERIES[tool]})(request)
        turn = (int(question.question_id[-2:]) + list(self.QUERIES).index(tool)) % 4
        return call_tool("answer", self._answer(question, turn))(request)

    @staticmethod
    def _answer(question: Question, turn: int) -> dict[str, object]:
        right = ["A made-up text."] if question.type == MEANING else question.gold
        if turn == 2:
            right = [*question.gold[1:], "999999999"]
        elif turn == 3:
            right = []
        return {"answer": right, "evidence_ids": [], "abstained": not right}


@contextmanager
def open_arms(config: Config, llm: LLM) -> Iterator[list[AnyArm]]:
    with (
        sql_arm(config, llm) as sql,
        vector_arm(config, llm) as vector,
        kg_arm(config, llm) as kg,
        router_arm(config, llm) as router,
    ):
        yield [sql, vector, kg, router]


def run(
    config: Config,
    path: Path,
    llm: LLM | None,
    paid: PaidRun | None = None,
    only: Sequence[str] | None = None,
) -> None:
    """Ask what is not saved yet, and show the scores, also if the run stops early.

    Without an LLM it only scores the saved answers. `only` holds the IDs of the questions to ask.
    """
    questions = development_questions()
    # Paths are checked against the source files. The 10-K text is not needed for that.
    facts = normalise(config.dataset.staging_path, lambda header, text: [])
    scorer = Scorer(Network(Records(facts)))
    saved = Attempts(path)

    def is_right(question: Question, answer: Answer) -> bool | None:
        outcome = scorer.outcome(question.type, question.gold, answer)
        return None if outcome == Outcome.NOT_SCORED else outcome == Outcome.CORRECT

    try:
        if llm:
            before = len(saved.all())
            with open_arms(config, llm) as arms:
                to_ask = [q for q in questions if only is None or q.question_id in only]
                run_attempts(to_ask, arms, 1, saved, paid, is_right)
            print(f"New answers: {len(saved.all()) - before}. Saved before, so not asked again: {before}.")
    finally:
        if saved.all():
            print(f"The answers are in {path}\n")
        show_scores(questions, saved.all(), scorer)


def _from_one(text: str) -> int:
    if (number := int(text)) < 1:
        raise argparse.ArgumentTypeError("it must be 1 or more")
    return number


def _amount(text: str) -> Decimal:
    try:
        usd = Decimal(text)
    except InvalidOperation:
        raise argparse.ArgumentTypeError("it must be an amount in dollars") from None
    if not (usd.is_finite() and usd > 0):
        raise argparse.ArgumentTypeError("it must be more than 0")
    return usd


def limited(config: Config, spending: Spending, most_usd: Decimal | None) -> Config:
    """The same settings, with a limit that this run reaches after `most_usd`.

    It is never more than tuning may use, after setting aside the test runs and the judge.
    """
    allowed = left_for_tuning(config, spending)
    if allowed <= 0:
        raise SpendingLimitReached(
            "No money is left for tuning. It has its own limit, max_tuning_usd in config.yaml, and "
            "the expected cost of the test runs and the judge is set aside first."
        )
    limit = spending.spent() + (allowed if most_usd is None else min(allowed, most_usd))
    return replace(config, spending=replace(config.spending, max_spend_usd=limit))


def parse(arguments: Sequence[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="python -m src.tune")
    how = parser.add_mutually_exclusive_group()
    how.add_argument("--paid", action="store_true", help="real LLM calls. They cost money")
    how.add_argument("--score", action="store_true", help="only score the saved answers")
    parser.add_argument("--round", type=_from_one, help="the number of the paid tuning round")
    parser.add_argument("--calls", type=_from_one, help="stop after this many paid calls")
    parser.add_argument("--most-usd", type=_amount, help="stop before this run costs more")
    ids = [question.question_id for question in development_questions()]
    parser.add_argument(
        "--questions", nargs="+", choices=ids, metavar="ID", help="ask only these questions"
    )
    given = parser.parse_args(arguments)
    if given.paid and given.round is None:
        parser.error("--paid needs --round")
    if given.round is not None and not (given.paid or given.score):
        parser.error("--round needs --paid or --score")
    limits = {"--calls": given.calls, "--most-usd": given.most_usd, "--questions": given.questions}
    for name, value in limits.items():
        if value is not None and not given.paid:
            parser.error(f"{name} needs --paid")
    return given


def saved_file(given: argparse.Namespace) -> Path:
    name = "tuning-fake" if given.round is None else f"tuning-round-{given.round}"
    return FOLDER / f"{name}.jsonl"


def main(given: argparse.Namespace) -> None:
    config, path = load_config(), saved_file(given)
    if given.round is None:
        print("The answers come from a pretend LLM. These scores say NOTHING about the arms.\n")
    if given.score:
        run(config, path, None)
    elif given.paid:
        spending = Spending(SPENDING, config.spending)
        config = limited(config, spending, given.most_usd)
        spending = Spending(SPENDING, config.spending)
        paid = PaidRun(config, spending, Part.TUNING, Claude(read_key()), given.calls)
        run(config, path, paid, paid, given.questions)
        print(f"\n{paid.report()}")
    else:
        run(config, path, PretendLLM(development_questions()))


if __name__ == "__main__":
    try:
        main(parse(sys.argv[1:]))
    except (PaidCallsStopped, MissingKey, EngineNotIdle) as error:
        sys.exit(f"\n{error}")
    except psycopg.Error as error:
        sys.exit(f"Could not use Postgres. Try `make up`, then `make load`.\n{error}")
    except (DriverError, Neo4jError) as error:
        sys.exit(f"Could not use Neo4j. Try `make up`, then `make load`.\n{error}")
