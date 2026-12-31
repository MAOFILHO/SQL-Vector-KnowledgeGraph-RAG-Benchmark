"""Draw the speed sweep from its saved results: time against hops, one panel per network."""

import json
import math
from collections.abc import Iterable, Sequence
from pathlib import Path
from typing import Any, Literal

import matplotlib
from matplotlib.axes import Axes
from matplotlib.figure import Figure
from matplotlib.lines import Line2D

from src.speed.compare import Status
from src.speed.engines import Style

COLUMNS = 3
COLOURS = ("#336791", "#e08a00", "#2a9d4a")  # one per engine, in the order of the results
LINES: dict[Style, Literal["-", "--", "-."]] = {"simple": "--", "optimised": "-", "traversal": "-."}
MARKS: dict[Status, str] = {"timeout": "X", "out of space": "s", "skipped": "o"}
ROW_HEIGHT = 1.7  # each query style has its own row of marks above the limit, on a log scale


def load_results(paths: Iterable[Path]) -> list[dict[str, Any]]:
    return [json.loads(path.read_text(encoding="utf-8")) for path in paths]


def draw(results: Sequence[dict[str, Any]], path: Path) -> Figure:
    rows = math.ceil(len(results) / COLUMNS)
    figure = Figure(figsize=(14, 4.6 * rows + 1.6), layout="constrained")
    for number, result in enumerate(results, start=1):
        _panel(figure.add_subplot(rows, COLUMNS, number), result)

    first = results[0]
    limit = first["limit_seconds"]
    figure.suptitle(
        "Time to count the nodes within k hops (lower is faster)\n"
        f"Median, warm cache, one user, {first['machine']['processor']}. "
        "DuckDB runs directly on the machine; Postgres and Neo4j run in Docker, "
        "behind a network connection.",
        fontsize=11,
    )
    handles = [
        Line2D([], [], color=colour, linestyle=LINES[style], marker=".", label=f"{engine} {style}")
        for engine, colour in _colours(first).items()
        for style in _styles(first, engine)
    ]
    meanings: dict[Status, str] = {
        "timeout": f"timeout (stopped at {limit} s)",
        "out of space": "out of space",
        "skipped": "skipped (a shallower query did not finish)",
    }
    handles += [
        Line2D([], [], linestyle="", marker=mark, color="0.3", label=meanings[status],
               markerfacecolor="none" if status == "skipped" else "0.3")
        for status, mark in MARKS.items()
    ]  # fmt: skip
    figure.legend(handles=handles, loc="outside lower center", ncols=3)
    # Text stays text, and the same results always give the same file.
    with matplotlib.rc_context({"svg.fonttype": "none", "svg.hashsalt": "speed"}):
        figure.savefig(path, metadata={"Date": None})
    return figure


def _colours(result: dict[str, Any]) -> dict[str, str]:
    engines = dict.fromkeys(cell["engine"] for cell in result["cells"])
    if len(engines) > len(COLOURS):
        raise ValueError(f"The chart has colours for only {len(COLOURS)} engines")
    return dict(zip(engines, COLOURS, strict=False))


def _styles(result: dict[str, Any], engine: str) -> list[Style]:
    return list(dict.fromkeys(c["style"] for c in result["cells"] if c["engine"] == engine))


def _panel(panel: Axes, result: dict[str, Any]) -> None:
    network = result["network"]
    limit_ms = result["limit_seconds"] * 1000
    row = 0
    for engine, colour in _colours(result).items():
        for style in _styles(result, engine):
            cells = [c for c in result["cells"] if (c["engine"], c["style"]) == (engine, style)]
            done = [c for c in cells if c["status"] == "finished"]
            panel.plot(
                [c["hops"] for c in done],
                [c["median_ms"] for c in done],
                color=colour,
                linestyle=LINES[style],
                marker=".",
                gid=f"{engine} {style}",
            )
            row += 1
            height = limit_ms * ROW_HEIGHT**row
            unfinished = [c for c in cells if c["status"] != "finished"]
            panel.plot(
                [c["hops"] for c in unfinished],
                [height] * len(unfinished),
                color=colour,
                linestyle=LINES[style],
                linewidth=0.7,
            )
            for cell in unfinished:
                panel.plot(
                    cell["hops"],
                    height,
                    color=colour,
                    marker=MARKS[cell["status"]],
                    markerfacecolor="white" if cell["status"] == "skipped" else colour,
                    markersize=6,
                )
    panel.set_yscale("log")
    panel.set_ylim(0.2, limit_ms * ROW_HEIGHT ** (row + 1))
    panel.axhspan(limit_ms, panel.get_ylim()[1], color="0.93", zorder=0)
    panel.text(
        0.02, 0.985, "did not finish", transform=panel.transAxes, va="top", fontsize=8, color="0.4"
    )
    panel.set_yticks(
        [1, 10, 100, 1_000, 10_000, 60_000], ["1 ms", "10 ms", "100 ms", "1 s", "10 s", "60 s"]
    )
    panel.set_yticks([], minor=True)
    panel.set_xticks(sorted({c["hops"] for c in result["cells"]}))
    panel.set_xlabel("hops")
    panel.grid(axis="y", color="0.9")
    panel.set_title(f"{network['nodes']:,} nodes, {network['links_per_node']} links each")
