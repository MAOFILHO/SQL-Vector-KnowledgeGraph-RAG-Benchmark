"""`make rehearsal`: the whole test run with a pretend LLM and a pretend judge. It costs nothing.

It uses the same code, questions, databases, freeze check and scoring as the real test run. The
answers, verdicts and costs are pretend ones. They go in rehearsal/, which is not in git, and the
rehearsal fails if anything in results/ changes. It needs no API key and never reads one.

Each rehearsal starts from nothing: it deletes the folder of the one before.
"""

import hashlib
import io
import random
import shutil
import sys
import time
from collections import Counter
from collections.abc import Callable, Sequence
from contextlib import redirect_stdout
from dataclasses import replace
from decimal import Decimal
from pathlib import Path

import psycopg
from neo4j.exceptions import DriverError, Neo4jError

from src.arms.llm import Block, Reply, Request, call_tool
from src.attempts import Attempts
from src.config import ROOT, Config, load_config
from src.freeze import FreezeBroken
from src.gold.network import Network
from src.gold.records import Records
from src.held_out import REHEARSAL, Files, HeldOut, NotReady, read_questions
from src.judge import INCOMPLETE, PretendBatches
from src.load.normalise import Facts
from src.lock import AlreadyRunning, run_alone
from src.score.__main__ import PRETEND, judged_items, load_facts, score
from src.score.correct import MEANING, NO_ANSWER, Scorer
from src.score.judge import Item, Verdicts
from src.score.results import EXTRA_TYPES
from src.score.second_check import SecondCheck, pick, score_by_hand
from src.spending import PaidCallsStopped, Part, Spending, dollars
from src.test_run import WARM_UP_QUERIES, ReportingRun, answer_extra, answer_main, judge_meaning

LONG_QUERIES = {
    "run_sql": "SELECT cik, name FROM companies",
    "search": "weather",
    "run_cypher": "MATCH (c:Company) RETURN c.cik, c.name",
}
# How often the pretend LLM ends in each way, out of 20.
ENDINGS = {
    "right": 11,
    "wrong": 3,
    "abstains": 2,
    "right, in a form that code cannot read": 2,
    "cut off": 1,
    "says nothing": 1,
}


class StopNow(KeyboardInterrupt):
    """What Ctrl-C does in the middle of a call."""


