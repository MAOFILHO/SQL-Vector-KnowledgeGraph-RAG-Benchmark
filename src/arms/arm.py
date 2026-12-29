"""What all arms share: the answer they give, and the loop between the LLM and the tools."""

import json
import time
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from typing import Any

from src.arms.llm import LLM, Block, Request
from src.config import LLMConfig


class QueryFailed(Exception):
    """The LLM's query did not work. The message goes back to the LLM."""


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    input_schema: dict[str, Any]
    run: Callable[[dict[str, Any]], str]


@dataclass(frozen=True)
class Tokens:
    input: int
    output: int


@dataclass(frozen=True)
class ToolCall:
    name: str
    arguments: dict[str, Any]
    result: str
    failed: bool
    ms: float  # the query and reading its rows, on this side of the connection


@dataclass(frozen=True)
class Answer:
    answer: list[str]  # empty but not abstained: the arm never gave a final answer
    evidence_ids: list[str]
    abstained: bool
    tokens: Tokens
    db_ms: float
    total_ms: float
    model: str
    calls: list[ToolCall]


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


class Arm:
    def __init__(
        self, name: str, schema: str, tools: Sequence[Tool], llm: LLM, config: LLMConfig
    ) -> None:
        self.name = name
        self._system = f"{config.answer_prompt}\n{schema}"
        self._tools = {tool.name: tool for tool in tools}
        self._llm = llm
        self._config = config

    def answer(self, question: str) -> Answer:
        start = time.perf_counter()
        messages: list[dict[str, Any]] = [{"role": "user", "content": question}]
        calls: list[ToolCall] = []
        input_tokens = output_tokens = 0
        given: dict[str, Any] = {"answer": [], "evidence_ids": [], "abstained": False}

        # One reply for each call, and one for the final answer.
        for _ in range(self._config.max_tool_calls + 1):
            reply = self._llm.reply(self._request(messages))
            input_tokens += reply.input_tokens
            output_tokens += reply.output_tokens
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

        return Answer(
            answer=[] if given["abstained"] else given["answer"],
            evidence_ids=given["evidence_ids"],
            abstained=given["abstained"],
            tokens=Tokens(input_tokens, output_tokens),
            db_ms=sum(call.ms for call in calls),
            total_ms=(time.perf_counter() - start) * 1000,
            model=reply.model,
            calls=calls,
        )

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
            result, failed = str(error), True
        return ToolCall(name, arguments, result, failed, (time.perf_counter() - start) * 1000)


def format_rows(columns: Sequence[str], rows: Iterable[Sequence[Any]], limit: int) -> str:
    """One JSON list per line, below the column names. Stops reading rows at the limit."""
    lines = [json.dumps(columns)]
    size = len(lines[0])
    for row in rows:
        line = json.dumps(row, default=str, ensure_ascii=False)
        size += len(line) + 1
        if size > limit and len(lines) == 1:
            lines += [line[: limit - len(lines[0])], "(Cut here: this row was too long.)"]
            break
        if size > limit:
            lines.append(
                f"(Cut here: there are more rows, but a result can have only {limit:,} "
                f"characters. Rows shown: {len(lines) - 1}.)"
            )
            break
        lines.append(line)
    else:
        lines.append(f"(Rows: {len(lines) - 1})")
    return "\n".join(lines)


def _well_formed(given: Any) -> bool:
    return (
        isinstance(given, dict)
        and isinstance(given.get("abstained"), bool)
        and all(
            isinstance(given.get(key), list) and all(isinstance(x, str) for x in given[key])
            for key in ("answer", "evidence_ids")
        )
    )
