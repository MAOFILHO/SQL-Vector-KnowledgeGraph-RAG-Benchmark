"""Save how many nodes the sweep's queries reached: `python -m src.speed.reached`.

Counted here in plain Python on the same generated networks and starts. No database is used.
"""

import statistics

import numpy as np

from src.config import ROOT
from src.speed.__main__ import STARTS, SWEEP
from src.speed.network import Network, generate

SEED = 7  # as in the saved sweep
DEPTH = 6
OUTPUT = ROOT / "results/speed/nodes-reached.md"


def count_reached(network: Network, start: int, depth: int) -> list[int]:
    """The nodes within 1, 2, ... `depth` hops of `start`, without the start itself."""
    source, target = np.array(network.links).T
    reached = np.zeros(network.nodes, dtype=bool)
    reached[start] = True
    counts = []
    for _ in range(depth):
        reached[target[reached[source]]] = True
        counts.append(int(reached.sum()) - 1)
    return counts


def main() -> None:
    lines = [
        "# Nodes reached",
        "",
        f"The median number of different nodes within k hops, over the {STARTS} starts of the speed "
        "sweep. The start itself is not counted. The percentage is the share of all nodes.",
        "",
        "Written by `uv run python -m src.speed.reached`, which counts in plain Python on the same "
        "generated networks, without a database.",
        "",
        "| Network |" + "".join(f" {hops} hop{'s' * (hops > 1)} |" for hops in range(1, DEPTH + 1)),
        "|---|" + "---|" * DEPTH,
    ]
    for nodes, links in SWEEP:
        network = generate(nodes, links, SEED)
        counts = [count_reached(network, start, DEPTH) for start in network.starts(STARTS)]
        medians = [statistics.median(column) for column in zip(*counts, strict=True)]
        cells = "".join(f" {median:,.0f} ({median / nodes:.1%}) |" for median in medians)
        lines.append(f"| {nodes:,} nodes, {links} links each |{cells}")
    OUTPUT.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"Saved in {OUTPUT}")


if __name__ == "__main__":
    main()
