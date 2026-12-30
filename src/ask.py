"""`make ask`: one example question through every arm, with fake LLM responses.

`make router`: one development question that needs links and text, through the router arm only.
"""

import json
import re
import sys
import textwrap
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import psycopg
from neo4j.exceptions import DriverError, Neo4jError

from src.arms.arm import EngineNotIdle
from src.arms.kg import kg_arm
from src.arms.llm import Block, FakeLLM, Request, Step, call_tool
from src.arms.router import router_arm
from src.arms.sql import sql_arm
from src.arms.vector import vector_arm
from src.attempts import AnyArm, Attempt, Attempts, Question, run_attempts
from src.config import ROOT, Config, load_config

SAVED = ROOT / "results/attempts/example.jsonl"

# A throwaway example. Never use it as a development or test question.
EXAMPLE = Question(
    question_id="example-lookup",
    text="In this dataset, which companies list John W. Rogers Jr. as a director?",
    gold=["63908", "71691", "1849253"],
)
SQL = """\
SELECT DISTINCT ON (c.cik) c.cik, c.name,
       'insider_link:' || l.accession_number || ':' || l.owner_cik || ':' || l.issuer_cik
         AS evidence_id
FROM insider_links l
JOIN insiders i USING (owner_cik)
JOIN companies c ON c.cik = l.issuer_cik
WHERE i.name ILIKE 'rogers john w%' AND l.is_director
ORDER BY c.cik, l.accession_number"""
CYPHER = """\
MATCH (i:Insider)-[l:INSIDER_OF]->(c:Company)
WHERE toLower(i.name) STARTS WITH 'rogers john w' AND l.is_director
WITH c, i, min(l.accession_number) AS first
RETURN c.cik AS cik, c.name AS name,
       'insider_link:' + first + ':' + i.owner_cik + ':' + c.cik AS evidence_id
ORDER BY cik"""
SEARCH = {"query": "ROGERS JOHN W JR is a director of", "kind": "insider link", "limit": 20}

# The development question that `make router` asks, and what its fake LLM does with it.
LINKS_AND_TEXT = "dev-text-links-01"
START, HOPS = "Ecolab", 3
WORD_SEARCH = """\
SELECT company_cik, min(chunk_id) AS chunk_id
FROM chunks
WHERE company_cik IN ({ciks}) AND search @@ websearch_to_tsquery('english', 'libor')
GROUP BY company_cik ORDER BY company_cik"""

# The one kind of sentence that the fake LLM of the vector arm can read.
DIRECTOR = re.compile(r"ROGERS JOHN W\b.*? is a [a-z ]*\bdirector\b.* of .*\(CIK (\d+)\), according")


def rows_of(request: Request) -> list[list[Any]]:
    """The rows of the latest result."""
    result = request.messages[-1]["content"][0]["content"]
    return [json.loads(line) for line in result.splitlines()[1:] if line.startswith("[")]


def _answer(request: Request, found: dict[str, str]) -> list[Block]:
    """The fake LLM's final answer. It copies what the database returned, right or wrong."""
    given = {
        "answer": list(found),
        "evidence_ids": list(found.values()),
        "abstained": not found,
    }
    return call_tool("answer", given)(request)


def answer_from_rows(request: Request) -> list[Block]:
    return _answer(request, {str(cik): evidence for cik, _, evidence in rows_of(request)})


def answer_from_sentences(request: Request) -> list[Block]:
    found: dict[str, str] = {}
    for passage_id, _, text in rows_of(request):
        if match := DIRECTOR.match(text):
            found.setdefault(match[1], passage_id)
    return _answer(request, found)


def choose(*engines: str) -> Step:
    return call_tool("choose_engines", {"engines": list(engines)})


def companies_near(request: Request) -> list[Block]:
    arguments = {"cik": rows_of(request)[0][0], "hops": HOPS}
    return call_tool("kg_within_hops", arguments)(request)


def text_of_those(request: Request) -> list[Block]:
    ciks = ", ".join(str(cik) for cik, _, _ in rows_of(request))
    return call_tool("run_sql", {"query": WORD_SEARCH.format(ciks=ciks)})(request)


def answer_with_chunks(request: Request) -> list[Block]:
    return _answer(request, {str(cik): chunk_id for cik, chunk_id in rows_of(request)})


def development_question(question_id: str) -> Question:
    lines = (ROOT / "questions/dev.jsonl").read_text(encoding="utf-8").splitlines()
    [found] = [q for q in map(json.loads, lines) if q["question_id"] == question_id]
    return Question(question_id, found["text"], found["gold"])


