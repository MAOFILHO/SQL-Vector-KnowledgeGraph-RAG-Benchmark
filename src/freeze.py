"""The freeze: nothing that can change a result may change after it. See SPEC section 4.

    uv run python -m src.freeze           compare everything with freeze.json. Costs nothing
    uv run python -m src.freeze --save    write freeze.json, once

freeze.json holds the ID that git gives to the content of each frozen file. `--save` takes these
IDs from git, so it does not open the test questions. The check reads every frozen file, the test
questions too, so do not run it before the freeze is done.

`Spending.reserve` runs the check before the first paid call of the test run, the extra test or
their judge. So no such call is possible after a change.
"""

import argparse
import hashlib
import json
import subprocess
import sys
from collections.abc import Mapping
from pathlib import Path

from src.config import ROOT, load_config

SAVED = "freeze.json"
FROZEN = (
    "config.yaml",  # answer prompt, judge prompt, models, effort, limits, dataset commit
    "docker-compose.yml",  # exact database images and their settings
    "uv.lock",  # exact library versions
    ".python-version",
    "questions/*.jsonl",  # with their gold answers
    "questions/*.csv",
    "src/arms/*.py",  # data descriptions, tools, router, and the arms without ready-made tools
    "src/load/*.py",  # what every engine holds
    "src/gold/*.py",  # gold answers, and the network that checks paths
    "src/score/correct.py",
    "src/score/judge.py",
    "src/attempts.py",
    "src/config.py",
    "src/containers.py",
    "src/paid.py",  # what is sent to the LLM
    "src/spending.py",  # it runs the check
    "src/freeze.py",
)


class FreezeBroken(Exception):
    """The message is for the owner."""


def frozen_files(root: Path = ROOT) -> list[str]:
    found = {path.relative_to(root).as_posix() for name in FROZEN for path in root.glob(name)}
    return sorted(found)


def content_id(path: Path) -> str:
    """The same ID that git gives to this content."""
    content = path.read_bytes()
    return hashlib.sha1(b"blob %d\0" % len(content) + content).hexdigest()


def ids_from_git(root: Path = ROOT) -> dict[str, str]:
    """The IDs of the frozen files as git holds them, without opening the files."""
    lines = _git(root, "ls-files", "--stage", "--", *frozen_files(root)).splitlines()
    return {line.partition("\t")[2]: line.split()[1] for line in lines}


def fingerprint(ids: Mapping[str, str]) -> str:
    """One short value for all frozen files together."""
    return hashlib.sha256(json.dumps(ids, sort_keys=True).encode()).hexdigest()


def read_saved(root: Path = ROOT) -> dict[str, str]:
    path = root / SAVED
    if not path.exists():
        raise FreezeBroken(f"Nothing is frozen yet: there is no {path}")
    saved: dict[str, str] = json.loads(path.read_text(encoding="utf-8"))["files"]
    return saved


def save(root: Path = ROOT) -> dict[str, str]:
    path, files = root / SAVED, frozen_files(root)
    if path.exists():
        raise FreezeBroken(f"The freeze is saved already, and must not be replaced: {path}")
    ids = ids_from_git(root)
    if not_in_git := set(files) - ids.keys():
        raise FreezeBroken(f"Add these files to git first: {', '.join(sorted(not_in_git))}")
    if changed := _git(root, "diff", "--name-only", "--", *files).split():
        raise FreezeBroken(f"Add these changes to git first: {', '.join(changed)}")
    content = {"fingerprint": fingerprint(ids), "files": ids}
    path.write_text(json.dumps(content, indent=2) + "\n", encoding="utf-8")
    return ids


def check_frozen(root: Path = ROOT) -> str:
    """The fingerprint, if nothing has changed since the freeze. Otherwise it stops."""
    saved = read_saved(root)
    now = {name: content_id(root / name) for name in frozen_files(root)}
    problems = [
        f"{name} was {'removed' if name not in now else 'added' if name not in saved else 'changed'}"
        for name in sorted(saved.keys() | now.keys())
        if saved.get(name) != now.get(name)
    ]
    if not problems:  # config.yaml is as it was, so it names the right dataset
        dataset = load_config(root / "config.yaml").dataset
        problems = dataset_problems(dataset.path, dataset.commit)
    if problems:
        raise FreezeBroken(
            "The test run does not start, because something changed after the freeze:\n- "
            + "\n- ".join(problems)
            + "\nPut it back as it was (git tag freeze-v1), or ask the owner."
        )
    return fingerprint(saved)


def dataset_problems(path: Path, commit: str) -> list[str]:
    """The source files and the embedding model are not in this project's git, but in their own."""
    if not (path / ".git").exists():
        return [f"{path} is not there, or is not a git copy of the dataset"]
    if _git(path, "rev-parse", "HEAD").strip() != commit:
        return [f"{path} is not at commit {commit}"]
    return [f"in {path}: {line}" for line in _git(path, "status", "--porcelain").splitlines()]


def _git(folder: Path, *arguments: str) -> str:
    done = subprocess.run(
        ["git", "-C", str(folder), *arguments], capture_output=True, text=True, check=False
    )
    if done.returncode:
        raise FreezeBroken(f"`git {arguments[0]}` failed in {folder}: {done.stderr.strip()}")
    return done.stdout


if __name__ == "__main__":
    parser = argparse.ArgumentParser(prog="python -m src.freeze")
    parser.add_argument("--save", action="store_true", help="write freeze.json, once")
    try:
        if parser.parse_args().save:
            print(f"Frozen. Fingerprint: {fingerprint(save())}")
        else:
            print(f"Nothing has changed since the freeze. Fingerprint: {check_frozen()}")
    except FreezeBroken as error:
        sys.exit(str(error))
