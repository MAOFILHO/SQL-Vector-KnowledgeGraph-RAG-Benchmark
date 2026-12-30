"""`make ask`: one example question through every arm, with fake LLM responses."""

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
from src.arms.llm import Block, FakeLLM, Request, call_tool
from src.arms.sql import sql_arm
from src.arms.vector import vector_arm
from src.attempts import Attempt, Attempts, Question, run_attempts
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


def ask(config: Config, path: Path) -> None:
    saved = Attempts(path)
    before = len(saved.all())
    with (
        sql_arm(config, FakeLLM([call_tool("run_sql", {"query": SQL}), answer_from_rows])) as sql,
        vector_arm(config, FakeLLM([call_tool("search", SEARCH), answer_from_sentences])) as vector,
        kg_arm(config, FakeLLM([call_tool("run_cypher", {"query": CYPHER}), answer_from_rows])) as kg,
    ):
        attempts = run_attempts([EXAMPLE], [sql, vector, kg], 1, saved)
    for attempt in attempts:
        show_calls(attempt)
    show_side_by_side(EXAMPLE, attempts)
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
        cells = [textwrap.wrap(column[label], 26) or [""] for column in columns]
        for line in range(max(map(len, cells))):
            row = "".join(f"{cell[line] if line < len(cell) else '':<28}" for cell in cells)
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
        "LLM": answer.model,
        "Answer": ", ".join(answer.answer) or nothing,
        "Correct": "yes" if attempt.correct else "no",
        "Total time": f"{answer.total_ms:.1f} ms",
        "Database time": f"{answer.db_ms:.1f} ms",
        "Tokens in": str(answer.tokens.input),
        "Tokens out": str(answer.tokens.output),
    }


if __name__ == "__main__":
    try:
        ask(load_config(), SAVED)
    except psycopg.Error as error:
        sys.exit(f"Could not use Postgres. Try `make up`, then `make load`.\n{error}")
    except EngineNotIdle as error:
        sys.exit(f"Stopped. The answers so far are saved in\n{SAVED}\n{error}")
    except (DriverError, Neo4jError) as error:
        sys.exit(f"Could not use Neo4j. Try `make up`, then `make load`.\n{error}")
