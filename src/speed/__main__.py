"""`make speed`: time the same question on Postgres, DuckDB and Neo4j, on a generated network."""

import argparse
import json
import os
import platform
import subprocess
import sys
from collections.abc import Sequence
from contextlib import nullcontext
from dataclasses import asdict
from datetime import date
from pathlib import Path

import duckdb
import psycopg
from neo4j.exceptions import DriverError, Neo4jError

from src.config import ROOT, load_config
from src.containers import ContainerError, docker_resources, other_containers, stopped
from src.lock import AlreadyRunning, run_alone
from src.speed.chart import draw, load_results
from src.speed.compare import AnswersDiffer, Cell, compare
from src.speed.engines import (
    Postgres,
    open_duckdb,
    open_neo4j,
    open_postgres,
)
from src.speed.network import generate

LIMIT_SECONDS = 60
STARTS = 10


class OthersRunning(Exception):
    """Containers of other projects would distort the sweep."""


# Nodes and links per node (SPEC section 7). The last one matches the earlier sparse test.
# Runs 1 and 2 are kept as they were. Run 3 added the traversal style of Postgres.
RUN_3 = ROOT / "results/speed/run-3-postgres-traversal"
PLANS_FOR = (20_000, 100)  # the densest network, where the way the SQL is written matters most
SWEEP = [(20_000, 5), (20_000, 10), (20_000, 25), (20_000, 50), (20_000, 100), (200_000, 10)]


def main(arguments: Sequence[str] | None = None) -> None:
    options = _options(arguments)
    with run_alone("speed track"):
        if options.sweep:
            _sweep(options)
        else:
            _run(options, options.nodes, options.links)


