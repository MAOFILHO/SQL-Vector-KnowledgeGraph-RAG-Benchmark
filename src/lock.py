"""Stop the speed track and the test run from running at the same time (CLAUDE.md, SPEC section 8).

Both must do their work inside `run_alone`.
"""

import fcntl
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from src.config import ROOT

LOCK = ROOT / ".run.lock"


class AlreadyRunning(Exception):
    pass


@contextmanager
def run_alone(name: str, path: Path = LOCK) -> Iterator[None]:
    """Hold the lock. The system frees it when the process ends, even after a crash."""
    with path.open("a+", encoding="utf-8") as file:
        try:
            fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            file.seek(0)
            running = file.read() or "another run"
            raise AlreadyRunning(
                f"The {name} cannot start: the {running} is active, "
                "and each would distort the other's times. Wait until it ends."
            ) from None
        file.truncate(0)
        file.write(name)
        file.flush()
        yield
