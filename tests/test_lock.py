import subprocess
import sys
from pathlib import Path

import pytest

from src.config import ROOT
from src.lock import AlreadyRunning, run_alone

HOLD = """
import sys, time
from pathlib import Path
from src.lock import run_alone
with run_alone("test run", Path(sys.argv[1])):
    print("holding", flush=True)
    time.sleep(60)
"""


def test_a_second_run_is_refused_and_told_what_is_running(tmp_path: Path) -> None:
    path = tmp_path / "lock"
    with subprocess.Popen(
        [sys.executable, "-c", HOLD, str(path)], cwd=ROOT, stdout=subprocess.PIPE, text=True
    ) as other:
        assert other.stdout is not None
        assert other.stdout.readline() == "holding\n"
        with pytest.raises(AlreadyRunning, match="test run"), run_alone("speed track", path):
            pass
        other.kill()  # a crash must not leave the lock behind
    with run_alone("speed track", path):
        pass


def test_the_lock_is_free_again_after_a_run(tmp_path: Path) -> None:
    for name in ("speed track", "test run"):
        with run_alone(name, tmp_path / "lock"):
            pass
