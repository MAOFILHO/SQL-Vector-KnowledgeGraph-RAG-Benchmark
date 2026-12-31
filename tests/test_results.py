"""`make score`, on a small made-up test run."""

from collections.abc import Sequence

import pytest

from src.arms.arm import Answer, Tokens, ToolCall
from src.attempts import Attempt, Question
from src.gold.network import Network
from src.gold.records import Records
from src.held_out import HeldOut, NotReady
from src.load.normalise import Facts
from src.score.correct import Scorer
from src.score.judge import Verdict
from src.score import results
from src.score.results import (
    ARMS,
    COMPARISONS,
    Comparison,
    Judged,
    conclusions,
    show_results,
)
from src.score.second_check import Agreement

# The multi-hop path is a real one: the worked example of SPEC section 5.
LOOKUPS = [Question(f"l{n}", "?", [str(n)], "lookup") for n in range(1, 9)]
OTHERS = [
    Question("t1", "?", ["7"], "totals"),
    Question("h1", "?", ["936468", "0", "3570"], "multi-hop"),
    Question("m1", "?", [], "meaning"),
    Question("x1", "?", ["1", "2", "3"], "text + links"),
    Question("n1", "?", [], "no-answer"),
]
HELD = HeldOut([*LOOKUPS, *OTHERS], [], {"h1": 2}, {})
EFFORT = {arm: {"load_seconds": 4.2, "storage_bytes": 69_000_000} for arm in ARMS[:3]}


def call(cut: bool) -> ToolCall:
    return ToolCall("t", {}, "", cut, 1, False, False, 1, 0)


def attempt(question_id: str, arm: str, run: int, *given: str, cut_off: bool = False) -> Attempt:
    """Without an answer, the arm abstained. The saved `correct` is wrong on purpose."""
    abstained = not given and not cut_off
    calls = [call(arm == "vector"), call(False)]
    answer = Answer(list(given), [], abstained, Tokens(300, 20), 5, 10, "x", cut_off, calls)
    return Attempt(question_id, arm, run, False, answer, "0.002")




def made_run(*changed: Attempt) -> list[Attempt]:
    """Every arm abstains every time, except for what is given."""
    given = {(a.question_id, a.arm, a.run): a for a in changed}
    keys = [(q.question_id, arm, run) for q in HELD.questions for arm in ARMS for run in (1, 2, 3)]
    return [given.get(key) or attempt(*key) for key in keys]




def judged(right: Sequence[tuple[str, int]] = (), proven: bool = False, agreed: int = 15) -> Judged:
    """The judge accepts only these answers: (arm, run)."""
    verdicts = {
        ("m1", arm, run): Verdict(
            "id", "m1", arm, run, False, "x", 1, 1,
            (arm, run) in right, proven if (arm, run) in right else None, "", "", "x",
        )
        for arm in ARMS
        for run in (1, 2, 3)
    }
    return Judged(verdicts, Agreement(agreed, []))


@pytest.fixture(scope="module")
def scorer(facts: Facts) -> Scorer:
    return Scorer(Network(Records(facts)))


def shown(
    scorer: Scorer,
    capsys: pytest.CaptureFixture[str],
    main: Sequence[Attempt],
    meaning: Judged | str | None = None,
    extra: Sequence[Attempt] = (),
) -> dict[str, list[str]]:
    """The rows of each part, by the first words of its title."""
    show_results(HELD, 3, main, extra, scorer, EFFORT, meaning or judged())
    parts: dict[str, list[str]] = {}
    title = ""
    for line in capsys.readouterr().out.splitlines():
        if line[:5].isupper():
            title = line.split(":")[0].split(",")[0]
        elif line.strip():
            parts.setdefault(title, []).append(" ".join(line.split()))
    return parts


def right_lookups(arm: str, count: int, runs: Sequence[int] = (1, 2, 3)) -> list[Attempt]:
    return [attempt(f"l{n}", arm, run, str(n)) for n in range(1, count + 1) for run in runs]


def test_a_question_is_solved_with_2_of_3_runs(
    scorer: Scorer, capsys: pytest.CaptureFixture[str]
) -> None:
    main = made_run(*right_lookups("sql", 3, runs=(1, 3)), *right_lookups("kg", 5, runs=(2,)))
    row = next(r for r in shown(scorer, capsys, main)["QUESTIONS SOLVED"] if r.startswith("lookup"))
    assert row.startswith("lookup 3 of 8 (") and row.count("0 of 8 (0-0%)") == 3


