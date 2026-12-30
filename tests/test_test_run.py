"""The test run and its rehearsal, on the development questions and with fake arms.

The real test questions are never opened here: a failed test could print one.
"""

import subprocess
import sys
from collections import Counter
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import pytest

from src import rehearsal, test_run
from src.arms.arm import Arm, QueryFailed, Result, Tool
from src.arms.llm import LLM, Reply, Request
from src.arms.router import Router
from src.attempts import AnyArm, Attempts
from src.config import ROOT, Config, load_config
from src.development import FILE
from src.freeze import FreezeBroken
from src.gold.network import Network
from src.gold.records import Records
from src.held_out import REHEARSAL, Files, NotReady, read_questions
from src.load.normalise import Facts
from src.paid import CallLimitReached, EstimateTooHigh
from src.rehearsal import PretendLLM, rehearse
from src.score.correct import Scorer
from src.spending import Part, Spending
from src.test_run import ReportingRun, answer_extra, answer_main, judge_meaning, parse, warm_up
from tests.hidden_files import hidden_files_closed

CONFIG = load_config()
HELD = read_questions(FILE)  # the development questions, in place of the test questions
queries: Counter[str] = Counter()  # by engine


def fake_arm(name: str, tool: str, config: Config, llm: LLM) -> Arm:
    def rows(_: object) -> Result:
        queries[name] += 1
        return Result("rows", cut=False, length=4)

    return Arm(name, "", [Tool(tool, "", {"type": "object"}, rows)], llm, config.llm)


@contextmanager
def fake_arms(config: Config, llm: LLM) -> Iterator[list[AnyArm]]:
    tools = {"sql": "run_sql", "vector": "search", "kg": "run_cypher"}
    arms = [fake_arm(name, tool, config, llm) for name, tool in tools.items()]
    inside = [fake_arm(name, tool, config, llm) for name, tool in tools.items()]
    yield [*arms, Router(inside, llm, config.llm)]


@contextmanager
def fake_extra_arms(config: Config, llm: LLM) -> Iterator[list[Arm]]:
    yield [
        fake_arm("sql-no-templates", "run_sql", config, llm),
        fake_arm("kg-no-templates", "run_cypher", config, llm),
    ]


@pytest.fixture(autouse=True)
def no_databases_and_no_key(monkeypatch: pytest.MonkeyPatch) -> None:
    def no_key(*_: object) -> str:
        raise AssertionError("it came close to a paid call")

    monkeypatch.setattr(test_run, "open_arms", fake_arms)
    monkeypatch.setattr(test_run, "arms_without_templates", fake_extra_arms)
    monkeypatch.setattr(test_run, "check_frozen", lambda: "")
    monkeypatch.setattr(test_run, "read_key", no_key)
    monkeypatch.setattr("anthropic.Anthropic", no_key)
    queries.clear()


@pytest.fixture(scope="module")
def scorer(facts: Facts) -> Scorer:
    return Scorer(Network(Records(facts)))


def test_the_whole_rehearsal_works_and_stays_in_its_own_folder(
    tmp_path: Path, facts: Facts, capsys: pytest.CaptureFixture[str]
) -> None:
    files = Files(tmp_path / "rehearsal")
    with hidden_files_closed():
        table = rehearse(CONFIG, files, HELD, facts)
    out = capsys.readouterr().out
    assert "all 336 answers are there" in out and "all 48 answers are there" in out
    assert "all 96 meaning answers are judged" in out
    assert "Test results: 28 questions, 3 runs for each arm" in table
    assert [path.name for path in tmp_path.iterdir()] == ["rehearsal"]
    # Nothing on the screen gives a question or a right answer away.
    for question in HELD.questions:
        assert question.text not in out + table
    for asked in HELD.meaning:
        assert asked.gold_in_words not in out + table


