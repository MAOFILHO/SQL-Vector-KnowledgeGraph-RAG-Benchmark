"""The test run, in three steps that all cost money. Ask the owner before each of them.

    caffeinate -i uv run python -m src.test_run main --paid --calls 10    the first 10 paid calls
    caffeinate -i uv run python -m src.test_run main --paid               the rest: 1,680 answers
    caffeinate -i uv run python -m src.test_run extra --paid              without ready-made tools: 360
    uv run python -m src.test_run judge --paid --calls 10                 the first batch of 10
    uv run python -m src.test_run judge --paid                            the rest: 240 verdicts

`caffeinate -i` keeps the computer awake. Every answer is saved at once. After a stop, run the same
command again: nothing that is saved is asked or paid for again.

No step shows a score. `make rehearsal` runs the same code with a pretend LLM, for free.
"""

import argparse
import sys
from collections.abc import Sequence
from decimal import Decimal

import anthropic
import psycopg
from neo4j.exceptions import DriverError, Neo4jError

from src.arms.arm import Answer, EngineNotIdle
from src.arms.llm import LLM, Batches, Block, Reply, Request, call_tool
from src.arms.no_templates import arms_without_templates
from src.attempts import AnyArm, Attempts, Question, run_attempts
from src.config import ROOT, Config, load_config
from src.estimate import remaining, show
from src.freeze import FreezeBroken, check_frozen
from src.gold.network import Network
from src.gold.records import Records
from src.held_out import REAL, Files, HeldOut, NotReady, read_questions
from src.load.normalise import Facts
from src.lock import AlreadyRunning, run_alone
from src.paid import Claude, ClaudeBatches, EstimateTooHigh, MissingKey, PaidRun, read_key
from src.score.__main__ import judged_items, load_facts
from src.score.correct import Outcome, Scorer
from src.score.judge import Judge, Verdicts
from src.score.results import ARMS, EXTRA_TYPES, missing_attempts
from src.spending import AFTER_THE_FREEZE, PaidCallsStopped, Part, Spending, dollars
from src.tune import open_arms

WARM_UP = "Warm-up: this is not a question of the benchmark."
WARM_UPS = 5  # for each arm, with every tool call it may make
WARM_UP_QUERIES = {
    "run_sql": (
        "SELECT count(*) FROM insider_links JOIN companies ON cik = issuer_cik WHERE is_director",
        "SELECT count(*) FROM chunks WHERE search @@ websearch_to_tsquery('english', 'weather')",
        "SELECT sic_description, count(*) FROM companies GROUP BY 1 ORDER BY 2 DESC LIMIT 20",
    ),
    "search": ("weather", "companies in the software industry", "directors of a bank"),
    "run_cypher": (
        "MATCH (:Insider)-[l:INSIDER_OF]->(:Company) WHERE l.is_director RETURN count(l)",
        "MATCH (c:Company) RETURN c.sic_description, count(*) AS n ORDER BY n DESC LIMIT 20",
        "MATCH (c:Company)<-[:INSIDER_OF]-(i:Insider) RETURN c.cik, count(i) AS n ORDER BY n DESC LIMIT 20",
    ),
}


class WarmUpFirst:
    """Answers the warm-up itself, for free, and sends everything else to the real LLM."""

    def __init__(self, llm: LLM) -> None:
        self._llm = llm

    def reply(self, request: Request) -> Reply:
        if request.messages[0]["content"] != WARM_UP:
            return self._llm.reply(request)
        return Reply(self._content(request), 0, 0, "warm-up", "tool_use")

    @staticmethod
    def _content(request: Request) -> list[Block]:
        names = [tool["name"] for tool in request.tools]
        if names == ["choose_engines"]:
            return call_tool("choose_engines", {"engines": ["sql", "vector", "kg"]})(request)
        done = len(request.messages) // 2
        if done == 3:
            given = {"answer": [], "evidence_ids": [], "abstained": True}
            return call_tool("answer", given)(request)
        own = [name for name in WARM_UP_QUERIES if name in names]  # the router has all three
        tool = own[done % len(own)]
        return call_tool(tool, {"query": WARM_UP_QUERIES[tool][done]})(request)


def warm_up(arms: Sequence[AnyArm]) -> None:
    """The same number of queries for every arm. Nothing of it is saved or paid for."""
    for arm in arms:
        for _ in range(WARM_UPS):
            calls = arm.answer(WARM_UP).calls
            if failed := [call.result for call in calls if call.failed]:
                raise NotReady(f"The warm-up of the {arm.name} arm failed: {failed[0]}")
            if len(calls) != 3:
                raise NotReady(f"The warm-up of the {arm.name} arm made {len(calls)} queries, not 3.")
    print(f"Warm-up done: {WARM_UPS * 3} queries for each arm, not recorded.", flush=True)


class ReportingRun(PaidRun):
    """Shows how far the run is, and nothing about the answers."""

    to_do = 0
    done = 0

    def check_run(self, answers: int) -> None:
        super().check_run(answers)
        self.to_do = answers

    def finish_answer(self) -> None:
        super().finish_answer()
        self.done += 1
        if self.done % 100 == 0 or self.done == self.to_do:
            print(f"{self.done:,} of {self.to_do:,} answers of this run are saved.", flush=True)


