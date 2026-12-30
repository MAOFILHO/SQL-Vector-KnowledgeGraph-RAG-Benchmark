"""The tuning command, with fake LLMs. It must never open the test questions.

tests/test_arms.py runs it on real engines.
"""

import subprocess
import sys
from collections import Counter
from collections.abc import Iterator
from contextlib import contextmanager
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from src import tune
from src.arms.arm import Arm, Result, Tokens, Tool
from src.arms.llm import LLM, Request
from src.arms.router import Router
from src.attempts import Attempts
from src.config import ROOT, Config, load_config
from src.development import development_questions
from src.paid import CallLimitReached, PaidRun
from src.spending import Part, Spending, SpendingLimitReached
from src.tune import PretendLLM, limited, parse, run, saved_file
from tests.hidden_files import HiddenFileOpened, hidden_files_closed

CONFIG = load_config()


class Counting:
    def __init__(self, llm: LLM) -> None:
        self.llm = llm
        self.requests: list[Request] = []

    def reply(self, request: Request) -> Any:
        self.requests.append(request)
        return self.llm.reply(request)


@contextmanager
def fake_arms(config: Config, llm: LLM) -> Iterator[list[Any]]:
    def arm(engine: str, tool: str) -> Arm:
        rows = Result("rows", cut=False, length=4)
        return Arm(engine, "", [Tool(tool, "", {"type": "object"}, lambda _: rows)], llm, config.llm)

    arms = [arm("sql", "run_sql"), arm("vector", "search"), arm("kg", "run_cypher")]
    yield [*arms, Router(arms, llm, config.llm)]


