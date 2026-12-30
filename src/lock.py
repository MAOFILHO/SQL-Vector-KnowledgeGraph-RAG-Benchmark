"""Stop two runs from working at the same time.

The speed track and the test run must both do their work inside `run_alone`, with the default lock
(CLAUDE.md, SPEC section 8). The judge has a lock of its own.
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
def run_alone(
    name: str, path: Path = LOCK, why: str = "each would distort the other's times"
) -> Iterator[None]:
    """Hold the lock. The system frees it when the process ends, even after a crash."""
    with path.open("a+", encoding="utf-8") as file:
        try:
            fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            file.seek(0)
            running = file.read() or "another run"
            raise AlreadyRunning(
                f"The {name} cannot start: the {running} is active, "
                f"and {why}. Wait until it ends."
            ) from None
        file.truncate(0)
        file.write(name)
        file.flush()
        yield
