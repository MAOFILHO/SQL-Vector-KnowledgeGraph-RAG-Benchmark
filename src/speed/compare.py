"""Time the same questions on every engine and check that the answers agree."""

import statistics
import time
from collections.abc import Callable, Iterable, Iterator, Sequence
from dataclasses import dataclass
from typing import Literal, Protocol

from src.speed.engines import OutOfSpace, QueryTimeout, Style

# Stop repeating a query once its timed runs add up to this. `timed_queries` shows how many ran.
ENOUGH_SECONDS = 90
# Before that, each start is asked once without timing it, or until this much time has passed.
WARM_UP_SECONDS = 5

Status = Literal["finished", "timeout", "out of space", "skipped"]


class Answering(Protocol):
    @property
    def name(self) -> str: ...

    @property
    def styles(self) -> tuple[Style, ...]: ...

    def reached(self, style: Style, start: int, hops: int) -> int: ...


class AnswersDiffer(Exception):
    pass


@dataclass(frozen=True)
class Cell:
    """One engine, style and depth. There is a time only if every query finished."""

    engine: str
    style: Style
    hops: int
    status: Status
    median_ms: float | None = None
    slowest_ms: float | None = None
    timed_queries: int = 0
    failed_start: int | None = None
    error: str | None = None  # the full text from the engine


def compare(
    engines: Sequence[Answering],
    starts: Sequence[int],
    depths: Iterable[int],
    limit_seconds: float,
    clock: Callable[[], float] = time.perf_counter,
) -> Iterator[Cell]:
    """Yield each cell when it is ready. One query runs at a time.

    A style that hits a limit on an engine skips the deeper hops there.
    """
    stopped: set[tuple[str, Style]] = set()
    for hops in depths:
        answers: dict[int, dict[str, int]] = {start: {} for start in starts}
        for engine in engines:
            for style in engine.styles:
                if (engine.name, style) in stopped:
                    yield Cell(engine.name, style, hops, "skipped")
                    continue
                cell = _time(engine, style, starts, hops, limit_seconds, clock, answers)
                if cell.status != "finished":
                    stopped.add((engine.name, style))
                yield cell
        _check(answers, hops)


def _time(
    engine: Answering,
    style: Style,
    starts: Sequence[int],
    hops: int,
    limit_seconds: float,
    clock: Callable[[], float],
    answers: dict[int, dict[str, int]],
) -> Cell:
    def ask(start: int) -> float:
        begin = clock()
        answer = engine.reached(style, start, hops)
        seconds = clock() - begin
        if seconds > limit_seconds:
            raise QueryTimeout(f"Finished after {seconds:.1f} seconds, over the limit.")
        given = answers[start]
        label = f"{engine.name} ({style})"
        if given.setdefault(label, answer) != answer:
            raise AnswersDiffer(
                f"{label} gave two answers for {hops} hops from node {start}: "
                f"{given[label]:,} and {answer:,}"
            )
        return seconds

    times: list[float] = []
    start = starts[0]
    try:
        warm_up = 0.0
        for start in starts:
            warm_up += ask(start)
            if warm_up > WARM_UP_SECONDS:
                break
        for start in starts:
            times.append(ask(start))
            if sum(times) > ENOUGH_SECONDS:
                break
    except (QueryTimeout, OutOfSpace) as error:
        status: Status = "timeout" if isinstance(error, QueryTimeout) else "out of space"
        return Cell(engine.name, style, hops, status, failed_start=start, error=str(error))
    return Cell(
        engine.name,
        style,
        hops,
        "finished",
        median_ms=round(statistics.median(times) * 1000, 2),
        slowest_ms=round(max(times) * 1000, 2),
        timed_queries=len(times),
    )


def _check(answers: dict[int, dict[str, int]], hops: int) -> None:
    for start, given in answers.items():
        if len(set(given.values())) > 1:
            listed = "\n".join(f"  {name}: {answer:,}" for name, answer in given.items())
            raise AnswersDiffer(
                f"The engines disagree on how many nodes are within {hops} hops "
                f"from node {start}:\n{listed}"
            )