@pytest.fixture(autouse=True)
def no_databases(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(tune, "open_arms", fake_arms)


def test_it_asks_every_arm_every_development_question_and_shows_the_scores(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = tmp_path / "tuning.jsonl"
    with hidden_files_closed():
        run(CONFIG, path, PretendLLM(development_questions()))
    saved = Attempts(path).all()
    assert Counter(a.arm for a in saved) == dict.fromkeys(("sql", "vector", "kg", "router"), 28)
    assert {a.correct for a in saved if "meaning" in a.question_id} == {None}
    out = " ".join(capsys.readouterr().out.split())
    # The pretend LLM is right on 2 of every 4 questions, and abstains on 1.
    assert "lookup 2 of 4 2 of 4 2 of 4 2 of 4" in out
    assert "multi-hop 2 of 4 2 of 4 2 of 4 2 of 4" in out
    assert "no-answer 3 of 4 3 of 4 3 of 4 3 of 4" in out
    assert "meaning not scored" in out
    assert "Average of the types 55% 55% 55% 55%" in out


def test_scoring_again_makes_no_llm_calls_and_gives_the_same_scores(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path, llm = tmp_path / "tuning.jsonl", Counting(PretendLLM(development_questions()))
    run(CONFIG, path, llm)
    first, calls = capsys.readouterr().out, len(llm.requests)
    run(CONFIG, path, llm)
    second = capsys.readouterr().out
    run(CONFIG, path, None)  # `--score`: no LLM and no databases
    third = capsys.readouterr().out
    assert len(llm.requests) == calls > 0
    tables = [out[out.index("Development score") :] for out in (first, second, third)]
    assert tables[0] == tables[1] == tables[2]


def test_a_paid_run_that_stops_shows_the_scores_so_far(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    llm = Counting(PretendLLM(development_questions()))  # stands in for the real one
    spending = Spending(tmp_path / "spending.jsonl", CONFIG.spending)
    paid = PaidRun(CONFIG, spending, Part.TUNING, llm, max_calls=10)
    with pytest.raises(CallLimitReached, match="10 paid calls"):
        run(CONFIG, tmp_path / "attempts/round.jsonl", paid, paid)
    assert len(llm.requests) == 10
    assert "Questions answered" in capsys.readouterr().out
    assert spending.spent() > 0


def test_a_paid_run_can_ask_only_some_questions(tmp_path: Path) -> None:
    ids = ["dev-lookup-01", "dev-text-links-01"]
    llm = Counting(PretendLLM(development_questions()))
    spending = Spending(tmp_path / "spending.jsonl", CONFIG.spending)
    paid = PaidRun(CONFIG, spending, Part.TUNING, llm)
    path = tmp_path / "attempts/round.jsonl"
    run(CONFIG, path, paid, paid, ids)
    assert Counter(a.question_id for a in Attempts(path).all()) == dict.fromkeys(ids, 4)


def test_one_run_can_have_a_lower_limit_that_counts_from_what_is_spent(tmp_path: Path) -> None:
    before = Spending(tmp_path / "spending.jsonl", CONFIG.spending)
    before.settle(before.reserve(Part.TUNING, CONFIG.llm.arm_model, [Tokens(0, 2_000_000)]),
                  [Tokens(0, 2_000_000)])  # $1.00
    config = limited(CONFIG, before, Decimal("0.10"))
    assert config.spending.max_spend_usd == Decimal("1.10")
    # $1.50 is for all tuning together, so $0.50 of it is left.
    for most in (Decimal(50), None):
        assert limited(CONFIG, before, most).spending.max_spend_usd == Decimal("1.50")

    llm = Counting(PretendLLM(development_questions()))
    paid = PaidRun(config, Spending(tmp_path / "spending.jsonl", config.spending), Part.TUNING, llm)
    with pytest.raises(SpendingLimitReached):  # the four answers could cost more than $0.10
        run(config, tmp_path / "attempts/round.jsonl", paid, paid)
    assert llm.requests == []


def test_tuning_never_uses_money_that_the_test_runs_and_the_judge_need(tmp_path: Path) -> None:
    spending = Spending(tmp_path / "spending.jsonl", CONFIG.spending)
    spending.record_answer(Part.TUNING, CONFIG.llm.arm_model, Decimal("0.004"))
    # 2,040 test answers at $0.004 and 320 judge calls at $0.0045 are set aside: $9.60 of $10.
    assert limited(CONFIG, spending, None).spending.max_spend_usd == Decimal("0.40")
    spending.record_answer(Part.TUNING, CONFIG.llm.arm_model, Decimal("0.006"))  # average $0.005
    with pytest.raises(SpendingLimitReached, match="No money is left for tuning"):
        limited(CONFIG, spending, Decimal("0.01"))


def test_the_vector_check_is_kept_apart_from_tuning(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    limits = []

    @contextmanager
    def fake_vector(config: Config, llm: LLM) -> Iterator[Arm]:
        limits.append(config.llm.max_result_characters)
        with fake_arms(config, llm) as arms:
            yield arms[1]

    monkeypatch.setattr(tune, "vector_arm", fake_vector)
    spending = Spending(tmp_path / "spending.jsonl", CONFIG.spending)
    llm = PretendLLM(development_questions())
    paid = tune.OneArmRun(CONFIG, spending, Part.VECTOR_CHECK, llm)
    path = tmp_path / "check.jsonl"
    run(CONFIG, path, paid, paid, check=True)
    saved = Attempts(path).all()
    assert limits == [24_000] and CONFIG.llm.max_result_characters == 12_000
    assert Counter(a.arm for a in saved) == {"vector-24000": 16}
    assert not [a for a in saved if "meaning" in a.question_id or "no-answer" in a.question_id]
    assert spending.spent(Part.VECTOR_CHECK) > 0 == spending.spent(Part.TUNING)
    check = saved_file(parse(["--paid", "--round", "2", "--vector-check"]))
    assert (check.parent.name, check.name) == ("checks", "vector-24000-round-2.jsonl")


def test_without_a_flag_it_is_free_and_paid_rounds_have_their_own_files() -> None:
    assert not parse([]).paid
    assert saved_file(parse([])).name == "tuning-fake.jsonl"
    assert saved_file(parse(["--paid", "--round", "2"])).name == "tuning-round-2.jsonl"
    assert saved_file(parse(["--score", "--round", "2"])).name == "tuning-round-2.jsonl"
    for wrong in (
        ["--paid"],
        ["--round", "1"],
        ["--calls", "10"],
        ["--paid", "--score", "--round", "1"],
        ["--paid", "--round", "0"],
        ["--paid", "--round", "1", "--calls", "-1"],  # it would never be reached
        ["--most-usd", "0.60"],
        ["--vector-check"],
        ["--paid", "--round", "1", "--most-usd", "0"],
        ["--paid", "--round", "1", "--most-usd", "NaN"],
        ["--questions", "dev-lookup-01"],
        ["--paid", "--round", "1", "--questions", "dev-lookup-99"],
    ):
        with pytest.raises(SystemExit):
            parse(wrong)


# --- the test questions stay hidden ---


def test_the_guard_notices_a_hidden_file_however_it_is_opened(tmp_path: Path) -> None:
    """With files of the same names, so that this test does not open the real ones either."""
    for name in ("test.jsonl", "questions.csv"):
        hidden = tmp_path / name
        hidden.write_text("{}")
        link = tmp_path / f"link-to-{name}"
        link.symlink_to(hidden)
        for path in (hidden, link):
            with pytest.raises(HiddenFileOpened), hidden_files_closed():
                path.read_text()
        with pytest.raises(HiddenFileOpened), hidden_files_closed():
            try:
                hidden.read_bytes()
            except Exception:
                pass  # code that hides the error is noticed too
        hidden.read_text()  # allowed again


def test_starting_the_command_does_not_open_the_test_questions() -> None:
    """In a new process, because shared code could read the file while it is imported."""
    code = (
        "from tests.hidden_files import hidden_files_closed\n"
        "with hidden_files_closed():\n"
        "    import src.tune\n"
        "    src.tune.development_questions()\n"
    )
    done = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True)
    assert done.returncode == 0, done.stderr


def test_the_development_questions_are_the_28_of_the_spec() -> None:
    types = Counter(question.type for question in development_questions())
    others = dict.fromkeys(("lookup", "totals", "multi-hop", "text + links", "no-answer"), 4)
    assert types == {**others, "meaning": 8}
