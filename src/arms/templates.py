"""The query templates that the sql and kg arms share: same names, inputs and descriptions.

Each arm brings its own queries, which return the same columns in the same order.
"""

import re
from collections.abc import Callable
from typing import Any

from src.arms.arm import QueryFailed, Result, Tool

MOST_HOPS = 10
MOST_CIK = 9_999_999_999  # SEC IDs have at most 10 digits

# People leave these out of a name, or write them in another way than the data does.
OPTIONAL_WORDS = {"the", "and", "inc", "incorporated", "corp", "corporation", "co", "company"}
OPTIONAL_WORDS |= {"companies", "ltd", "limited", "llc", "lp", "plc"}

CIK = {"type": "integer"}


def template_tools(
    find_company: Callable[[list[str]], Result],
    shortest_path: Callable[[int, int], Result],
    within_hops: Callable[[int, int], Result],
) -> list[Tool]:
    def run_find_company(arguments: dict[str, Any]) -> Result:
        return find_company(_name_words(arguments))

    def run_shortest_path(arguments: dict[str, Any]) -> Result:
        start = _whole_number(arguments, "from_cik", MOST_CIK)
        end = _whole_number(arguments, "to_cik", MOST_CIK)
        if start == end:
            raise QueryFailed("`from_cik` and `to_cik` must be two different companies.")
        return shortest_path(start, end)

    def run_within_hops(arguments: dict[str, Any]) -> Result:
        start = _whole_number(arguments, "cik", MOST_CIK)
        return within_hops(start, _whole_number(arguments, "hops", MOST_HOPS))

    return [
        Tool(
            name="find_company",
            description=(
                "Find companies by name. Returns cik and name, shortest name first. Capitals, "
                "punctuation and endings such as Inc do not matter. All other words must be in "
                "the name."
            ),
            input_schema=_inputs(name={"type": "string"}),
            run=run_find_company,
        ),
        Tool(
            name="shortest_path",
            description=(
                "Find one shortest path between two companies through shared directors. Returns "
                "every company and insider on it, in order: step, kind, cik (for an insider the "
                "owner CIK), name, and the evidence_id of the link from the step before. No rows "
                "means that no path joins them."
            ),
            input_schema=_inputs(from_cik=CIK, to_cik=CIK),
            run=run_shortest_path,
        ),
        Tool(
            name="within_hops",
            description=(
                "List all companies within a number of board hops of one company, nearest first, "
                "without that company itself. One board hop goes to a company that shares a "
                "director. Returns cik, name and board_hops."
            ),
            input_schema=_inputs(
                cik=CIK, hops={"type": "integer", "minimum": 1, "maximum": MOST_HOPS}
            ),
            run=run_within_hops,
        ),
    ]


def _inputs(**properties: dict[str, Any]) -> dict[str, Any]:
    return {"type": "object", "properties": properties, "required": list(properties)}


def _name_words(arguments: dict[str, Any]) -> list[str]:
    name = arguments.get("name")
    words = re.findall(r"\w+", re.sub("[.'\u2019]", "", name.lower())) if isinstance(name, str) else []
    if not words:
        raise QueryFailed("The tool needs a `name` with letters or digits.")
    return [word for word in words if word not in OPTIONAL_WORDS] or words


def _whole_number(arguments: dict[str, Any], key: str, most: int) -> int:
    value = arguments.get(key)
    if type(value) is not int or not 1 <= value <= most:
        raise QueryFailed(f"`{key}` must be a whole number from 1 to {most}.")
    return value
