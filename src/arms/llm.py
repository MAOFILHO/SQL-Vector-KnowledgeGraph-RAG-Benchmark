"""What an arm needs from an LLM, and a fake one.

There is no real client yet. It comes with the spend tracking and the hard stop, so that no
paid call can happen before those exist.
"""

import json
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any, Protocol

# Messages and blocks have the shape of the Anthropic Messages API.
Block = dict[str, Any]


@dataclass(frozen=True)
class Request:
    model: str
    effort: str
    max_output_tokens: int
    system: str
    messages: list[dict[str, Any]]
    tools: list[dict[str, Any]]


@dataclass(frozen=True)
class Reply:
    content: list[Block]  # goes back to the LLM unchanged in the next request
    input_tokens: int
    output_tokens: int
    model: str  # the model that really answered
    stop_reason: str  # "max_tokens" if the reply was cut off at the limit


class LLM(Protocol):
    def reply(self, request: Request) -> Reply: ...


Step = Callable[[Request], list[Block]]


class FakeLLM:
    """Plays a fixed list of steps, one per request. Its token counts are rough guesses."""

    def __init__(self, steps: Sequence[Step]) -> None:
        self._steps = list(steps)
        self.requests: list[Request] = []

    def reply(self, request: Request) -> Reply:
        step = self._steps[len(self.requests)]
        content = step(request)
        stop = "max_tokens" if isinstance(step, stopped_at_the_limit) else "end_turn"
        self.requests.append(request)
        sent = json.dumps([request.system, request.messages, request.tools])
        return Reply(content, len(sent) // 4, len(json.dumps(content)) // 4, "fake", stop)


@dataclass(frozen=True)
class stopped_at_the_limit:
    """A fake step whose reply ended early, at the token limit."""

    content: list[Block]

    def __call__(self, request: Request) -> list[Block]:
        return self.content


def call_tool(name: str, arguments: dict[str, Any]) -> Step:
    """A fake step in which the LLM calls one tool."""
    return lambda request: [
        {
            "type": "tool_use",
            "id": f"fake_{len(request.messages)}_{name}",
            "name": name,
            "input": arguments,
        }
    ]
