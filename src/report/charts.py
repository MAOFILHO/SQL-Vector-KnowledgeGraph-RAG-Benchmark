"""The charts of the report. The same results always give the same files."""

from collections.abc import Mapping
from pathlib import Path
from typing import Any, Literal

import matplotlib
from matplotlib.figure import Figure

from src.speed.chart import COLOURS
from src.speed.engines import Style
from src.speed.tables import COLUMNS, HOPS, medians, network_name

# Postgres and Neo4j have the colours of the full speed chart, and their arms have the same ones.
ENGINES = {"postgres": "Postgres", "duckdb": "DuckDB", "neo4j": "Neo4j"}
ENGINE_COLOURS = dict(zip(ENGINES, COLOURS, strict=True))
ARM_COLOURS = {
    "sql": ENGINE_COLOURS["postgres"],
    "vector": "#a55aa0",
    "kg": ENGINE_COLOURS["neo4j"],
    "router": "#7a7a7a",
}
BAR = 0.19


def solved_chart(
    solved: Mapping[str, Mapping[str, tuple[int, int]]],  # by question type, then by arm
    names: Mapping[str, str],
    unreliable: str | None,
    path: Path,
) -> None:
    figure = Figure(figsize=(11, 4.8), layout="constrained")
    panel = figure.add_subplot()
    for place, (type_, by_arm) in enumerate(solved.items()):
        for number, (arm, (right, asked)) in enumerate(by_arm.items()):
            left = place + (number - (len(by_arm) - 1) / 2) * BAR
            panel.bar(
                left,
                right / asked,
                width=BAR * 0.92,
                color=ARM_COLOURS[arm],
                alpha=0.45 if type_ == unreliable else 1,
                hatch="///" if type_ == unreliable else None,
                edgecolor="white",
                label=names[arm] if place == 0 else None,
            )
            panel.text(left, right / asked + 0.012, str(right), ha="center", va="bottom", fontsize=8)
    labels = [
        f"{type_}\n(of {next(iter(by_arm.values()))[1]})"
        + ("\nNOT RELIABLE" if type_ == unreliable else "")
        for type_, by_arm in solved.items()
    ]
    panel.set_xticks(range(len(solved)), labels)
    panel.set_yticks([0, 0.25, 0.5, 0.75, 1], ["0%", "25%", "50%", "75%", "100%"])
    panel.set_ylim(0, 1.08)
    panel.grid(axis="y", color="0.9")
    panel.set_axisbelow(True)
    panel.spines[["top", "right"]].set_visible(False)
    panel.set_title("Questions solved, by question type (the number above each bar is the count)")
    figure.legend(loc="outside lower center", ncols=len(ARM_COLOURS))
    _save(figure, path)


def speed_chart(result: dict[str, Any], path: Path) -> None:
    """Both good styles of Postgres and the optimised query of the others, for one network."""
    figure = Figure(figsize=(7.5, 4.4), layout="constrained")
    panel = figure.add_subplot()
    lines: dict[Style, Literal["-", "--"]] = {"optimised": "--", "traversal": "-"}
    for (engine, style), name in COLUMNS.items():
        panel.plot(
            HOPS,
            medians(result, engine, style),
            color=ENGINE_COLOURS[engine],
            linestyle=lines[style] if engine == "postgres" else "-",
            marker="o",
            markersize=4,
            linewidth=2,
            label=name,
        )
    panel.set_yscale("log")
    panel.set_ylim(0.2, 2_000)
    panel.set_yticks([1, 10, 100, 1_000], ["1 ms", "10 ms", "100 ms", "1 second"])
    panel.set_yticks([], minor=True)
    panel.set_xticks(HOPS)
    panel.set_xlabel("hops from the start")
    panel.set_ylabel("median time (each step is 10 times more)")
    panel.grid(axis="y", color="0.9")
    panel.spines[["top", "right"]].set_visible(False)
    panel.set_title(f"{network_name(result)}: lower is faster")
    panel.legend(frameon=False)
    _save(figure, path)


def _save(figure: Figure, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with matplotlib.rc_context({"svg.fonttype": "none", "svg.hashsalt": path.stem}):
        figure.savefig(path, metadata={"Date": None})