def check_money(config: Config, spending: Spending) -> None:
    """Everything that is still to do after the freeze must fit, not only this step."""
    expected = sum((r.usd for r in remaining(config, spending) if r.part in AFTER_THE_FREEZE), Decimal(0))
    if expected > (left := spending.left()):
        raise EstimateTooHigh(
            f"Not started. What is left of the test run, the extra test and the judge should cost "
            f"{dollars(expected)}, but {dollars(left)} is left. Ask the owner."
        )


def answer_main(
    config: Config, files: Files, held: HeldOut, scorer: Scorer, paid: ReportingRun, spending: Spending
) -> None:
    check_frozen()
    check_money(config, spending)
    with open_arms(config, WarmUpFirst(paid)) as arms:
        _answer(config, held.questions, arms, Attempts(files.attempts), scorer, paid)


def answer_extra(
    config: Config, files: Files, held: HeldOut, scorer: Scorer, paid: ReportingRun, spending: Spending
) -> None:
    check_frozen()
    runs, main = config.spending.plan.test_runs, Attempts(files.attempts).all()
    if missing := missing_attempts(held.questions, ARMS, runs, main):
        raise NotReady(f"The main run comes first. It still misses {missing:,} answers.")
    check_money(config, spending)
    questions = [question for question in held.questions if question.type in EXTRA_TYPES]
    with arms_without_templates(config, WarmUpFirst(paid)) as arms:
        _answer(config, questions, arms, Attempts(files.without_templates), scorer, paid)


def _answer(
    config: Config,
    questions: Sequence[Question],
    arms: Sequence[AnyArm],
    saved: Attempts,
    scorer: Scorer,
    paid: ReportingRun,
) -> None:
    def is_right(question: Question, answer: Answer) -> bool | None:
        outcome = scorer.outcome(question.type, question.gold, answer)
        return None if outcome == Outcome.NOT_SCORED else outcome == Outcome.CORRECT

    before = len(saved.all())
    warm_up(arms)
    try:
        run_attempts(questions, arms, config.spending.plan.test_runs, saved, paid, is_right)
    finally:
        print(f"New answers: {len(saved.all()) - before:,}. Saved before, so not asked again: {before:,}.")


def judge_meaning(
    config: Config,
    files: Files,
    held: HeldOut,
    facts: Facts,
    batches: Batches,
    spending: Spending,
    calls: int | None = None,
    send_again: bool = False,
) -> None:
    check_frozen()
    items, verdicts = judged_items(config, files, held, facts), Verdicts(files.verdicts)
    check_money(config, spending)
    judge = Judge(config, batches, verdicts, spending, Part.TEST_JUDGE)
    try:
        judge.run(items, calls, send_again)
    finally:
        print(f"{judge.report()} Still to judge: {len(verdicts.missing(items))}.")


def _from_one(text: str) -> int:
    if (number := int(text)) < 1:
        raise argparse.ArgumentTypeError("it must be 1 or more")
    return number


def parse(arguments: Sequence[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="python -m src.test_run")
    parser.add_argument("step", choices=["main", "extra", "judge"])
    parser.add_argument("--paid", action="store_true", required=True, help="it costs real money")
    parser.add_argument("--calls", type=_from_one, help="stop after this many paid calls")
    parser.add_argument(
        "--send-again", action="store_true", help="send a lost batch once more: ask the owner first"
    )
    given = parser.parse_args(arguments)
    if given.send_again and given.step != "judge":
        parser.error("--send-again is for the judge only")
    return given


def main(given: argparse.Namespace) -> None:
    config = load_config()
    spending = Spending(REAL.spending, config.spending)
    held, facts, key = read_questions(), load_facts(config), read_key()
    try:
        if given.step == "judge":
            why = "the same answers could be paid for twice"
            with run_alone("judge", ROOT / ".judge.lock", why):
                batches = ClaudeBatches(key)
                judge_meaning(
                    config, REAL, held, facts, batches, spending, given.calls, given.send_again
                )
        else:
            step, part = answer_main, Part.TEST_RUN
            if given.step == "extra":
                step, part = answer_extra, Part.TEST_WITHOUT_TEMPLATES
            scorer = Scorer(Network(Records(facts)))
            with run_alone("test run"):
                paid = ReportingRun(config, spending, part, Claude(key), given.calls)
                step(config, REAL, held, scorer, paid, spending)
    finally:
        print()
        show(config, spending)


if __name__ == "__main__":
    try:
        main(parse(sys.argv[1:]))
    except (PaidCallsStopped, MissingKey, EngineNotIdle, NotReady, FreezeBroken, AlreadyRunning) as error:
        sys.exit(f"\n{error}")
    except anthropic.APIError as error:
        sys.exit(
            "\nNo clear reply from Anthropic. The saved answers stay, and the highest cost of the "
            f"lost call stays in the total. Run the same command again to go on.\n{error}"
        )
    except psycopg.Error as error:
        sys.exit(f"\nCould not use Postgres. Try `make up`. The saved answers stay.\n{error}")
    except (DriverError, Neo4jError) as error:
        sys.exit(f"\nCould not use Neo4j. Try `make up`. The saved answers stay.\n{error}")
    except KeyboardInterrupt:
        sys.exit("\nStopped. The saved answers stay. Run the same command again to go on.")