def test_the_rehearsal_notices_a_run_that_loses_answers(
    tmp_path: Path, facts: Facts, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(rehearsal, "answer_extra", lambda *_: None)
    files = Files(tmp_path / "rehearsal")
    files.without_templates.parent.mkdir(parents=True)
    files.without_templates.touch()
    with pytest.raises(rehearsal.RehearsalFailed, match="all 48 answers"):
        rehearse(CONFIG, files, HELD, facts)


def test_the_rehearsal_folder_is_not_in_git_and_not_in_results() -> None:
    folder = REHEARSAL.folder
    assert not folder.is_relative_to(ROOT / "results")  # the spending check adds up all of that
    ignored = subprocess.run(["git", "check-ignore", "-q", f"{folder}/spending.jsonl"], cwd=ROOT)
    assert ignored.returncode == 0


class CountingLLM:
    def __init__(self) -> None:
        self.llm, self.requests = PretendLLM(HELD), list[Request]()

    def reply(self, request: Request) -> Reply:
        self.requests.append(request)
        return self.llm.reply(request)


def test_the_warm_up_is_the_same_for_every_arm_free_and_not_saved(
    tmp_path: Path, scorer: Scorer
) -> None:
    llm, files = CountingLLM(), Files(tmp_path)
    spending = Spending(files.spending, CONFIG.spending)
    paid = ReportingRun(CONFIG, spending, Part.TEST_RUN, llm, max_calls=1)
    with pytest.raises(CallLimitReached):
        answer_main(CONFIG, files, HELD, scorer, paid, spending)
    # 15 for each arm. The router spreads its 15 over the three engines. The one paid call is a query.
    assert queries == {"sql": 15 + 5 + 1, "vector": 15 + 5, "kg": 15 + 5}
    assert len(llm.requests) == 1 and "Warm-up" not in str(llm.requests)
    assert Attempts(files.attempts).all() == []


def test_a_warm_up_with_a_failed_query_stops_the_run() -> None:
    def fails(_: object) -> Result:
        raise QueryFailed("no such table")

    tool = Tool("run_sql", "", {"type": "object"}, fails)
    broken = Arm("sql", "", [tool], test_run.WarmUpFirst(PretendLLM(HELD)), CONFIG.llm)
    with pytest.raises(NotReady, match="warm-up of the sql arm failed: no such table"):
        warm_up([broken])


def test_nothing_starts_after_a_change_in_a_frozen_file(
    tmp_path: Path, scorer: Scorer, facts: Facts, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken() -> str:
        raise FreezeBroken("config.yaml was changed")

    monkeypatch.setattr(test_run, "check_frozen", broken)
    files, llm = Files(tmp_path), CountingLLM()
    spending = Spending(files.spending, CONFIG.spending)
    paid = ReportingRun(CONFIG, spending, Part.TEST_RUN, llm)
    for step in (answer_main, answer_extra):
        with pytest.raises(FreezeBroken):
            step(CONFIG, files, HELD, scorer, paid, spending)
    with pytest.raises(FreezeBroken):
        judge_meaning(CONFIG, files, HELD, facts, rehearsal.PretendJudge(), spending)
    assert not queries and not llm.requests  # not even the warm-up


def test_the_steps_keep_their_order(tmp_path: Path, scorer: Scorer, facts: Facts) -> None:
    files = Files(tmp_path)
    spending = Spending(files.spending, CONFIG.spending)
    paid = ReportingRun(CONFIG, spending, Part.TEST_WITHOUT_TEMPLATES, PretendLLM(HELD))
    with pytest.raises(NotReady, match="main run comes first"):
        answer_extra(CONFIG, files, HELD, scorer, paid, spending)
    with pytest.raises(NotReady, match="test run must finish first"):
        judge_meaning(CONFIG, files, HELD, facts, rehearsal.PretendJudge(), spending)


def test_the_run_does_not_start_if_the_judge_could_not_be_paid_too(
    tmp_path: Path, scorer: Scorer
) -> None:
    files, llm = Files(tmp_path), CountingLLM()
    spending = Spending(files.spending, CONFIG.spending)
    # 1,680 answers at $0.0045 fit in $10. With the extra test and the judge they do not.
    spending.record_answer(Part.TUNING, CONFIG.llm.arm_model, CONFIG.spending.max_spend_usd / 2_200)
    paid = ReportingRun(CONFIG, spending, Part.TEST_RUN, llm)
    with pytest.raises(EstimateTooHigh, match="and the judge should cost"):
        answer_main(CONFIG, files, HELD, scorer, paid, spending)
    assert llm.requests == []


def test_the_command_needs_a_step_and_the_paid_flag() -> None:
    assert parse(["main", "--paid", "--calls", "10"]).calls == 10
    for wrong in ([], ["main"], ["--paid"], ["main", "--paid", "--calls", "0"], ["main", "--paid", "--send-again"]):
        with pytest.raises(SystemExit):
            parse(wrong)


def test_loading_the_commands_does_not_open_the_test_questions() -> None:
    code = (
        "from tests.hidden_files import hidden_files_closed\n"
        "with hidden_files_closed():\n"
        "    import src.test_run, src.rehearsal, src.second_check, src.score.__main__\n"
    )
    done = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
