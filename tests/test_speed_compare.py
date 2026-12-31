"""The timing rules, with fake engines and a fake clock. The real ones: test_speed_engines.py."""

from collections.abc import Callable

import pytest

from src.speed.compare import AnswersDiffer, Cell, compare
from src.speed.engines import STYLES, OutOfSpace, QueryTimeout, Style

LIMIT = 60.0
STARTS = [1, 2, 3]


class FakeEngine:
    """Each query takes `seconds(style, start, hops)` on the shared clock."""

    styles: tuple[Style, ...] = STYLES

    def __init__(self, name: str, clock: "FakeClock") -> None:
        self.name = name
        self.clock = clock
        self.seconds: Callable[[Style, int, int], float] = lambda style, start, hops: 0.001
        self.answer: Callable[[int, int], int] = lambda start, hops: start * 10 + hops
        self.error: Callable[[Style, int], Exception | None] = lambda style, hops: None
        self.asked: list[tuple[Style, int, int]] = []

    def reached(self, style: Style, start: int, hops: int) -> int:
        self.asked.append((style, start, hops))
        self.clock.now += self.seconds(style, start, hops)
        if error := self.error(style, hops):
            raise error
        return self.answer(start, hops)


class FakeClock:
    now = 0.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock()


@pytest.fixture
def sql(clock: FakeClock) -> FakeEngine:
    return FakeEngine("sql", clock)


@pytest.fixture
def graph(clock: FakeClock) -> FakeEngine:
    return FakeEngine("graph", clock)


def run(*engines: FakeEngine, hops: int = 6) -> dict[tuple[str, Style, int], Cell]:
    cells = compare(engines, STARTS, range(1, hops + 1), LIMIT, clock=engines[0].clock)
    return {(cell.engine, cell.style, cell.hops): cell for cell in cells}


def test_every_engine_style_and_depth_is_reported(sql: FakeEngine, graph: FakeEngine) -> None:
    cells = run(sql, graph)
    assert len(cells) == 2 * 2 * 6
    assert {cell.status for cell in cells.values()} == {"finished"}


def test_a_style_that_only_one_engine_has_is_timed_and_checked_too(
    sql: FakeEngine, graph: FakeEngine
) -> None:
    sql.styles = (*STYLES, "traversal")
    cells = run(sql, graph, hops=1)
    assert ("sql", "traversal", 1) in cells and ("graph", "traversal", 1) not in cells
    answers = iter([11, 21, 31] * 4 + [99] * 6)  # the third style gives other counts
    sql.answer = lambda start, hops: next(answers)
    with pytest.raises(AnswersDiffer, match=r"(?s)sql \(traversal\): 99.*graph"):
        run(sql, graph, hops=1)


def test_median_and_slowest_leave_out_the_warm_up(sql: FakeEngine) -> None:
    durations = iter([50.0, 0.004, 0.001, 0.009])  # a slow first query ends the warm-up
    sql.seconds = lambda style, start, hops: next(durations, 0.001)
    cell = run(sql, hops=1)["sql", "simple", 1]
    assert (cell.median_ms, cell.slowest_ms, cell.timed_queries) == (4.0, 9.0, 3)


def test_warm_up_uses_every_start_unless_that_is_slow(sql: FakeEngine) -> None:
    sql.seconds = lambda style, start, hops: 0.001 if hops == 1 else 6.0
    run(sql, hops=2)
    simple = [(start, hops) for style, start, hops in sql.asked if style == "simple"]
    assert simple == [(s, 1) for s in STARTS * 2] + [(1, 2)] + [(s, 2) for s in STARTS]


def test_timeout_has_no_time_and_only_that_style_skips_deeper_hops(
    sql: FakeEngine, graph: FakeEngine
) -> None:
    sql.error = lambda style, hops: (
        QueryTimeout() if style == "simple" and hops >= 3 else None
    )
    cells = run(sql, graph)
    assert [cells["sql", "simple", hops].status for hops in range(1, 7)] == [
        "finished", "finished", "timeout", "skipped", "skipped", "skipped",
    ]  # fmt: skip
    assert cells["sql", "simple", 3].median_ms is None
    assert cells["sql", "simple", 3].slowest_ms is None
    assert not [query for query in sql.asked if query[0] == "simple" and query[2] > 3]
    assert cells["sql", "optimised", 6].status == cells["graph", "simple", 6].status == "finished"


def test_a_query_that_finishes_after_the_limit_is_a_timeout(sql: FakeEngine) -> None:
    sql.seconds = lambda style, start, hops: 61.0 if start == 3 else 0.001
    assert run(sql, hops=1)["sql", "simple", 1].status == "timeout"


def test_running_out_of_space_is_not_called_a_timeout(sql: FakeEngine) -> None:
    sql.error = lambda style, hops: OutOfSpace() if hops == 2 else None
    cells = run(sql, hops=3)
    assert [cells["sql", "simple", hops].status for hops in (1, 2, 3)] == [
        "finished", "out of space", "skipped",
    ]  # fmt: skip


def test_slow_queries_are_repeated_less_often_and_the_number_is_reported(sql: FakeEngine) -> None:
    sql.seconds = lambda style, start, hops: 50.0
    cell = run(sql, hops=1)["sql", "simple", 1]
    assert (cell.status, cell.timed_queries) == ("finished", 2)


def test_different_answers_stop_the_run(sql: FakeEngine, graph: FakeEngine) -> None:
    graph.answer = lambda start, hops: 999 if (start, hops) == (2, 4) else start * 10 + hops
    with pytest.raises(AnswersDiffer, match=r"(?s)4 hops from node 2.*sql.*24.*graph.*999"):
        run(sql, graph)


def test_an_engine_that_contradicts_itself_stops_the_run(sql: FakeEngine) -> None:
    # The first round is the warm-up, the second one is timed.
    answers = iter([11, 21, 31, 11, 99])
    sql.answer = lambda start, hops: next(answers)
    with pytest.raises(AnswersDiffer, match=r"(?s)node 2.*21.*99"):
        run(sql, hops=1)


def test_answers_given_before_a_timeout_are_compared_too(
    sql: FakeEngine, graph: FakeEngine
) -> None:
    graph.answer = lambda start, hops: 999 if start == 1 else start * 10 + hops
    graph.seconds = lambda style, start, hops: 61.0 if start == 3 else 0.001
    with pytest.raises(AnswersDiffer):
        run(sql, graph, hops=1)


def test_other_errors_are_not_hidden(sql: FakeEngine) -> None:
    sql.error = lambda style, hops: RuntimeError("lost connection")
    with pytest.raises(RuntimeError, match="lost connection"):
        run(sql)


def test_a_failed_query_keeps_its_start_and_its_full_error_text(sql: FakeEngine) -> None:
    sql.error = lambda style, hops: OutOfSpace("disk limit\nDETAIL: 3GB") if hops == 2 else None
    cells = run(sql, hops=3)
    failed = cells["sql", "simple", 2]
    assert (failed.error, failed.failed_start) == ("disk limit\nDETAIL: 3GB", 1)
    assert cells["sql", "simple", 1].error is None
    assert cells["sql", "simple", 3].error is None