def test_an_8_0_split_wins_and_a_6_0_split_does_not(
    scorer: Scorer, capsys: pytest.CaptureFixture[str]
) -> None:
    title = "THE SIX PLANNED COMPARISONS"
    rows = shown(scorer, capsys, made_run(*right_lookups("kg", 8)))[title]
    assert "lookup sql vs kg sql 0, kg 8 0.0078 kg is better" in rows
    rows = shown(scorer, capsys, made_run(*right_lookups("sql", 6)))[title]
    assert "lookup sql vs kg sql 6, kg 0 0.0312 no clear difference" in rows
    assert sum("no clear difference" in row for row in rows) == 6


def test_the_six_comparisons_are_those_of_the_spec_and_need_all_six() -> None:
    assert COMPARISONS == {
        "lookup": ("sql", "kg"),
        "totals": ("sql", "kg"),
        "multi-hop": ("kg", "sql"),
        "meaning": ("vector", "sql"),
        "text + links": ("router", "kg"),
        "no-answer": ("vector", "kg"),
    }
    with pytest.raises(ValueError, match="all six"):
        conclusions([Comparison("lookup", "sql", "kg", 8, 0)] * 5)


def test_format_errors_are_counted_apart_and_do_not_change_the_score(
    scorer: Scorer, capsys: pytest.CaptureFixture[str]
) -> None:
    unclear = [attempt("t1", "sql", run, "7 directors") for run in (1, 2, 3)]
    wrong = [attempt("t1", "kg", run, "8") for run in (1, 2, 3)]
    parts = shown(scorer, capsys, made_run(*unclear, *wrong))
    assert next(r for r in parts["QUESTIONS SOLVED"] if r.startswith("totals")).count("0 of 1") == 4
    happened = parts["WHAT HAPPENED TO EACH ANSWER"]
    assert "wrong but confident 3 0 3 0" in happened
    assert "format error only 3 0 0 0" in happened


def test_a_cut_off_reply_is_never_an_ordinary_wrong_answer(
    scorer: Scorer, capsys: pytest.CaptureFixture[str]
) -> None:
    main = made_run(*[attempt("l1", "router", run, cut_off=True) for run in (1, 2)])
    happened = shown(scorer, capsys, main)["WHAT HAPPENED TO EACH ANSWER"]
    assert "reply cut off 0 0 0 2" in happened and "wrong but confident 0 0 0 0" in happened


def test_companies_depth_and_cut_results_are_shown_for_each_arm(
    scorer: Scorer, capsys: pytest.CaptureFixture[str]
) -> None:
    parts = shown(scorer, capsys, made_run(attempt("x1", "kg", 1, "1", "2", "9")))
    companies = parts["COMPANIES IN THE TEXT + LINKS ANSWERS"]
    assert {"right 0 0 2 0", "missed 9 9 7 9", "wrongly added 0 0 1 0"} <= set(companies)
    assert "2 board hops 0 of 1 0 of 1 0 of 1 0 of 1" in parts["MULTI-HOP QUESTIONS SOLVED"]
    cuts = parts["QUERY RESULTS CUT AT THE CHARACTER LIMIT"]
    assert "lookup 0 of 48 24 of 48 0 of 48 0 of 48" in cuts
    assert "totals 0 of 6 3 of 6 0 of 6 0 of 6" in cuts


def test_time_tokens_cost_and_build_effort_are_shown(
    scorer: Scorer, capsys: pytest.CaptureFixture[str]
) -> None:
    parts = shown(scorer, capsys, made_run())
    assert "all of these 10 ms 10 ms 10 ms 10 ms" in parts["TOTAL TIME"]
    assert "all of these 5 ms 5 ms 5 ms 5 ms" in parts["DATABASE TIME"]
    assert "lookup 300 300 300 300" in parts["TOKENS IN"]
    assert "lookup 20 20 20 20" in parts["TOKENS OUT"]
    assert "Paid, all of these $0.08 $0.08 $0.08 $0.08" in parts["COST OF ONE ANSWER"]
    [effort] = [rows for title, rows in parts.items() if title.startswith("BUILD EFFORT")]
    assert "Load time 4 s 4 s 4 s" in effort and "Storage 69 MB 69 MB 69 MB" in effort


def answered_meaning() -> list[Attempt]:
    return [attempt("m1", arm, run, "Rain.") for arm in ARMS for run in (1, 2, 3)]


