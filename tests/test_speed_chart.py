"""The chart, from saved results like those of `python -m src.speed`."""

import json
from pathlib import Path

import numpy as np
import pytest

from src.speed.chart import draw, load_results

CELLS = [
    ("sql", "simple", 1, "finished", 2.0),
    ("sql", "simple", 2, "timeout", None),
    ("sql", "simple", 3, "skipped", None),
    ("sql", "optimised", 1, "finished", 1.0),
    ("sql", "optimised", 2, "finished", 9.0),
    ("sql", "optimised", 3, "out of space", None),
]


def save(folder: Path, nodes: int, links: int) -> Path:
    path = folder / f"{links}.json"
    result = {
        "network": {"nodes": nodes, "links": nodes * links, "links_per_node": links, "seed": 7},
        "limit_seconds": 60,
        "machine": {"processor": "Test chip"},
        "cells": [
            dict(zip(("engine", "style", "hops", "status", "median_ms"), cell, strict=True))
            for cell in CELLS
        ],
    }
    path.write_text(json.dumps(result))
    return path


def test_every_network_has_a_panel_and_unfinished_queries_are_marked(tmp_path: Path) -> None:
    results = load_results([save(tmp_path, 20_000, 5), save(tmp_path, 200_000, 10)])
    draw(results, tmp_path / "chart.svg")
    text = (tmp_path / "chart.svg").read_text()
    for expected in (
        "20,000 nodes, 5 links each",
        "200,000 nodes, 10 links each",
        "sql simple",
        "sql optimised",
        "timeout",
        "skipped",
        "out of space",
        "Test chip",
    ):
        assert expected in text


def test_an_unfinished_query_is_never_drawn_as_a_time(tmp_path: Path) -> None:
    figure = draw(load_results([save(tmp_path, 20_000, 5)]), tmp_path / "chart.svg")
    [panel] = figure.axes
    drawn = {line.get_gid(): np.asarray(line.get_xdata()).tolist() for line in panel.lines if line.get_gid()}
    assert drawn["sql simple"] == [1]
    assert drawn["sql optimised"] == [1, 2]


def test_a_missing_result_is_an_error(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        load_results([tmp_path / "missing.json"])
