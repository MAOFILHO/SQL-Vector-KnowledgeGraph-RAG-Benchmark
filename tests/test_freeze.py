"""The freeze, on small made-up projects. The real test questions are never opened here."""

import subprocess
from pathlib import Path

import pytest

import src.spending
from src.arms.arm import Tokens
from src.config import ROOT, load_config
from src.freeze import (
    FreezeBroken,
    check_frozen,
    content_id,
    dataset_problems,
    fingerprint,
    frozen_files,
    ids_from_git,
    read_saved,
    save,
)
from src.spending import PaidCallsStopped, Part, Spending
from tests.hidden_files import HIDDEN, hidden_files_closed

FILES = (
    "config.yaml",
    "docker-compose.yml",
    "questions/test.jsonl",
    "questions/questions.csv",
    "src/arms/router.py",
    "src/arms/no_templates.py",
    "src/score/correct.py",
    "src/score/judge.py",
)


def git(folder: Path, *arguments: str) -> str:
    who = ["-c", "user.name=test", "-c", "user.email=test@example.com"]
    command = ["git", "-C", str(folder), *who, *arguments]
    return subprocess.run(command, capture_output=True, text=True, check=True).stdout.strip()


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setattr("src.freeze.dataset_problems", lambda path, commit: [])
    git(tmp_path, "init", "--quiet")
    for name in FILES:
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"pretend {name}\n")
    (tmp_path / "config.yaml").write_bytes((ROOT / "config.yaml").read_bytes())
    git(tmp_path, "add", ".")
    with hidden_files_closed():  # saving the freeze does not open the test questions
        save(tmp_path)
    return tmp_path


def test_nothing_changed(project: Path) -> None:
    assert check_frozen(project) == fingerprint(ids_from_git(project))


@pytest.mark.parametrize("name", FILES)
def test_a_change_in_any_frozen_file_stops_the_test_run(project: Path, name: str) -> None:
    with (project / name).open("a") as file:
        file.write(" ")
    git(project, "add", ".")  # it makes no difference that git knows the change
    with pytest.raises(FreezeBroken, match=f"{name} was changed"):
        check_frozen(project)


def test_removed_and_added_files_stop_the_test_run(project: Path) -> None:
    (project / "src/arms/router.py").rename(project / "src/arms/router_2.py")
    with pytest.raises(FreezeBroken) as error:
        check_frozen(project)
    assert "src/arms/router.py was removed" in str(error.value)
    assert "src/arms/router_2.py was added" in str(error.value)


def test_the_test_run_does_not_start_without_a_freeze(tmp_path: Path) -> None:
    with pytest.raises(FreezeBroken, match="Nothing is frozen yet"):
        check_frozen(tmp_path)


def test_a_freeze_is_never_replaced(project: Path) -> None:
    with pytest.raises(FreezeBroken, match="saved already"):
        save(project)


def test_only_what_git_holds_can_be_frozen(project: Path) -> None:
    (project / "freeze.json").unlink()
    (project / "config.yaml").write_text("changed, and not added to git\n")
    with pytest.raises(FreezeBroken, match="config.yaml"):
        save(project)
    git(project, "add", ".")
    (project / "src/arms/new.py").write_text("not in git\n")
    with pytest.raises(FreezeBroken, match="src/arms/new.py"):
        save(project)


def test_a_changed_dataset_is_noticed(tmp_path: Path) -> None:
    assert dataset_problems(tmp_path / "missing", "any")
    git(tmp_path, "init", "--quiet")
    (tmp_path / "companies.jsonl").write_text("{}\n")
    git(tmp_path, "add", ".")
    git(tmp_path, "commit", "--quiet", "-m", "data")
    commit = git(tmp_path, "rev-parse", "HEAD")
    assert dataset_problems(tmp_path, commit) == []
    assert "not at commit" in dataset_problems(tmp_path, "another")[0]
    (tmp_path / "companies.jsonl").write_text("{} \n")
    assert "companies.jsonl" in dataset_problems(tmp_path, commit)[0]


@pytest.mark.parametrize("part", Part)
def test_every_paid_call_for_the_test_questions_checks_the_freeze(
    part: Part, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken() -> str:
        raise FreezeBroken("config.yaml was changed")

    monkeypatch.setattr(src.spending, "check_frozen", broken)
    config = load_config()
    spending = Spending(tmp_path / "spending.jsonl", config.spending)

    def reserve() -> None:
        spending.reserve(part, config.llm.arm_model, [Tokens(1, 1)])

    if part in (Part.TEST_RUN, Part.TEST_WITHOUT_TEMPLATES, Part.TEST_JUDGE):
        for _ in range(2):  # trying again does not help
            with pytest.raises(PaidCallsStopped, match="config.yaml was changed"):
                reserve()
        assert spending.spent() == 0
    else:
        reserve()


def test_this_project_is_as_it_was_at_the_freeze() -> None:
    """If this fails, a frozen file was changed. Put it back, or ask the owner."""
    with hidden_files_closed():
        saved = read_saved()
        assert ids_from_git() == saved  # for the test questions, only what git says
        assert frozen_files() == sorted(saved)
        seen = {name for name in saved if Path(name).name not in HIDDEN}
        assert {name: content_id(ROOT / name) for name in seen} == {n: saved[n] for n in seen}
    assert {f"questions/{name}" for name in HIDDEN} <= saved.keys()


def test_both_database_images_are_exact() -> None:
    lines = (ROOT / "docker-compose.yml").read_text().splitlines()
    images = [line for line in lines if line.strip().startswith("image:")]
    assert len(images) == 2 and all("@sha256:" in image for image in images)