class PretendLLM:
    """It knows the right answers. Its choices are random, with a fixed seed."""

    def __init__(self, held: HeldOut, stop_at: int | None = None) -> None:
        self._questions = {question.text: question for question in held.questions}
        self._in_words = {question.question_id: question.gold_in_words for question in held.meaning}
        self._proof = held.proof
        self._stop_at = stop_at
        self._replies = 0
        self._asked: Counter[tuple[str, str]] = Counter()

    def reply(self, request: Request) -> Reply:
        self._replies += 1
        if self._replies == self._stop_at:
            raise StopNow
        question = self._questions[request.messages[0]["content"]]
        names = [tool["name"] for tool in request.tools]
        tool = names[0]
        key = question.question_id, " ".join(names)
        if len(request.messages) == 1:
            self._asked[key] += 1
        chance = random.Random(f"{key} {self._asked[key]}")
        content, stop = self._content(request, tool, question.question_id, chance)
        sent = len(str([request.system, request.messages, request.tools]))
        return Reply(content, sent // 4, 400, "pretend", stop)

    def _content(
        self, request: Request, tool: str, question_id: str, chance: random.Random
    ) -> tuple[list[Block], str]:
        if tool == "choose_engines":
            engines = chance.choice([["sql"], ["vector"], ["kg"], ["sql", "kg"]])
            return call_tool(tool, {"engines": engines})(request), "tool_use"
        long = chance.random() < 0.1
        if len(request.messages) == 1:
            query: dict[str, object] = {
                "query": LONG_QUERIES[tool] if long else WARM_UP_QUERIES[tool][0]
            }
            if tool == "search":
                query |= {"limit": 200 if long else 5}
            return call_tool(tool, query)(request), "tool_use"
        [ending] = chance.choices(list(ENDINGS), list(ENDINGS.values()))
        if ending == "cut off":
            return [{"type": "text", "text": "The answer is"}], "max_tokens"
        if ending == "says nothing":
            return [{"type": "text", "text": ""}], "end_turn"
        question = self._questions[request.messages[0]["content"]]
        answer, evidence = list(question.gold), list[str]()
        if question.type == MEANING:
            answer = [self._in_words[question_id] if ending.startswith("right") else INCOMPLETE]
            evidence = self._proof[question_id] if ending == "right" else []
        elif ending == "wrong":
            answer = [*question.gold[1:], "999999999"]
        elif ending != "right":
            answer = [f"{item} SOME NAME" for item in question.gold]
        if ending == "abstains" or (question.type == NO_ANSWER and ending == "right"):
            answer = []
        given = {"answer": answer, "evidence_ids": evidence, "abstained": not answer}
        return call_tool("answer", given)(request), "tool_use"


class PretendJudge(PretendBatches):
    """It makes one mistake, like the pretend judge of `make judge`, and has a pretend cost."""

    def _reply(self, request: Request) -> Reply:
        return replace(super()._reply(request), input_tokens=2_000, output_tokens=300)


def pretend_owner(held: HeldOut, items: Sequence[Item], check: SecondCheck) -> Callable[[str], str]:
    """Types what the owner would type. It calls only the right answer, word for word, right."""
    by_id = {item.answer_id: item for item in items}
    in_words = {question.question_id: question.gold_in_words for question in held.meaning}

    def ask(text: str) -> str:
        if text.startswith("Why?"):
            return "A pretend reason."
        if len(check.scores) == len(check.picked):
            return "yes"
        item = next(by_id[id_] for id_ in check.picked if id_ not in check.scores)
        return "r" if item.answer == in_words[item.question_id] else "w"

    return ask


class RehearsalFailed(Exception):
    pass


def confirm(what: str, holds: bool) -> None:
    if not holds:
        raise RehearsalFailed(f"FAILED: {what}")
    print(f"  ok: {what}", flush=True)


def fingerprints(folder: Path) -> dict[str, str]:
    files = [path for path in sorted(folder.rglob("*")) if path.is_file()]
    return {str(p.relative_to(folder)): hashlib.sha256(p.read_bytes()).hexdigest() for p in files}


def shown(config: Config, files: Files, held: HeldOut, facts: Facts) -> str:
    text = io.StringIO()
    with redirect_stdout(text):
        score(config, files, held, facts)
    return text.getvalue()


def rehearse(config: Config, files: Files, held: HeldOut, facts: Facts) -> str:
    """The final results table. It raises RehearsalFailed if a step did not work as it should."""
    scorer = Scorer(Network(Records(facts)))
    plan = config.spending.plan
    questions, runs = len(held.questions), plan.test_runs
    in_main = questions * plan.arms * runs
    in_extra = sum(q.type in EXTRA_TYPES for q in held.questions) * plan.arms_without_templates * runs
    in_judge = len(held.meaning) * plan.arms * runs

    def spending() -> Spending:
        return Spending(files.spending, config.spending)  # read from the file again

    def lines(path: Path) -> list[bytes]:
        return path.read_bytes().splitlines()

    print("\n1. The test run, stopped in the middle of a call")
    money = spending()
    llm = PretendLLM(held, stop_at=in_main)  # an answer takes 2 to 3 calls
    try:
        answer_main(
            config, files, held, scorer, ReportingRun(config, money, Part.TEST_RUN, llm), money
        )
    except StopNow:
        pass
    before = lines(files.attempts)
    confirm(f"the stop left {len(before):,} of {in_main:,} answers", 0 < len(before) < in_main)
    confirm("the call that was stopped still counts, at its highest cost", spending().held() > 0)

    print("\n2. The restart")
    money = spending()
    paid = ReportingRun(config, money, Part.TEST_RUN, PretendLLM(held))
    answer_main(config, files, held, scorer, paid, money)
    after = lines(files.attempts)
    confirm("the answers from before the stop are unchanged", after[: len(before)] == before)
    confirm(f"all {in_main:,} answers are there, each one once",
            len(after) == len(Attempts(files.attempts).all()) == in_main)

    print("\n3. The extra test, without ready-made tools")
    money = spending()
    paid = ReportingRun(config, money, Part.TEST_WITHOUT_TEMPLATES, PretendLLM(held))
    answer_extra(config, files, held, scorer, paid, money)
    confirm(f"all {in_extra} answers are there, each one once",
            len(lines(files.without_templates)) == len(Attempts(files.without_templates).all()) == in_extra)

    print("\n4. The judge: a first batch of 10, then the rest")
    for calls in (10, None):
        judge_meaning(config, files, held, facts, PretendJudge(), spending(), calls)
    items, verdicts = judged_items(config, files, held, facts), Verdicts(files.verdicts)
    confirm(f"all {in_judge} meaning answers are judged",
            len(items) == in_judge and not verdicts.missing(items))

    print("\n5. The results before the second check")
    early = shown(config, files, held, facts)
    (files.folder / "score-before-second-check.txt").write_text(PRETEND + "\n" + early)
    rows = [line.split() for line in early.splitlines() if line.startswith(MEANING)]
    confirm("every meaning result is hidden", bool(rows) and all(r[-1] == "hidden" for r in rows))
    averages = [line.split() for line in early.splitlines() if line.startswith("Average")]
    confirm("the average is hidden", all(row[-4:] == ["hidden"] * 4 for row in averages))

    print("\n6. The second check, by a pretend owner")
    check = SecondCheck(files.second_check)
    check.start(pick(items, verdicts))
    score_by_hand(check, items, held.meaning, pretend_owner(held, items, check))
    confirm("15 answers are scored, and the check is finished", SecondCheck(files.second_check).finished)

    print("\n7. The scoring and the statistics")
    table = shown(config, files, held, facts)
    confirm("the meaning results are there now", "hidden" not in table.lower())
    confirm("scoring again gives the same numbers", shown(config, files, held, facts) == table)
    saved = [*Attempts(files.attempts).all(), *Attempts(files.without_templates).all()]
    cost = [Decimal(a.paid_usd) for a in saved]
    cost += [Decimal(v.paid_usd) for item in items if (v := verdicts.find(item))]
    lost = spending().spent() - sum(cost)
    # Only the answer that the stop broke off is paid for and not saved.
    confirm(f"the pretend costs add up: {dollars(spending().spent())}",
            spending().held() <= lost < spending().held() + Decimal("0.01"))
    return table


def main() -> None:
    config, real = load_config(), ROOT / "results"
    before, start = fingerprints(real), time.perf_counter()
    print(PRETEND)
    shutil.rmtree(REHEARSAL.folder, ignore_errors=True)
    held, facts = read_questions(), load_facts(config)
    with run_alone("rehearsal"):
        table = rehearse(config, REHEARSAL, held, facts)
    confirm("nothing in results/ has changed, so no real answer or cost was touched",
            fingerprints(real) == before)
    (REHEARSAL.folder / "score.txt").write_text(PRETEND + "\n" + table)
    print(f"\n{PRETEND}\n{table}")
    print(f"The rehearsal worked. It took {(time.perf_counter() - start) / 60:.0f} minutes.")
    print("Try the second check yourself on pretend answers: `make practice`")


if __name__ == "__main__":
    try:
        main()
    except (RehearsalFailed, PaidCallsStopped, NotReady, FreezeBroken, AlreadyRunning) as error:
        sys.exit(f"\n{error}")
    except psycopg.Error as error:
        sys.exit(f"Could not use Postgres. Try `make up`, then `make load`.\n{error}")
    except (DriverError, Neo4jError) as error:
        sys.exit(f"Could not use Neo4j. Try `make up`, then `make load`.\n{error}")
