"""What all arms share: the answer they give, and the loop between the LLM and the tools."""

import json
import time
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, replace
from typing import Any

from src.arms.llm import LLM, Block, Request, most_input_tokens
from src.config import LLMConfig


class QueryFailed(Exception):
    """The LLM's query did not work. The message goes back to the LLM."""

    def __init__(self, message: str, waiting_ms: float = 0) -> None:
        super().__init__(message)
        self.waiting_ms = waiting_ms


class EngineNotIdle(Exception):
    """An engine is still busy with an earlier query, so times would be wrong. Stops the run."""


@dataclass(frozen=True)
class Result:
    text: str
    cut: bool
    length: int  # in characters, before any cut
    length_at_least: bool = False  # measuring stopped early, so the real length may be longer
    measuring_ms: float = 0  # spent after the cut, to measure the length and drop the rest
    embedding_ms: float = 0  # spent before the query, to embed its text
    waiting_ms: float = 0  # spent after a cut-off, until the engine was idle again


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    input_schema: dict[str, Any]
    run: Callable[[dict[str, Any]], Result]


@dataclass(frozen=True)
class Tokens:
    input: int
    output: int


@dataclass(frozen=True)
class ToolCall:
    name: str
    arguments: dict[str, Any]
    result: str
    result_cut: bool
    original_length: int  # of the result, in characters, before any cut
    original_length_at_least: bool  # the real length may be longer
    failed: bool
    ms: float  # the query and reading its rows up to the cut
    measuring_ms: float  # reading on after the cut; in neither `db_ms` nor `total_ms`
    embedding_ms: float = 0  # vector arm only; in `total_ms` but not in `db_ms`
    waiting_ms: float = 0  # kg arm only, after a cut-off; in neither `db_ms` nor `total_ms`


@dataclass(frozen=True)
class Routing:
    """How the router chose its engines. These tokens and this time are in the totals too."""

    engines: list[str]  # empty: it made no valid choice, so it got all of them
    tokens: Tokens
    ms: float


@dataclass(frozen=True)
class Answer:
    answer: list[str]  # empty but not abstained: the arm gave no final answer
    evidence_ids: list[str]
    abstained: bool
    tokens: Tokens
    db_ms: float
    total_ms: float
    model: str
    reply_cut_off: bool  # a reply hit max_output_tokens, so there is no final answer
    calls: list[ToolCall]
    api_waiting_ms: float = 0  # while the API was too busy; not in `total_ms`
    routing: Routing | None = None  # router arm only


_STRINGS = {"type": "array", "items": {"type": "string"}}
ANSWER_TOOL = {
    "name": "answer",
    "description": "Give the final answer. This does not count as a tool call.",
    "input_schema": {
        "type": "object",
        "properties": {
            "answer": _STRINGS,
            "evidence_ids": _STRINGS,
            "abstained": {"type": "boolean"},
        },
        "required": ["answer", "evidence_ids", "abstained"],
    },
}


# The longest 12,000 characters of the 10-K text take 3% more bytes than characters. The rest is
# for what is added around a result, such as how many calls are left.
MOST_BYTES_PER_CHARACTER = 1.05
ADDED_TO_A_RESULT = 500


