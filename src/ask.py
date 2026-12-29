"""`make ask`: one example question through the sql arm, with fake LLM responses."""

import json
import sys
from pathlib import Path

import psycopg

from src.arms.llm import Block, FakeLLM, Request, call_tool
from src.arms.sql import sql_arm
from src.attempts import Attempt, Attempts, Question, run_attempts
from src.config import ROOT, Config, load_config

SAVED = ROOT / "results/attempts/example.jsonl"

# A throwaway example. Never use it as a development or test question.
EXAMPLE = Question(
    question_id="example-lookup",
    text="In this dataset, which companies list John W. Rogers Jr. as a director?",
    gold=["63908", "71691", "1849253"],
)
QUERY = """\
SELECT DISTINCT ON (c.cik) c.cik, c.name,
       'insider_link:' || l.accession_number || ':' || l.owner_cik || ':' || l.issuer_cik
         AS evidence_id
FROM insider_links l
JOIN insiders i USING (owner_cik)
JOIN companies c ON c.cik = l.issuer_cik
WHERE i.name ILIKE 'rogers john w%' AND l.is_director
ORDER BY c.cik, l.accession_number"""


def answer_from_rows(request: Request) -> list[Block]:
    """The fake LLM's final answer. It copies what the database returned, right or wrong."""
    result = request.messages[-1]["content"][0]["content"]
    rows = [json.loads(line) for line in result.splitlines()[1:] if line.startswith("[")]
    given = {
        "answer": [str(cik) for cik, _, _ in rows],
        "evidence_ids": [evidence for _, _, evidence in rows],
        "abstained": not rows,
    }
    return call_tool("answer", given)(request)


def ask(config: Config, path: Path) -> None:
    saved = Attempts(path)
    before = len(saved.all())
    llm = FakeLLM([call_tool("run_sql", {"query": QUERY}), answer_from_rows])
    with sql_arm(config, llm) as arm:
        [attempt] = run_attempts([EXAMPLE], [arm], 1, saved)
    show(EXAMPLE, attempt)
    if len(saved.all()) == before:
        print(f"\nThis attempt was already saved, so nothing was asked. To ask again, delete\n{path}")
    else:
        print(f"\nSaved in {path}")


def show(question: Question, attempt: Attempt) -> None:
    answer = attempt.answer
    print(f"Question:     {question.text}")
    print(f"Arm:          {attempt.arm}, with a {answer.model} LLM")
    for number, call in enumerate(answer.calls, 1):
        print(f"\nDatabase call {number}{' (failed)' if call.failed else ''}:")
        print(call.arguments.get("query", call.arguments))
        print(f"\n{call.result}")
        if call.result_cut:
            at_least = "at least " if call.original_length_at_least else ""
            print(f"(Original length: {at_least}{call.original_length:,} characters)")
    nothing = "not in the data" if answer.abstained else "none given"
    print(f"\nAnswer:       {', '.join(answer.answer) or nothing}")
    print(f"Right answer: {', '.join(question.gold)}")
    print(f"Correct:      {'yes' if attempt.correct else 'no'}")
    if answer.reply_cut_off:
        print("Cut off:      yes, a reply hit the token limit before the final answer")
    print(f"Evidence:     {', '.join(answer.evidence_ids) or 'none'}")
    print(f"Time:         {answer.total_ms:.1f} ms, of which database {answer.db_ms:.1f} ms")
    print(f"Tokens:       {answer.tokens.input} in, {answer.tokens.output} out ({answer.model})")


if __name__ == "__main__":
    try:
        ask(load_config(), SAVED)
    except psycopg.Error as error:
        sys.exit(f"Could not use Postgres. Try `make up`, then `make load`.\n{error}")
