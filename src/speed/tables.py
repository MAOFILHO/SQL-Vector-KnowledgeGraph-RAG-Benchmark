"""Print the tables of results/speed-summary.md from the saved runs: `python -m src.speed.tables`."""

from collections.abc import Sequence
from pathlib import Path
from statistics import median
from typing import Any

from src.config import ROOT
from src.speed.__main__ import RUN_3, SWEEP
from src.speed.chart import load_results
from src.speed.engines import Style

RUN_2 = ROOT / "results/speed"
RUN_1 = RUN_2 / "run-1-default-postgres-memory"
HOPS = range(1, 7)
# The simple style is left out: it is there to show what a careless query costs.
POSTGRES_STYLES: dict[Style, str] = {"optimised": "recursive", "traversal": "traversal"}
COLUMNS: dict[tuple[str, Style], str] = {
    ("postgres", "optimised"): "Postgres recursive",
    ("postgres", "traversal"): "Postgres traversal",
    ("duckdb", "optimised"): "DuckDB",
    ("neo4j", "optimised"): "Neo4j",
}
HOP_HEADER = "".join(f" {hops} hop{'s' * (hops > 1)} |" for hops in HOPS)


def crossover(postgres: Sequence[float], neo4j: Sequence[float]) -> int | None:
    """The first hop count from which Neo4j is faster at every deeper one too."""
    first = None
    for hops in range(len(postgres), 0, -1):
        if neo4j[hops - 1] >= postgres[hops - 1]:
            break
        first = hops
    return first


def load_run(folder: Path) -> list[dict[str, Any]]:
    return load_results(folder / f"{n}-nodes-{k}-links-6-hops-seed-7.json" for n, k in SWEEP)


def medians(result: dict[str, Any], engine: str, style: Style = "optimised") -> list[float]:
    return [
        cell["median_ms"]
        for cell in result["cells"]
        if (cell["engine"], cell["style"], cell["status"]) == (engine, style, "finished")
    ]


def fastest_postgres(result: dict[str, Any]) -> list[tuple[float, str]]:
    """For each hop count, the lowest median of the two Postgres styles, and which style it was."""
    by_style = [
        [(time, name) for time in medians(result, "postgres", style)]
        for style, name in POSTGRES_STYLES.items()
    ]
    return [min(pair) for pair in zip(*by_style, strict=True)]


def in_ms(value: float) -> str:
    return f"{value:,.1f} ms" if value < 100 else f"{value:,.0f} ms"


def markdown(header: Sequence[str], rows: Sequence[Sequence[str]]) -> str:
    lines = [header, ["---"] * len(header), *rows]
    return "\n".join(f"| {' | '.join(line)} |" for line in lines)


def hops_table(result: dict[str, Any], slowest: bool = False) -> str:
    """Every hop count, with the lowest median of each row in bold."""
    cells = {(c["engine"], c["style"], c["hops"]): c for c in result["cells"]}
    rows = []
    for hops in HOPS:
        row = [cells[engine, style, hops] for engine, style in COLUMNS]
        best = in_ms(min(c["median_ms"] for c in row))
        shown = [in_ms(c["median_ms"]) for c in row]
        rows.append([str(hops), *(
            (f"**{text}**" if text == best else text)
            + (f" ({in_ms(c['slowest_ms'])})" if slowest else "")
            for text, c in zip(shown, row, strict=True)
        )])  # fmt: skip
    return markdown(["Hops", *COLUMNS.values()], rows)


def crossover_table(run: Sequence[dict[str, Any]]) -> str:
    """Where Neo4j gets ahead of the fastest Postgres style, and of the recursive one."""
    rows = []
    for result in run:
        neo4j, fastest = medians(result, "neo4j"), fastest_postgres(result)
        recursive = medians(result, "postgres")
        row = [network_name(result)]
        first = crossover([time for time, _ in fastest], neo4j)
        time, style = fastest[(first or len(HOPS)) - 1]
        row += [_from(first), style, _pair(time, neo4j, first)]
        first = crossover(recursive, neo4j)
        row += [_from(first), _pair(recursive[(first or len(HOPS)) - 1], neo4j, first)]
        rows.append(row)
    return markdown(
        [
            "Generated network",
            "Neo4j is ahead of the fastest Postgres style from",
            "Postgres style used there",
            "Postgres vs Neo4j there",
            "Neo4j is ahead of the recursive query from",
            "Recursive vs Neo4j there",
        ],
        rows,
    )


