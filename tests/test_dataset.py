import subprocess
from pathlib import Path

import pytest

from src.config import DatasetConfig
from src.load.dataset import DatasetError, ensure_dataset


def git(folder: Path, *args: str) -> str:
    identity = ["-c", "user.name=Test", "-c", "user.email=test@example.test"]
    done = subprocess.run(
        ["git", "-C", str(folder), *identity, *args], check=True, capture_output=True, text=True
    )
    return done.stdout.strip()


@pytest.fixture
def remote(tmp_path: Path) -> Path:
    """A local stand-in for the dataset repo, with a newer commit after the pinned one."""
    folder = tmp_path / "remote"
    (folder / "data/staging").mkdir(parents=True)
    git(folder, "init", "--quiet")
    git(folder, "config", "uploadpack.allowAnySHA1InWant", "true")
    for text in ("pinned", "newer"):
        (folder / "data/staging/companies.jsonl").write_text(text)
        git(folder, "add", ".")
        git(folder, "commit", "--quiet", "-m", text)
    return folder


def dataset(remote: Path, target: Path, commit: str) -> DatasetConfig:
    return DatasetConfig(url=str(remote), commit=commit, path=target, expected_counts={})


def test_missing_dataset_is_downloaded_at_the_pinned_commit(remote: Path, tmp_path: Path) -> None:
    target = tmp_path / "data/sec-edgar"
    staging = ensure_dataset(dataset(remote, target, git(remote, "rev-parse", "HEAD~1")))
    assert (staging / "companies.jsonl").read_text() == "pinned"
    assert [p.name for p in target.parent.iterdir()] == ["sec-edgar"]


def test_existing_dataset_is_left_alone(remote: Path, tmp_path: Path) -> None:
    config = dataset(remote, tmp_path / "sec-edgar", git(remote, "rev-parse", "HEAD~1"))
    staging = ensure_dataset(config)
    (staging / "companies.jsonl").write_text("mine")
    assert ensure_dataset(config) == staging
    assert (staging / "companies.jsonl").read_text() == "mine"


def test_existing_dataset_at_another_commit_is_refused_and_unchanged(
    remote: Path, tmp_path: Path
) -> None:
    target = tmp_path / "sec-edgar"
    ensure_dataset(dataset(remote, target, git(remote, "rev-parse", "HEAD")))
    with pytest.raises(DatasetError, match="commit"):
        ensure_dataset(dataset(remote, target, git(remote, "rev-parse", "HEAD~1")))
    assert (target / "data/staging/companies.jsonl").read_text() == "newer"


def test_failed_download_leaves_nothing_behind(remote: Path, tmp_path: Path) -> None:
    target = tmp_path / "data/sec-edgar"
    with pytest.raises(DatasetError, match="download"):
        ensure_dataset(dataset(remote, target, "0" * 40))
    assert list(target.parent.iterdir()) == []
