"""Notice any attempt to open the test questions, before the file is opened."""

import os
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

HIDDEN = {"test.jsonl", "questions.csv"}  # the second one holds the test rows too

_opened: list[str] | None = None  # None: not watching


class HiddenFileOpened(Exception):
    pass


def _watch(event: str, arguments: tuple[Any, ...]) -> None:
    """Python calls this for every file that any code in this process opens."""
    if _opened is None or event != "open" or not isinstance(arguments[0], str | bytes | os.PathLike):
        return
    path = os.fsdecode(arguments[0])
    if {Path(path).name, Path(os.path.realpath(path)).name} & HIDDEN:
        _opened.append(path)
        raise HiddenFileOpened(path)


sys.addaudithook(_watch)  # it cannot be removed, so it does nothing outside `hidden_files_closed`


@contextmanager
def hidden_files_closed() -> Iterator[None]:
    """Fails at the end if a hidden file was asked for, even if other code hid the error."""
    global _opened
    opened = _opened = []
    try:
        yield
    finally:
        _opened = None
    if opened:
        raise HiddenFileOpened(", ".join(opened))