def _from(first: int | None) -> str:
    return "never" if first is None else "1 hop" if first == 1 else f"{first} hops"


def _pair(postgres: float, neo4j: Sequence[float], first: int | None) -> str:
    at = "" if first else f" at {len(HOPS)} hops"
    return f"{in_ms(postgres)} vs {in_ms(neo4j[(first or len(HOPS)) - 1])}{at}"


def network_name(result: dict[str, Any]) -> str:
    network = result["network"]
    return f"{network['nodes']:,} nodes, {network['links_per_node']} links each"


def main() -> None:
    third = load_run(RUN_3)
    for result in third:
        print(f"\nRun 3, {network_name(result)}, median time\n\n{hops_table(result)}")
    print(f"\nRun 3, crossover\n\n{crossover_table(third)}\n\nRun 3, largest leads")
    for name in ("fastest", "recursive", "traversal"):
        leads = []
        for result in third:
            by_style = {
                "fastest": fastest_postgres(result),
                "recursive": [(t, "recursive") for t in medians(result, "postgres")],
                "traversal": [(t, "traversal") for t in medians(result, "postgres", "traversal")],
            }
            for hops, (p, style), n in zip(HOPS, by_style[name], medians(result, "neo4j"), strict=True):
                leads.append(
                    (p / n, f"{network_name(result)}, {_from(hops)}, {style} ({in_ms(p)} vs {in_ms(n)})")
                )
        (low, where_low), (high, where_high) = min(leads), max(leads)
        print(f"- Against {name}: Neo4j {high:.1f}x at {where_high}; ", end="")
        print(f"Postgres {1 / low:.1f}x at {where_low}")

    print("\nRecursive Postgres, DuckDB and Neo4j: run 2 → run 3, median change")
    for engine in ("postgres", "duckdb", "neo4j"):
        ratios = [
            b / a
            for two, three in zip(load_run(RUN_2), third, strict=True)
            for a, b in zip(medians(two, engine), medians(three, engine), strict=True)
        ]
        print(f"- {engine}: {median(ratios) - 1:+.0%}, from {min(ratios) - 1:+.0%} to {max(ratios) - 1:+.0%}")

    runs = (load_run(RUN_1), load_run(RUN_2))

    print("\n| Network | Run 1 | Run 2 | Run 2: Postgres / Neo4j before | from there |")
    print("|---|---|---|---|---|")
    for pair in zip(*runs, strict=True):
        found = [crossover(medians(r, "postgres"), medians(r, "neo4j")) for r in pair]
        postgres, neo4j = medians(pair[1], "postgres"), medians(pair[1], "neo4j")
        at = found[1]
        times = [
            f"{postgres[hops - 1]:.1f} / {neo4j[hops - 1]:.1f} ms" if hops else "-"
            for hops in ((at - 1, at) if at else (6, 0))
        ]
        named = [f"{hops} hops" if hops else "never" for hops in found]
        print(f"| {network_name(pair[0])} | {' | '.join(named + times)} |")

    for engine in ("postgres", "duckdb", "neo4j"):
        print(f"\nOptimised {engine}: run 1 → run 2, median ms\n\n| Network |{HOP_HEADER}")
        print("|---|" + "---|" * len(HOPS))
        for first, second in zip(*runs, strict=True):
            cells = [
                f"{a:.1f} → {b:.1f} ({b / a - 1:+.0%})"
                for a, b in zip(medians(first, engine), medians(second, engine), strict=True)
            ]
            print(f"| {network_name(first)} | {' | '.join(cells)} |")

    print("\nLargest gaps between Postgres and Neo4j")
    styles: tuple[Style, ...] = ("optimised", "simple")
    for number, run in enumerate(runs, start=1):
        for style in styles:
            gaps = [
                (p / n, f"{network_name(result)}, {hops} hops ({p:.1f} / {n:.1f} ms)")
                for result in run
                for hops, (p, n) in enumerate(
                    zip(medians(result, "postgres", style), medians(result, "neo4j", style)), 1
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
                        f"- Run {number}, {network_name(result)}, {cell['engine']} {cell['style']}, "
                        f"{cell['hops']} hops: {cell['status']}. {text}"
                    )


if __name__ == "__main__":
    main()