def _options(arguments: Sequence[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="python -m src.speed", description=__doc__)
    parser.add_argument("--nodes", type=int, default=2_000)
    parser.add_argument("--links", type=int, default=10, help="average links per node")
    parser.add_argument("--hops", type=int, default=6, help="deepest query")
    parser.add_argument("--seed", type=int, default=7, help="same seed, same network")
    parser.add_argument(
        "--sweep", action="store_true", help="time the six fixed networks instead of --nodes and --links, and draw the chart"
    )
    parser.add_argument(
        "--stop-others",
        action="store_true",
        help="with --sweep: stop other projects' containers, and start them again at the end",
    )
    parser.add_argument("--output", type=Path, help="folder for the results")
    options = parser.parse_args(arguments)
    if options.output is None:
        options.output = RUN_3 if options.sweep else ROOT / "results/speed"
    if options.stop_others and not options.sweep:
        parser.error("--stop-others works only with --sweep")
    return options


def _sweep(options: argparse.Namespace) -> None:
    others = other_containers(load_config().neo4j.project)
    if others and not options.stop_others:
        raise OthersRunning(
            f"These containers of other projects are running: {', '.join(others)}. They would "
            "distort the times. Stop them yourself, or add --stop-others to stop them now and "
            "start them again at the end."
        )
    with stopped(others) if others else nullcontext():
        saved = [_run(options, nodes, links) for nodes, links in SWEEP]
    chart = options.output / "sweep.svg"
    draw(load_results(saved), chart)
    print(f"\nChart saved in {chart}")


def _run(options: argparse.Namespace, nodes: int, links: int) -> Path:
    """Time one network and return the file with its results."""
    config = load_config()
    others = other_containers(config.neo4j.project)
    if others:
        print(f"Other containers are running and may slow this down: {', '.join(others)}")
    network = generate(nodes, links, options.seed)
    print(f"Generated {network.nodes:,} nodes with {len(network.links):,} links. Loading ...")

    with (
        open_postgres(LIMIT_SECONDS) as postgres,
        open_duckdb(LIMIT_SECONDS) as duck,
        open_neo4j(config.neo4j, LIMIT_SECONDS) as neo4j,
    ):
        engines = (postgres, duck, neo4j)
        for engine in engines:
            engine.load(network)
        cells = []
        depths = range(1, options.hops + 1)
        for cell in compare(engines, network.starts(STARTS), depths, LIMIT_SECONDS):
            print(f"  {_hops(cell.hops)}, {cell.engine} {cell.style}: {_describe(cell)}", flush=True)
            cells.append(cell)
        if options.sweep and (nodes, links) == PLANS_FOR:  # after the timing, so it changes no time
            _save_plans(postgres, network.starts(1)[0], options.hops, options.output)
        versions = {engine.name: engine.version for engine in engines}
        settings = {engine.name: engine.settings for engine in engines}

    # Reached only if all answers agree, so a saved result is always a checked one.
    result = {
        "date": date.today().isoformat(),
        "network": {
            "nodes": network.nodes,
            "links": len(network.links),
            "links_per_node": links,
            "seed": network.seed,
        },
        "limit_seconds": LIMIT_SECONDS,
        "users": 1,
        "cache": "warm",
        "machine": _machine(),
        "engines": versions,
        "engine_settings": settings,
        "duckdb_runs": "inside the Python process, without Docker or a network connection",
        "other_containers_running": others,
        "cells": [asdict(cell) for cell in cells],
    }
    path: Path = options.output / (
        f"{network.nodes}-nodes-{links}-links-{options.hops}-hops-seed-{network.seed}.json"
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    _print_table(cells, depths)
    print("\nAll engines that finished gave the same answers.")
    for hops in depths:
        finished = {c.engine for c in cells if c.hops == hops and c.status == "finished"}
        if len(finished) < 2:
            print(f"Not checked at {_hops(hops)}: fewer than two engines finished.")
    print(f"Saved in {path}")
    return path


def _save_plans(postgres: Postgres, start: int, hops: int, folder: Path) -> None:
    lines = [
        f"# Postgres query plans: {PLANS_FOR[0]:,} nodes, {PLANS_FOR[1]} links each, {_hops(hops)}",
        "",
        f"From node {start}, one of the starts of the speed sweep. Postgres wrote these plans while it "
        "ran each query, after the timing had ended. Measuring every step slows a query down, so do "
        "not compare these times with the ones in the results.",
    ]
    names = {"optimised": "Recursive query (the optimised style)", "traversal": "Traversal"}
    for style in postgres.styles:
        if style in names:
            lines += ["", f"## {names[style]}", "", "```", postgres.plan(style, start, hops), "```"]
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "query-plans.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def _hops(hops: int) -> str:
    return "1 hop" if hops == 1 else f"{hops} hops"


def _describe(cell: Cell) -> str:
    if cell.status != "finished":
        return cell.status
    return f"{cell.median_ms:,.1f} / {cell.slowest_ms:,.1f}"


def _print_table(cells: Sequence[Cell], depths: range) -> None:
    print("\nMedian / slowest time in milliseconds, warm cache, one user")
    print(f"{'':<20}" + "".join(f"{_hops(hops):>20}" for hops in depths))
    for engine in dict.fromkeys(cell.engine for cell in cells):
        for style in dict.fromkeys(cell.style for cell in cells if cell.engine == engine):
            row = [c for c in cells if (c.engine, c.style) == (engine, style)]
            print(f"{engine + ' ' + style:<20}" + "".join(f"{_describe(c):>20}" for c in row))


def _machine() -> dict[str, str | int | float | None]:
    mac = platform.system() == "Darwin"
    docker_cpus, docker_memory = docker_resources()
    return {
        "processor": (
            subprocess.check_output(
                ["sysctl", "-n", "machdep.cpu.brand_string"], text=True
            ).strip()
            if mac
            else platform.machine()
        ),
        "cpus": os.cpu_count(),
        "memory_gb": _gb(os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES")),
        "system": platform.platform(),
        "docker_cpus": docker_cpus,
        "docker_memory_gb": _gb(docker_memory),
    }


def _gb(size: int) -> float:
    return round(size / 2**30, 1)


if __name__ == "__main__":
    try:
        main()
    except (AlreadyRunning, OthersRunning) as error:
        sys.exit(str(error))
    except AnswersDiffer as error:
        sys.exit(f"The speed track failed, and nothing was saved. {error}")
    except psycopg.OperationalError as error:
        sys.exit(f"Could not use Postgres. Is it running? Try `make up`.\n{error}")
    except (DriverError, Neo4jError, ContainerError) as error:
        sys.exit(f"Could not use Neo4j or Docker. Is Docker running?\n{error}")
    except (psycopg.Error, duckdb.Error, ValueError) as error:
        sys.exit(f"The speed track failed, and nothing was saved. {error}")
