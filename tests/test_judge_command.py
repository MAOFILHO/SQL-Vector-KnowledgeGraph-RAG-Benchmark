"""`make judge` and `make judge-check`, with pretend answers. They must never open the test questions."""

import subprocess
import sys
from pathlib import Path

import pytest

from src import judge
from src.config import ROOT
from src.judge import files, main, parse
from src.load.normalise import Facts
from src.score.judge_check import CheckNotReady
from tests.hidden_files import hidden_files_closed
from tests.test_judge_check import fill, rows_of


@pytest.fixture(autouse=True)
def facts_are_loaded_once(monkeypatch: pytest.MonkeyPatch, facts: Facts) -> None:
    monkeypatch.setattr(judge, "normalise", lambda *_: facts)


def test_the_free_command_judges_makes_a_sheet_and_checks(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    paths = files(None, tmp_path)
    with hidden_files_closed():
        main(parse([]), tmp_path)
    assert "Judged now: 40." in capsys.readouterr().out
    assert len(rows_of(paths.sheet)) == 30

    with pytest.raises(CheckNotReady, match="Write right or wrong"):
        main(parse(["--check"]), tmp_path)
    assert "of 8" not in capsys.readouterr().out  # no scores before the sheet is complete

    fill(paths.sheet, wrong=0)
    with hidden_files_closed():
        main(parse(["--check"]), tmp_path)
        main(parse([]), tmp_path)
    shown = " ".join(capsys.readouterr().out.split())
    # In turn: right with proof, right without, incomplete, abstained. One incomplete is accepted.
    assert "meaning 4 of 8 4 of 8 5 of 8 4 of 8" in shown
    assert "correct with proof 2 of 8 2 of 8 2 of 8 2 of 8" in shown
    assert "abstained 2 2 2 2" in shown
    assert "Judged now: 0. Judged before, so not sent again: 40." in shown


def test_pretend_verdicts_cost_nothing(tmp_path: Path) -> None:
    main(parse([]), tmp_path)
    assert '"paid_usd": "0"' in files(None, tmp_path).verdicts.read_text()
    assert not (tmp_path / "spending.jsonl").exists()


def test_a_round_that_is_not_answered_yet_is_not_judged(tmp_path: Path) -> None:
    with pytest.raises(CheckNotReady, match="0 of 32"):
        main(parse(["--sheet", "--round", "1"]), tmp_path)


def test_no_paid_call_before_the_owner_has_scored_everything(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def no_key() -> str:
        raise AssertionError("it came close to a paid call")

    monkeypatch.setattr(judge, "read_key", no_key)
    paid = parse(["--paid", "--round", "1", "--calls", "10"])
    with pytest.raises(CheckNotReady, match="no sheet yet"):
        main(paid, tmp_path)
    main(parse([]), tmp_path)
    files(None, tmp_path).sheet.rename(files(1, tmp_path).sheet)
    with pytest.raises(CheckNotReady, match="Write right or wrong"):
        main(paid, tmp_path)


def test_only_the_paid_flag_costs_money_and_it_needs_a_round() -> None:
    assert not parse([]).paid
    assert parse(["--paid", "--round", "1", "--calls", "10"]).calls == 10
    assert files(2).attempts.name == files(2).verdicts.name == "tuning-round-2.jsonl"
    for wrong in (["--paid"], ["--round", "1"], ["--calls", "10"], ["--send-again"], ["--paid", "--check", "--round", "1"]):
        with pytest.raises(SystemExit):
            parse(wrong)


def test_starting_the_command_does_not_open_the_test_questions() -> None:
    code = (
        "from tests.hidden_files import hidden_files_closed\n"
        "with hidden_files_closed():\n"
        "    import src.judge\n"
        "    src.judge.meaning_questions()\n"
    )
    done = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
