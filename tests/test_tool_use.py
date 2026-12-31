"""Why text + links answers went wrong, on made-up answers."""

from src.arms.arm import Answer, Tokens, ToolCall
from src.attempts import Attempt, Question
from src.score.tool_use import Reason, ToolUse

QUESTIONS = [Question("x1", "?", ["1", "2"], "text + links")]
CANDIDATES = {"x1": {1, 2, 3}}


def call(name: str, query: str = "", failed: bool = False, cut: bool = False) -> ToolCall:
    return ToolCall(name, {"query": query}, "", cut, 1, False, failed, 1, 0)


def attempt(run: int, given: list[str], *calls: ToolCall) -> Attempt:
    answer = Answer(given, [], not given, Tokens(1, 1), 1, 1, "x", False, list(calls))
    return Attempt("x1", "sql", run, None, answer)


TOOLS = (call("find_company"), call("within_hops"))
OWN = call("run_sql", "... WHERE is_director")
OWN_ANY_ROLE = call("run_sql", "... FROM insider_links")


def use(*attempts: Attempt) -> ToolUse:
    return ToolUse(QUESTIONS, CANDIDATES, attempts, most_calls=3)


def test_each_incorrect_answer_has_one_reason() -> None:
    reasons = {
        Reason.OUTSIDE: attempt(1, ["1", "2", "9"], *TOOLS, call("run_sql", cut=True)),
        Reason.OUT_OF_CALLS_WITH_TOOLS: attempt(1, [], *TOOLS, call("run_sql", failed=True)),
        Reason.OUT_OF_CALLS: attempt(1, ["1"], OWN, OWN, call("run_sql", cut=True)),
        Reason.OTHER: attempt(1, ["1", "2", "3"], OWN),
    }
    for reason, made in reasons.items():
        assert use(made).reasons("sql") == {reason: 1}
    assert not use(attempt(1, ["0001", "2"], OWN)).reasons("sql")


def test_a_failed_call_with_calls_left_is_not_the_reason() -> None:
    assert use(attempt(1, ["1"], call("run_sql", failed=True))).reasons("sql") == {Reason.OTHER: 1}


def test_a_last_call_for_a_ready_made_tool_leaves_none_to_search() -> None:
    made = attempt(1, [], call("find_company"), OWN, call("within_hops"))
    assert use(made).reasons("sql") == {Reason.OUT_OF_CALLS_WITH_TOOLS: 1}


def test_an_answer_can_have_both_problems() -> None:
    both = attempt(1, ["9"], *TOOLS, call("run_sql", cut=True))
    assert use(both, attempt(2, ["9"], OWN)).both_problems("sql") == 1


def test_own_link_queries_count_only_without_the_tool_for_neighbours() -> None:
    found = use(
        attempt(1, ["1", "2"], *TOOLS, OWN_ANY_ROLE),
        attempt(2, ["1", "2"], call("find_company"), OWN_ANY_ROLE),
        attempt(3, ["1", "2"], OWN_ANY_ROLE, OWN),
    )
    assert found.own_link_queries("sql") == (1, 2)  # with a director filter, of all


def test_both_tools_leave_one_call() -> None:
    found = use(attempt(1, ["1", "2"], *TOOLS, OWN), attempt(2, [], *TOOLS), attempt(3, ["1"], OWN))
    assert found.used_both_tools("sql") == (1, 2)  # correct, of all


def test_solved_if_companies_outside_the_group_are_dropped() -> None:
    found = use(attempt(1, ["1", "2", "9"], OWN), attempt(2, ["1", "2"], OWN), attempt(3, [], OWN))
    assert found.solved("sql") == 0
    assert found.solved("sql", drop_outside=True) == 1
    missed = use(attempt(1, ["1", "9"], OWN), attempt(2, ["1", "2"], OWN), attempt(3, [], OWN))
    assert missed.solved("sql", drop_outside=True) == 0
