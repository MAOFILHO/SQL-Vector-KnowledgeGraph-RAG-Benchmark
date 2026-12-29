"""Paid calls. The real LLM client, and the rules that every paid run of the arms follows.

Use `Claude` only inside a `PaidRun`. The judge sends batches, not single calls: it uses
`Spending.reserve` and `Spending.settle` itself.
"""

from collections.abc import Sequence
from decimal import Decimal
from pathlib import Path
from typing import Any, cast

import anthropic
import httpx2

from src.arms.arm import Tokens
from src.arms.llm import LLM, Reply, Request, most_input_tokens
from src.config import ROOT, Config
from src.estimate import cost_per_answer
from src.spending import (
    PaidCallsStopped,
    Part,
    Spending,
    SpendingLimitReached,
    cost,
    dollars,
)

KEY = "BENCH_ANTHROPIC_API_KEY"


class MissingKey(Exception):
    pass


class NotBilled(Exception):
    """The API refused the call, so it costs nothing."""


class CallLimitReached(PaidCallsStopped):
    pass


class EstimateTooHigh(PaidCallsStopped):
    pass


def read_key(path: Path = ROOT / ".env") -> str:
    """Only from the file. Environment variables are for Claude Code, which is billed differently."""
    lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
    for line in lines:
        name, _, value = line.partition("=")
        if name.strip() == KEY and (key := value.strip().strip("'\"")):
            return key
    raise MissingKey(f"No paid call is possible: {KEY} is not set in {path}")


class Claude:
    """The real LLM. It never repeats a call by itself, because each one must be paid for."""

    def __init__(self, key: str, http_client: httpx2.Client | None = None) -> None:
        self._client = anthropic.Anthropic(
            api_key=key,
            base_url="https://api.anthropic.com",
            max_retries=0,
            http_client=http_client,
        )

    def reply(self, request: Request) -> Reply:
        body: dict[str, Any] = {
            "model": request.model,
            "max_tokens": request.max_output_tokens,
            "inference_geo": "global",  # a workspace can default to "us", which costs 10% more
            "thinking": {"type": "adaptive"},
            "output_config": {"effort": request.effort},
            "system": request.system,
            "messages": request.messages,
            "tools": request.tools,
        }
        try:
            message = cast(anthropic.types.Message, self._client.messages.create(**body))
        except anthropic.APIStatusError as error:
            if error.status_code < 500 or error.status_code == 529:  # 529: too busy to start
                raise NotBilled(f"The API refused the call ({error.status_code}): {error}") from error
            raise
        usage = message.usage
        cached = (usage.cache_creation_input_tokens or 0) + (usage.cache_read_input_tokens or 0)
        return Reply(
            content=[block.to_dict(mode="json") for block in message.content],
            input_tokens=usage.input_tokens + cached,
            output_tokens=usage.output_tokens,
            model=message.model,
            stop_reason=message.stop_reason or "",
        )


class PaidRun:
    """The LLM of every arm in one run. Give it to `run_attempts` too, for the other checks."""

    def __init__(
        self, config: Config, spending: Spending, part: Part, llm: LLM, max_calls: int | None = None
    ) -> None:
        self._config = config
        self._spending = spending
        self._part = part
        self._llm = llm
        self._max_calls = max_calls
        self._calls = 0
        self._paid = Decimal(0)
        self._answer_paid = Decimal(0)  # for the answer in progress

    def reply(self, request: Request) -> Reply:
        """One paid call, if its highest possible cost fits in what is left."""
        if self._calls == self._max_calls:
            raise CallLimitReached(f"Stopped after the number of calls that was asked for. {self.report()}")
        highest = Tokens(most_input_tokens(request), request.max_output_tokens)
        reservation = self._spending.reserve(self._part, request.model, [highest])
        try:
            reply = self._llm.reply(request)
        except NotBilled:
            self._spending.settle(reservation, [])
            raise
        billed = Tokens(reply.input_tokens, reply.output_tokens)
        usd = self._spending.settle(reservation, [billed])
        self._calls += 1
        self._paid += usd
        self._answer_paid += usd
        return reply

    def check_run(self, answers: int) -> None:
        """Before a run: compare its expected cost with the money left."""
        each, _ = cost_per_answer(self._config, self._spending)
        expected, left = each * answers, self._spending.left()
        if answers and expected > left:
            raise EstimateTooHigh(
                f"The {self._part} did not start. Its {answers} answers are expected to cost "
                f"{dollars(expected)}, but {dollars(left)} is left. Ask the owner: raise "
                "max_spend_usd in config.yaml, or make the run smaller."
            )

    def check_group(self, question_id: str, highest: Sequence[Sequence[Tokens]]) -> None:
        """Before the arms answer one question: check that all of them can finish."""
        usd, left = self.highest_cost(highest), self._spending.left()
        if usd > left:
            raise SpendingLimitReached(
                f"The spending limit stops the {self._part} before question {question_id}. Its "
                f"{len(highest)} missing answers could cost up to {dollars(usd)}, and "
                f"{dollars(left)} is left. Every question before it has an answer from every arm."
            )

    def highest_cost(self, answers: Sequence[Sequence[Tokens]]) -> Decimal:
        model = self._config.llm.arm_model
        calls = (cost(self._spending.config, model, call) for answer in answers for call in answer)
        return sum(calls, Decimal(0))

    def start_answer(self) -> None:
        self._answer_paid = Decimal(0)

    def finish_answer(self) -> None:
        """Count a saved answer and its real cost, for the next estimate."""
        self._spending.record_answer(self._part, self._config.llm.arm_model, self._answer_paid)

    def report(self) -> str:
        if not self._calls:
            return "No paid calls were made."
        return (
            f"This run made {self._calls} paid calls for {dollars(self._paid)}: "
            f"${self._paid / self._calls:.4f} per call. Spent on the whole project: "
            f"{dollars(self._spending.spent())}. `make estimate` shows what the rest should cost."
        )