def ask(config: Config, path: Path) -> None:
    own_sql = [call_tool("run_sql", {"query": SQL}), answer_from_rows]
    with (
        sql_arm(config, FakeLLM(own_sql)) as sql,
        vector_arm(config, FakeLLM([call_tool("search", SEARCH), answer_from_sentences])) as vector,
        kg_arm(config, FakeLLM([call_tool("run_cypher", {"query": CYPHER}), answer_from_rows])) as kg,
        router_arm(config, FakeLLM([choose("sql"), *own_sql])) as router,
    ):
        _ask_and_show(EXAMPLE, [sql, vector, kg, router], path)


def ask_router(config: Config, path: Path) -> None:
    steps = [
        choose("kg", "sql"),
        call_tool("kg_find_company", {"name": START}),
        companies_near,
        text_of_those,
        answer_with_chunks,
    ]
    with router_arm(config, FakeLLM(steps)) as router:
        _ask_and_show(development_question(LINKS_AND_TEXT), [router], path)


def _ask_and_show(question: Question, arms: Sequence[AnyArm], path: Path) -> None:
    saved = Attempts(path)
    before = len(saved.all())
    attempts = run_attempts([question], arms, 1, saved)
    for attempt in attempts:
        show_calls(attempt)
    show_side_by_side(question, attempts)
    new = len(saved.all()) - before
    if new < len(attempts):
        print(
            f"\nAnswers that were already saved, and so not asked again: {len(attempts) - new}. "
            f"To ask again, delete\n{path}"
        )
    if new:
        print(f"\nSaved in {path}")


def show_calls(attempt: Attempt) -> None:
    for number, call in enumerate(attempt.answer.calls, 1):
        print(f"=== {attempt.arm}, database call {number}{' (failed)' if call.failed else ''} ===")
        print(call.arguments["query"] if set(call.arguments) == {"query"} else call.arguments)
        print(f"\n{call.result}")
        if call.result_cut:
            at_least = "at least " if call.original_length_at_least else ""
            print(f"(Original length: {at_least}{call.original_length:,} characters)")
        if call.waiting_ms:
            print(f"(Waited {call.waiting_ms / 1000:.1f} s for the database, not counted)")
        print()


def show_side_by_side(question: Question, attempts: Sequence[Attempt]) -> None:
    print(f"Question:     {question.text}")
    print(f"Right answer: {', '.join(question.gold)}\n")
    columns = [_column(attempt) for attempt in attempts]
    for label in columns[0]:
        cells = [textwrap.wrap(column[label], 22) or [""] for column in columns]
        for line in range(max(map(len, cells))):
            row = "".join(f"{cell[line] if line < len(cell) else '':<24}" for cell in cells)
            print(f"{label if line == 0 else '':<14}{row}".rstrip())
    print("\nEvidence:")
    for attempt in attempts:
        for number, evidence in enumerate(attempt.answer.evidence_ids or ["none"]):
            print(f"{attempt.arm if number == 0 else '':<14}{evidence}")


def _column(attempt: Attempt) -> dict[str, str]:
    answer = attempt.answer
    nothing = "not in the data" if answer.abstained else "none given"
    if answer.reply_cut_off:
        nothing = "none: a reply hit the token limit"
    return {
        "Arm": attempt.arm,
        "Engines": _engines(attempt),
        "LLM": answer.model,
        "Answer": ", ".join(answer.answer) or nothing,
        "Correct": "yes" if attempt.correct else "no",
        "Total time": f"{answer.total_ms:.1f} ms",
        "Database time": f"{answer.db_ms:.1f} ms",
        "Tokens in": str(answer.tokens.input),
        "Tokens out": str(answer.tokens.output),
    }


def _engines(attempt: Attempt) -> str:
    routing = attempt.answer.routing
    if routing is None:
        return attempt.arm
    return f"chose {', '.join(routing.engines)}" if routing.engines else "no valid choice: all"


if __name__ == "__main__":
    command = ask_router if sys.argv[1:] == ["--router"] else ask
    try:
        command(load_config(), SAVED)
    except psycopg.Error as error:
        sys.exit(f"Could not use Postgres. Try `make up`, then `make load`.\n{error}")
    except EngineNotIdle as error:
        sys.exit(f"Stopped. The answers so far are saved in\n{SAVED}\n{error}")
    except (DriverError, Neo4jError) as error:
        sys.exit(f"Could not use Neo4j. Try `make up`, then `make load`.\n{error}")
