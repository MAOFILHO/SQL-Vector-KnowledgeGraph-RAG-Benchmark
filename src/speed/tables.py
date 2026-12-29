"""Print the tables of results/speed-summary.md from both saved runs: `python -m src.speed.tables`."""

from collections.abc import Sequence
from pathlib import Path
from typing import Any

from src.config import ROOT
from src.speed.__main__ import SWEEP
from src.speed.chart import load_results
from src.speed.engines import Style

RUN_2 = ROOT / "results/speed"
RUN_1 = RUN_2 / "run-1-default-postgres-memory"
HOPS = range(1, 7)
HOP_HEADER = "".join(f" {hops} hop{'s' * (hops > 1)} |" for hops in HOPS)


def crossover(postgres: Sequence[float], neo4j: Sequence[float]) -> int | None:
    """The first hop count from which Neo4j is faster at every deeper one too."""
    first = None
    for hops in range(len(postgres), 0, -1):
        if neo4j[hops - 1] >= postgres[hops - 1]:
            break
        first = hops
    return first


def _load(folder: Path) -> list[dict[str, Any]]:
    return load_results(folder / f"{n}-nodes-{k}-links-6-hops-seed-7.json" for n, k in SWEEP)


def _medians(result: dict[str, Any], engine: str, style: Style = "optimised") -> list[float]:
    return [
        cell["median_ms"]
        for cell in result["cells"]
        if (cell["engine"], cell["style"], cell["status"]) == (engine, style, "finished")
    ]


def _name(result: dict[str, Any]) -> str:
    network = result["network"]
    return f"{network['nodes']:,} nodes, {network['links_per_node']} links each"


def main() -> None:
    runs = (_load(RUN_1), _load(RUN_2))

    print("\n| Network | Run 1 | Run 2 | Run 2: Postgres / Neo4j before | from there |")
    print("|---|---|---|---|---|")
    for pair in zip(*runs, strict=True):
        found = [crossover(_medians(r, "postgres"), _medians(r, "neo4j")) for r in pair]
        postgres, neo4j = _medians(pair[1], "postgres"), _medians(pair[1], "neo4j")
        at = found[1]
        times = [
            f"{postgres[hops - 1]:.1f} / {neo4j[hops - 1]:.1f} ms" if hops else "-"
            for hops in ((at - 1, at) if at else (6, 0))
        ]
        named = [f"{hops} hops" if hops else "never" for hops in found]
        print(f"| {_name(pair[0])} | {' | '.join(named + times)} |")

    for engine in ("postgres", "duckdb", "neo4j"):
        print(f"\nOptimised {engine}: run 1 → run 2, median ms\n\n| Network |{HOP_HEADER}")
        print("|---|" + "---|" * len(HOPS))
        for first, second in zip(*runs, strict=True):
            cells = [
                f"{a:.1f} → {b:.1f} ({b / a - 1:+.0%})"
                for a, b in zip(_medians(first, engine), _medians(second, engine), strict=True)
            ]
            print(f"| {_name(first)} | {' | '.join(cells)} |")

    print("\nLargest gaps between Postgres and Neo4j")
    styles: tuple[Style, ...] = ("optimised", "simple")
    for number, run in enumerate(runs, start=1):
        for style in styles:
            gaps = [
                (p / n, f"{_name(result)}, {hops} hops ({p:.1f} / {n:.1f} ms)")
                for result in run
                for hops, (p, n) in enumerate(
                    zip(_medians(result, "postgres", style), _medians(result, "neo4j", style)), 1
                )
            ]
            (low, where_low), (high, where_high) = min(gaps), max(gaps)
            print(f"- Run {number}, {style}: Neo4j {high:.1f}x at {where_high}; ", end="")
            print(f"Postgres {1 / low:.1f}x at {where_low}")

    print("\nQueries that did not finish")
    for number, run in enumerate(runs, start=1):
        for result in run:
            for cell in result["cells"]:
                if cell["status"] not in ("finished", "skipped"):
                    text = (cell.get("error") or "error text not saved").splitlines()[0]
                    print(
                        f"- Run {number}, {_name(result)}, {cell['engine']} {cell['style']}, "
                        f"{cell['hops']} hops: {cell['status']}. {text}"
                    )


if __name__ == "__main__":
    main()