def test_correct_and_correct_with_proof_are_two_numbers(
    scorer: Scorer, capsys: pytest.CaptureFixture[str]
) -> None:
    accepted = [("vector", 1), ("vector", 2), ("sql", 3)]
    for proven in (True, False):
        meaning = judged(accepted, proven)
        rows = shown(scorer, capsys, made_run(*answered_meaning()), meaning)["QUESTIONS SOLVED"]
        [main] = [row for row in rows if row.startswith("meaning")]
        [with_proof] = [row for row in rows if row.startswith("correct with proof")]
        assert main == "meaning 0 of 1 (0-0%) 1 of 1 (100-100%) 0 of 1 (0-0%) 0 of 1 (0-0%)"
        assert ("1 of 1" in with_proof) == proven


def test_nothing_about_meaning_shows_before_the_second_check(
    scorer: Scorer, capsys: pytest.CaptureFixture[str]
) -> None:
    """The whole output is the same, whatever happened in the meaning questions."""
    texts = []
    for main in (made_run(), made_run(*answered_meaning())):
        show_results(HELD, 3, main, [], scorer, EFFORT, "score 15 answers first.")
        texts.append(capsys.readouterr().out)
    assert texts[0] == texts[1]
    assert "MEANING RESULTS ARE HIDDEN: score 15 answers first." in texts[0]
    for line in texts[0].splitlines():
        if line.startswith(("meaning", "Average")):
            assert line.endswith("hidden") and "%" not in line
    assert "is better" not in texts[0] and "no clear difference" not in texts[0]


def test_low_agreement_gives_a_warning(scorer: Scorer, capsys: pytest.CaptureFixture[str]) -> None:
    for agreed, warned in ((13, False), (12, True)):
        show_results(HELD, 3, made_run(), [], scorer, EFFORT, judged(agreed=agreed))
        out = capsys.readouterr().out
        assert f"agrees with the owner on {agreed} of 15" in out
        assert ("The meaning scores are not reliable" in out) == warned
        rows = [line for line in out.splitlines() if line.startswith(("meaning  ", "  correct with"))]
        # score, proof, comparison and wrong answers. The cuts, time, tokens and cost need no judge
        assert sum(row.endswith("not reliable") for row in rows) == (4 if warned else 0)
        assert ("holds not reliable scores" in out) == warned


def test_a_bare_id_changes_only_the_extra_analysis(
    scorer: Scorer, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    given = [attempt("m1", "sql", run, "103872") for run in (1, 2, 3)]
    given += [attempt("m1", "kg", run, "99") for run in (1, 2, 3)]
    title = "EXTRA ANALYSIS"
    before = shown(scorer, capsys, made_run(*given))
    monkeypatch.setattr(results, "COMPANY_ASKED", {"m1": "103872"})
    after = shown(scorer, capsys, made_run(*given))
    rows = after.pop(title)
    assert "m1 3 0 3 0" in rows
    assert "main score" + " 0 of 1 (0-0%)" * 4 in rows
    assert "if the ID counted 1 of 1 (100-100%)" + " 0 of 1 (0-0%)" * 3 in rows
    before.pop(title)
    assert after == before


def test_the_extra_test_stands_beside_the_main_results_and_changes_nothing(
    scorer: Scorer, capsys: pytest.CaptureFixture[str]
) -> None:
    main = made_run(*[attempt("x1", "sql", run, "1", "2", "3") for run in (1, 2, 3)])
    without = shown(scorer, capsys, main)
    extra = [
        attempt(id_, f"{arm}-no-templates", run, *(["1", "2", "3"] if arm == "kg" else []))
        for id_ in ("h1", "x1")
        for arm in ("sql", "kg")
        for run in (1, 2, 3)
    ]
    with_extra = shown(scorer, capsys, main, extra=extra)
    title = "EXTRA TEST"
    assert without.pop(title) == ["Not complete yet: 12 of 12 answers are missing."]
    rows = with_extra.pop(title)
    assert with_extra == without  # the six comparisons too
    assert rows[rows.index("text + links sql sql-no-templates kg kg-no-templates") + 1] == (
        "questions solved 1 of 1 (100-100%) 0 of 1 (0-0%) 0 of 1 (0-0%) 1 of 1 (100-100%)"
    )
    assert not any("better" in row or "p-value" in row for row in rows)


def test_there_is_no_table_before_the_test_run_is_complete(scorer: Scorer) -> None:
    with pytest.raises(NotReady, match="1 of 156 answers are missing"):
        show_results(HELD, 3, made_run()[:-1], [], scorer, EFFORT, judged())
