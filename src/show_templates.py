"""`make templates`: the query templates of the sql and kg arms, with a fake LLM."""

import argparse
import sys
from typing import Any

import psycopg
from neo4j.exceptions import DriverError, Neo4jError

from src.arms.arm import Arm, EngineNotIdle, ToolCall
from src.arms.kg import kg_arm
from src.arms.llm import Block, FakeLLM, Request, Step, call_tool
from src.arms.sql import sql_arm
from src.ask import rows_of
from src.config import Config, load_config

DONE = call_tool("answer", {"answer": [], "evidence_ids": [], "abstained": False})


class NoSuchCompany(Exception):
    pass


class TemplateFailed(Exception):
    pass


def steps(start: str, end: str, hops: int) -> list[Step]:
    """Two questions: a path, then a list. The fake LLM takes the first company it finds."""
    found: list[int] = []

    def first_company(request: Request) -> None:
        [result] = request.messages[-1]["content"]
        if result["is_error"]:
            raise TemplateFailed(result["content"])
        rows = rows_of(request)
        if not rows:
            raise NoSuchCompany(request.messages[-2]["content"][0]["input"]["name"])
        found.append(rows[0][0])

    def find_end(request: Request) -> list[Block]:
        first_company(request)
        return call_tool("find_company", {"name": end})(request)

    def path(request: Request) -> list[Block]:
        first_company(request)
        return call_tool("shortest_path", {"from_cik": found[0], "to_cik": found[1]})(request)

    def near(request: Request) -> list[Block]:
        return call_tool("within_hops", {"cik": found[0], "hops": hops})(request)

    return [call_tool("find_company", {"name": start}), find_end, path, DONE, near, DONE]


def show(config: Config, start: str, end: str, hops: int) -> None:
    def ask(arm: Arm) -> list[ToolCall]:
        return arm.answer("Which path?").calls + arm.answer("Which companies?").calls

    with (
        sql_arm(config, FakeLLM(steps(start, end, hops))) as sql,
        kg_arm(config, FakeLLM(steps(start, end, hops))) as kg,
    ):
        pairs = list(zip(ask(sql), ask(kg), strict=True))
    for of_sql, of_kg in pairs:
        same = of_sql.result == of_kg.result
        print(f"=== {of_sql.name} {_inputs(of_sql.arguments)} ===")
        print(f"sql: {of_sql.ms:.1f} ms, kg: {of_kg.ms:.1f} ms. Same result: {'yes' if same else 'no'}")
        if same:
            print(f"\n{of_sql.result}\n")
        else:
            print(f"\nsql:\n{of_sql.result}\n\nkg:\n{of_kg.result}\n")
    print("Two different shortest paths can both be right, if they have the same number of steps.")


def _inputs(arguments: dict[str, Any]) -> str:
    return ", ".join(f"{key}={value}" for key, value in arguments.items())


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("start")
    parser.add_argument("end")
    parser.add_argument("hops", type=int)
    given = parser.parse_args()
    try:
        show(load_config(), given.start, given.end, given.hops)
    except NoSuchCompany as error:
        sys.exit(f"No company in this dataset has the name {error}.")
    except TemplateFailed as error:
        sys.exit(f"A template failed. Databases loaded before it existed need `make load`.\n{error}")
    except psycopg.Error as error:
        sys.exit(f"Could not use Postgres. Try `make up`, then `make load`.\n{error}")
    except EngineNotIdle as error:
        sys.exit(str(error))
    except (DriverError, Neo4jError) as error:
        sys.exit(f"Could not use Neo4j. Try `make up`, then `make load`.\n{error}")