class Arm:
    def __init__(
        self, name: str, schema: str, tools: Sequence[Tool], llm: LLM, config: LLMConfig
    ) -> None:
        self.name = name
        self.schema = schema
        self.tools = list(tools)
        self._system = f"{config.answer_prompt}\n{schema}"
        self._tools = {tool.name: tool for tool in tools}
        self._llm = llm
        self._config = config

    def answer(self, question: str) -> Answer:
        start = time.perf_counter()
        messages: list[dict[str, Any]] = [{"role": "user", "content": question}]
        calls: list[ToolCall] = []
        input_tokens = output_tokens = 0
        api_waiting_ms = 0.0
        given: dict[str, Any] = {"answer": [], "evidence_ids": [], "abstained": False}

        # One reply for each call, and one for the final answer.
        for _ in range(self._config.max_tool_calls + 1):
            reply = self._llm.reply(self._request(messages))
            input_tokens += reply.input_tokens
            output_tokens += reply.output_tokens
            api_waiting_ms += reply.waiting_ms
            reply_cut_off = reply.stop_reason == "max_tokens"
            if reply_cut_off:
                break  # what there is of it is unfinished, so none of it is used
            uses = [block for block in reply.content if block["type"] == "tool_use"]
            finals = [use["input"] for use in uses if use["name"] == "answer"]
            if finals and _well_formed(finals[0]):
                given = finals[0]
                break
            if not uses:
                text = "".join(b["text"] for b in reply.content if b["type"] == "text")
                given["answer"] = [text] if text else []
                break
            results = [self._result(use, calls) for use in uses]
            messages += [
                {"role": "assistant", "content": reply.content},
                {"role": "user", "content": results},
            ]

        not_counted = api_waiting_ms + sum(call.measuring_ms + call.waiting_ms for call in calls)
        return Answer(
            answer=[] if given["abstained"] else given["answer"],
            evidence_ids=given["evidence_ids"],
            abstained=given["abstained"],
            tokens=Tokens(input_tokens, output_tokens),
            db_ms=sum(call.ms for call in calls),
            total_ms=(time.perf_counter() - start) * 1000 - not_counted,
            model=reply.model,
            reply_cut_off=reply_cut_off,
            calls=calls,
            api_waiting_ms=api_waiting_ms,
        )

    def highest_tokens(self, question: str) -> list[Tokens]:
        """The most that each call for one answer can use: full results, and replies at the limit.

        A reply with hundreds of tool calls at once could go above it. The check before each
        paid call would still hold the spending limit then.
        """
        limits = self._config
        first = most_input_tokens(self._request([{"role": "user", "content": question}]))
        result = int(limits.max_result_characters * MOST_BYTES_PER_CHARACTER) + ADDED_TO_A_RESULT
        # One reply can use all tool calls, so every later request can hold every result.
        later = first + limits.max_tool_calls * result
        return [Tokens(first, limits.max_output_tokens)] + [
            Tokens(later + replies * limits.max_output_tokens, limits.max_output_tokens)
            for replies in range(1, limits.max_tool_calls + 1)
        ]

    def _request(self, messages: list[dict[str, Any]]) -> Request:
        tools = [
            {"name": t.name, "description": t.description, "input_schema": t.input_schema}
            for t in self._tools.values()
        ]
        return Request(
            model=self._config.arm_model,
            effort=self._config.effort,
            max_output_tokens=self._config.max_output_tokens,
            system=self._system,
            messages=list(messages),
            tools=[*tools, ANSWER_TOOL],
        )

    def _result(self, use: Block, calls: list[ToolCall]) -> Block:
        """Run one tool call, if any are left, and add it to the list of calls."""
        if use["name"] == "answer":
            text, failed = "Not a valid answer. Check the fields and their types.", True
        elif len(calls) == self._config.max_tool_calls:
            text, failed = "No calls left. Use the `answer` tool now.", True
        else:
            call = self._run(use["name"], use["input"])
            calls.append(call)
            left = self._config.max_tool_calls - len(calls)
            text, failed = f"{call.result}\n(Calls left: {left})", call.failed
        return {
            "type": "tool_result",
            "tool_use_id": use["id"],
            "content": text,
            "is_error": failed,
        }

    def _run(self, name: str, arguments: dict[str, Any]) -> ToolCall:
        start = time.perf_counter()
        try:
            if name not in self._tools:
                raise QueryFailed(f"There is no tool named {name}.")
            result, failed = self._tools[name].run(arguments), False
        except QueryFailed as error:
            text = str(error)
            result = Result(text, cut=False, length=len(text), waiting_ms=error.waiting_ms)
            failed = True
        not_counted = result.measuring_ms + result.embedding_ms + result.waiting_ms
        return ToolCall(
            name=name,
            arguments=arguments,
            result=result.text,
            result_cut=result.cut,
            original_length=result.length,
            original_length_at_least=result.length_at_least,
            failed=failed,
            ms=(time.perf_counter() - start) * 1000 - not_counted,
            measuring_ms=result.measuring_ms,
            embedding_ms=result.embedding_ms,
            waiting_ms=result.waiting_ms,
        )


def query_text(arguments: dict[str, Any]) -> str:
    """The `query` that every arm's own tool needs, in characters that can be sent on."""
    query = arguments.get("query")
    if not isinstance(query, str) or not query.strip():
        raise QueryFailed("The tool needs a `query` with text.")
    return query.encode(errors="replace").decode()


def finish(result: Result, clean_up: Callable[[], None]) -> Result:
    """Close the query. Dropping the unread rows of a cut result is not part of its time."""
    start = time.perf_counter()
    clean_up()
    if not result.cut:
        return result
    return replace(
        result, measuring_ms=result.measuring_ms + (time.perf_counter() - start) * 1000
    )


def format_rows(
    columns: Sequence[str], rows: Iterable[Sequence[Any]], limit: int, measure_limit: int
) -> Result:
    """One JSON list per line, below the column names, cut at the limit.

    After the cut it reads on, only to measure the original length, up to `measure_limit`.
    From then on nothing can make the query fail: `rows` may raise QueryFailed.
    """
    lines = [json.dumps(columns)]
    length = len(lines[0])
    remaining = iter(rows)
    for row in remaining:
        line = json.dumps(row, default=str, ensure_ascii=False)
        length += len(line) + 1
        if length > limit:
            break
        lines.append(line)
    else:
        lines.append(f"(Rows: {len(lines) - 1})")
        return Result("\n".join(lines), cut=False, length=length)

    if len(lines) == 1:
        lines += [line[: limit - len(lines[0])], "(Cut here: this row was too long.)"]
    else:
        lines.append(
            f"(Cut here: there are more rows, but a result can have only {limit:,} "
            f"characters. Rows shown: {len(lines) - 1}.)"
        )

    start = time.perf_counter()
    at_least = False
    try:
        while length < measure_limit and (more := next(remaining, None)) is not None:
            length += len(json.dumps(more, default=str, ensure_ascii=False)) + 1
    except QueryFailed:
        at_least = True
    if length >= measure_limit:
        length, at_least = measure_limit, True
    measuring_ms = (time.perf_counter() - start) * 1000
    return Result("\n".join(lines), True, length, at_least, measuring_ms)


def _well_formed(given: Any) -> bool:
    return (
        isinstance(given, dict)
        and isinstance(given.get("abstained"), bool)
        and all(
            isinstance(given.get(key), list) and all(isinstance(x, str) for x in given[key])
            for key in ("answer", "evidence_ids")
        )
    )
