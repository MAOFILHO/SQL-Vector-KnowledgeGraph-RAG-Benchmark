"""Find the SEC dataset, or download it at the pinned commit. Never edit a copy that exists."""

import subprocess
import tempfile
from pathlib import Path

from src.config import DatasetConfig


class DatasetError(Exception):
    pass


def ensure_dataset(config: DatasetConfig) -> Path:
    """Return the folder that holds the staged .jsonl files."""
    if config.path.exists():
        _check_commit(config)
    else:
        _download(config)
    return config.path / "data" / "staging"


def _check_commit(config: DatasetConfig) -> None:
    # --git-dir stops git from looking in parent folders, such as this project's own repo.
    found = _git("--git-dir", str(config.path / ".git"), "rev-parse", "HEAD")
    commit = found.stdout.strip()
    if found.returncode != 0 or commit != config.commit:
        raise DatasetError(
            f"{config.path} is not the dataset at the pinned commit {config.commit} "
            f"(found: {commit if found.returncode == 0 else 'no git commit'}). "
            "It was not changed. Move it away and run this again to download a fresh copy."
        )


def _download(config: DatasetConfig) -> None:
    print(f"Downloading the dataset to {config.path} (about 670 MB) ...", flush=True)
    config.path.parent.mkdir(parents=True, exist_ok=True)
    # Work in a temporary folder, so a broken download never looks like a finished one.
    with tempfile.TemporaryDirectory(dir=config.path.parent, prefix=".download-") as temporary:
        copy = Path(temporary) / "copy"
        for arguments in (
            ("init", "--quiet", str(copy)),
            ("-C", str(copy), "fetch", "--quiet", "--depth", "1", config.url, config.commit),
            ("-C", str(copy), "checkout", "--quiet", "--detach", "FETCH_HEAD"),
        ):
            done = _git(*arguments)
            if done.returncode != 0:
                raise DatasetError(f"Could not download the dataset: {done.stderr.strip()}")
        copy.rename(config.path)


def _git(*arguments: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["git", *arguments], capture_output=True, text=True, check=False)
