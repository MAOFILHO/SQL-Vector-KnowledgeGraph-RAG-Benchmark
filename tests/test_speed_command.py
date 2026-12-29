"""The whole speed track on a very small network. Needs Docker."""

import json
import subprocess
from dataclasses import replace
from pathlib import Path

import pytest

from src.config import load_config
from src.load.postgres import connect_admin
from src.lock import AlreadyRunning, run_alone
from src.speed.__main__ import main

SMALL = ["--nodes", "300", "--links", "5", "--hops", "3"]


def databases() -> set[str]:
    with connect_admin(replace(load_config().postgres, database="postgres")) as server:
        return {name for [name] in server.execute("SELECT datname FROM pg_database")}


def containers() -> set[str]:
    listed = subprocess.run(
        ["docker", "ps", "--format", "{{.Names}}"], capture_output=True, text=True, check=True
    )
    # Other test files start and stop their own at the same time.
    return {name for name in listed.stdout.split() if "-test" not in name}


def test_one_command_times_every_engine_and_cleans_up(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    before = (containers(), databases() - {"benchmark_speed_test"})
    main([*SMALL, "--output", str(tmp_path)])
    assert (containers(), databases() - {"benchmark_speed_test"}) == before

    [saved] = tmp_path.iterdir()
    result = json.loads(saved.read_text())
    assert result["network"] == {"nodes": 300, "links": 1500, "links_per_node": 5, "seed": 7}
    assert (result["users"], result["cache"], result["limit_seconds"]) == (1, "warm", 60)
    assert result["machine"]["processor"]
    assert set(result["engines"]) == {"postgres", "duckdb", "neo4j"}
    assert len(result["cells"]) == 3 * 2 * 3
    for cell in result["cells"]:
        assert cell["status"] == "finished"
        assert 0 < cell["median_ms"] <= cell["slowest_ms"]

    printed = capsys.readouterr().out
    assert "same answers" in printed
    assert "3 hops" in printed


def test_the_command_does_not_start_while_the_test_run_is_active(tmp_path: Path) -> None:
    with run_alone("test run"), pytest.raises(AlreadyRunning):
        main([*SMALL, "--output", str(tmp_path)])
    assert not list(tmp_path.iterdir())
