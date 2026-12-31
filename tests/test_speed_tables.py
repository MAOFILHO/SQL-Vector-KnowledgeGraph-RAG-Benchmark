from typing import Any

import pytest

from src.config import ROOT
from src.speed.__main__ import RUN_3
from src.speed.tables import crossover, crossover_table, hops_table, load_run


def result(**medians: list[float]) -> dict[str, Any]:
    names = {
        "recursive": ("postgres", "optimised"),
        "traversal": ("postgres", "traversal"),
        "duckdb": ("duckdb", "optimised"),
        "neo4j": ("neo4j", "optimised"),
    }
    return {
        "network": {"nodes": 20_000, "links_per_node": 100},
        "cells": [
            dict(engine=names[name][0], style=names[name][1], hops=hops, status="finished",
                 median_ms=time, slowest_ms=time * 2)
            for name, times in medians.items()
            for hops, time in enumerate(times, start=1)
        ],
    }  # fmt: skip


EXAMPLE = result(
    recursive=[1, 2, 50, 400, 700, 1000],
    traversal=[2, 3, 60, 200, 200, 200],
    duckdb=[9, 9, 9, 9, 150, 150],
    neo4j=[3, 4, 55, 70, 70, 70],
)


@pytest.mark.parametrize(
    ("postgres", "neo4j", "expected"),
    [
        ([1, 2, 9, 30], [2, 3, 4, 5], 3),
        ([1, 4, 2, 30], [2, 3, 4, 5], 4),  # ahead at 2 hops, but not to stay
        ([1, 1, 1, 1], [2, 2, 2, 2], None),
    ],
)
def test_crossover_is_where_neo4j_becomes_faster_and_stays_faster(
    postgres: list[float], neo4j: list[float], expected: int | None
) -> None:
    assert crossover(postgres, neo4j) == expected


def test_every_hop_is_shown_and_the_fastest_is_marked() -> None:
    rows = hops_table(EXAMPLE).splitlines()[2:]
    assert len(rows) == 6
    assert rows[0] == "| 1 | **1.0 ms** | 2.0 ms | 9.0 ms | 3.0 ms |"
    assert rows[2] == "| 3 | 50.0 ms | 60.0 ms | **9.0 ms** | 55.0 ms |"
    assert rows[5] == "| 6 | 1,000 ms | 200 ms | 150 ms | **70.0 ms** |"


def test_the_crossover_uses_the_fastest_postgres_style_and_names_it() -> None:
    [row] = crossover_table([EXAMPLE]).splitlines()[2:]
    assert "| 4 hops | traversal | 200 ms vs 70.0 ms | 4 hops | 400 ms vs 70.0 ms |" in row


def test_the_readme_and_the_summary_show_the_tables_of_run_3() -> None:
    run = load_run(RUN_3)
    networks = [r for r in run if r["network"]["nodes"] == 20_000]
    shown = [hops_table(r) for r in networks if r["network"]["links_per_node"] in (10, 100)]
    assert len(shown) == 2
    for name in ("README.md", "results/speed-summary.md"):
        text = (ROOT / name).read_text(encoding="utf-8")
        assert all(table in text for table in [*shown, crossover_table(run)]), name
