"""Stopping other projects' containers for the speed sweep. Uses containers of its own."""

import subprocess
from collections.abc import Iterator

import pytest

from src.containers import stopped

NAMES = ["speed-stop-test-1", "speed-stop-test-2"]
IMAGE = "pgvector/pgvector:1.0.0-pg17"


def docker(*args: str) -> str:
    return subprocess.run(["docker", *args], capture_output=True, text=True, check=True).stdout


def running() -> set[str]:
    return set(docker("ps", "--format", "{{.Names}}").split()) & set(NAMES)


@pytest.fixture
def others() -> Iterator[list[str]]:
    try:
        for name in NAMES:
            docker("run", "--detach", "--init", "--name", name, IMAGE, "sleep", "600")
        yield NAMES
    finally:
        subprocess.run(["docker", "rm", "--force", *NAMES], capture_output=True, check=False)


def test_the_same_containers_run_again_even_after_a_failure(others: list[str]) -> None:
    with pytest.raises(RuntimeError, match="the sweep broke"), stopped(others):
        assert running() == set()
        raise RuntimeError("the sweep broke")
    assert running() == set(others)
