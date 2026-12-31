"""The whole speed track on a very small network. Needs Docker."""

import json
import subprocess
from dataclasses import replace
from pathlib import Path

import pytest

import src.speed.__main__ as command
from src.config import load_config
from src.load.postgres import connect_admin
from src.lock import AlreadyRunning, run_alone
from src.speed.__main__ import OthersRunning, main

SMALL = ["--nodes", "300", "--links", "5", "--hops", "3"]


def databases() -> set[str]:
    with connect_admin(replace(load_config().postgres, database="postgres")) as server:
        found = {name for [name] in server.execute("SELECT datname FROM pg_database")}
    # Other test files make and remove their own at the same time.
    return {name for name in found if not name.endswith("_test")}


def containers() -> set[str]:
    listed = subprocess.run(
        ["docker", "ps", "--format", "{{.Names}}"], capture_output=True, text=True, check=True
    )
    # Other test files start and stop their own at the same time.
    return {name for name in listed.stdout.split() if "-test" not in name}


def test_one_command_times_every_engine_and_cleans_up(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    before = (containers(), databases())
    main([*SMALL, "--output", str(tmp_path)])
    assert (containers(), databases()) == before

    [saved] = tmp_path.iterdir()
    result = json.loads(saved.read_text())
    assert result["network"] == {"nodes": 300, "links": 1500, "links_per_node": 5, "seed": 7}
    assert (result["users"], result["cache"], result["limit_seconds"]) == (1, "warm", 60)
    assert result["machine"]["processor"]
    assert set(result["engines"]) == {"postgres", "duckdb", "neo4j"}
    assert result["engine_settings"]["postgres"]["work_mem"] == "256MB"
    assert len(result["cells"]) == (3 + 2 + 2) * 3  # Postgres has a third style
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


def test_the_sweep_saves_every_network_and_draws_one_chart(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(command, "SWEEP", [(300, 5), (400, 10)])
    monkeypatch.setattr(command, "PLANS_FOR", (400, 10))
    monkeypatch.setattr(command, "other_containers", lambda project: [])
    main(["--sweep", "--hops", "2", "--output", str(tmp_path)])
    assert {path.name for path in tmp_path.iterdir()} == {
        "300-nodes-5-links-2-hops-seed-7.json",
        "400-nodes-10-links-2-hops-seed-7.json",
        "query-plans.md",
        "sweep.svg",
    }
    plans = (tmp_path / "query-plans.md").read_text()
    assert "Recursive Union" in plans and "INSERT INTO visited" in plans


def test_the_sweep_does_not_start_or_stop_anything_while_other_containers_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(command, "other_containers", lambda project: ["shop-db-1"])
    with pytest.raises(OthersRunning, match=r"(?s)shop-db-1.*--stop-others"):
        main(["--sweep", "--output", str(tmp_path)])
    assert not list(tmp_path.iterdir())
