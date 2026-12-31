"""What someone with a fresh copy of the repo relies on: one command, and a README that is true."""

import re
from dataclasses import replace
from pathlib import Path

import pytest

from src.config import ROOT, load_config
from src.held_out import NotReady
from src.load.dataset import DatasetError
from src.score.__main__ import load_facts

README = ROOT / "README.md"


def test_scoring_downloads_a_missing_dataset(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = load_config()
    missing = replace(config, dataset=replace(config.dataset, path=tmp_path / "sec-edgar"))
    asked = []

    def download(dataset: object) -> Path:
        asked.append(dataset)
        raise DatasetError("no network in this test")

    monkeypatch.setattr("src.score.__main__.ensure_dataset", download)
    with pytest.raises(NotReady, match="no network"):  # every command shows this as a message
        load_facts(missing)
    assert asked == [missing.dataset]


def test_the_readme_has_the_decision_table_of_the_report() -> None:
    def decision_table(path: Path) -> list[str]:
        lines = path.read_text(encoding="utf-8").splitlines()
        start = next(i for i, line in enumerate(lines) if "| Planned comparison |" in line)
        end = next(i for i in range(start, len(lines)) if not lines[i].startswith("|"))
        return lines[start:end]

    assert decision_table(README) == decision_table(ROOT / "REPORT.md")


def test_every_file_that_the_readme_links_to_exists() -> None:
    found = re.findall(r"\]\((?!https?:)([^)#]+)[^)]*\)", README.read_text(encoding="utf-8"))
    assert "results/report/solved.svg" in found
    assert [path for path in found if not (ROOT / path).exists()] == []


def test_every_make_command_in_the_readme_exists() -> None:
    targets = set(re.findall(r"^([a-z-]+):", (ROOT / "Makefile").read_text(), re.MULTILINE))
    asked = set(re.findall(r"(?:^|`)make ([a-z-]+)", README.read_text(encoding="utf-8"), re.MULTILINE))
    assert {"score", "report"} <= asked <= targets
