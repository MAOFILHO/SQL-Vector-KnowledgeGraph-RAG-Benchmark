"""The router arm: the LLM first chooses engines, then answers with the tools of those engines.

With one engine, the second step sends exactly what the arm of that engine would send.
"""

import time
from collections import Counter
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import replace

from src.arms.arm import Answer, Arm, Routing, Tokens
from src.arms.kg import kg_arm
from src.arms.llm import LLM, Reply, Request, most_input_tokens
from src.arms.sql import sql_arm
from src.arms.vector import vector_arm
from src.config import Config, LLMConfig

ROUTING_PROMPT = """\
You choose the database engines for a question about one dataset of SEC filings. In the
next step the question is answered with the tools of those engines only, and with at most
3 tool calls for all engines together. Do not answer the question yourself.

Every engine holds the same facts: companies, insiders and their roles at companies,
filings, subsidiaries, and the text of 10-K reports.

sql: Postgres tables, for queries in SQL. It can search the 10-K text for words.
vector: short passages of 10-K text, and one sentence for each other fact. It finds the
  passages closest in meaning to a query, also when they use other words. It cannot
  count, or follow links.
kg: a Neo4j graph of companies, insiders, filings and subsidiaries, for queries in Cypher.
  It can search the 10-K text for words.

sql and kg also have ready-made tools that find a company by name, a shortest path between
two companies through shared directors, and all companies within some steps of a company.

Choose one engine if it is enough. Choose more if they each do a part of the work better.
Give your choice with the `choose_engines` tool.
"""

SEVERAL = """\
You can use several engines, and combine what they return in one answer. Each one holds the
whole dataset. The limit on tool calls is for all of them together."""
SHARED_TOOLS = """\
Tools whose names differ only in the engine at the start do the same, so one of them is enough."""


@contextmanager
def router_arm(config: Config, llm: LLM) -> Iterator["Router"]:
    """It has its own connections, as the same users and with the same limits as the other arms."""
    with (
        sql_arm(config, llm) as sql,
        vector_arm(config, llm) as vector,
        kg_arm(config, llm) as kg,
    ):
        yield Router([sql, vector, kg], llm, config.llm)


class Router:
    name = "router"

    def __init__(self, engines: Sequence[Arm], llm: LLM, config: LLMConfig) -> None:
        self._engines = {engine.name: engine for engine in engines}
        self._llm = llm
        self._config = config

    def answer(self, question: str) -> Answer:
        start = time.perf_counter()
        reply = self._llm.reply(self._routing_request(question))
        chosen = self._choice(reply)
        arm = self._with_engines(chosen or list(self._engines))
        ms = (time.perf_counter() - start) * 1000 - reply.waiting_ms

        answer = arm.answer(question)
        used = Tokens(reply.input_tokens, reply.output_tokens)
        return replace(
            answer,
            tokens=Tokens(answer.tokens.input + used.input, answer.tokens.output + used.output),
            total_ms=answer.total_ms + ms,
            api_waiting_ms=answer.api_waiting_ms + reply.waiting_ms,
            routing=Routing(chosen, used, ms),
        )

    def highest_tokens(self, question: str) -> list[Tokens]:
        """The choice, and then an answer with all engines, which has the longest requests."""
        routing = most_input_tokens(self._routing_request(question))
        return [
            Tokens(routing, self._config.max_output_tokens),
            *self._with_engines(list(self._engines)).highest_tokens(question),
        ]

    def _routing_request(self, question: str) -> Request:
        engines = {"type": "string", "enum": list(self._engines)}
        choose = {
            "name": "choose_engines",
            "description": "Choose the engines for this question.",
            "input_schema": {
                "type": "object",
                "properties": {"engines": {"type": "array", "items": engines, "minItems": 1}},
                "required": ["engines"],
            },
        }
        return Request(
            model=self._config.arm_model,
            effort=self._config.effort,
            max_output_tokens=self._config.max_output_tokens,
            system=ROUTING_PROMPT,
            messages=[{"role": "user", "content": question}],
            tools=[choose],
        )

    def _choice(self, reply: Reply) -> list[str]:
        """Always in the same order. Empty if the reply holds no valid choice."""
        if reply.stop_reason == "max_tokens":
            return []  # it is unfinished
        for block in reply.content:
            if block["type"] == "tool_use" and block["name"] == "choose_engines":
                given = block["input"].get("engines")
                if isinstance(given, list) and all(name in list(self._engines) for name in given):
                    return [name for name in self._engines if name in given]
        return []

    def _with_engines(self, names: Sequence[str]) -> Arm:
        """One arm with the schemas and tools of these engines."""
        engines = [self._engines[name] for name in names]
        if len(engines) == 1:
            return engines[0]
        uses = Counter(tool.name for engine in engines for tool in engine.tools)
        tools = [
            replace(tool, name=f"{engine.name}_{tool.name}") if uses[tool.name] > 1 else tool
            for engine in engines
            for tool in engine.tools
        ]
        intro = [SEVERAL, SHARED_TOOLS] if max(uses.values()) > 1 else [SEVERAL]
        schemas = [f"{engine.name}:\n{engine.schema}" for engine in engines]
        schema = "\n\n".join(["\n".join(intro), *schemas])
        return Arm(self.name, schema, tools, self._llm, self._config)
