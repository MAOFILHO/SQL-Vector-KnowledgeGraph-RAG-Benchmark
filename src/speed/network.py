"""Generate the network for the speed track. Ported from references/bench_sparse.py."""

from dataclasses import dataclass

import numpy as np

HUB_SHARE = 0.3  # this part of the links goes to a few popular nodes
HUB_SKEW = 1.6


@dataclass(frozen=True)
class Network:
    """One-way links between the nodes 0 to nodes - 1, without duplicates."""

    nodes: int
    links: list[tuple[int, int]]
    seed: int

    def starts(self, count: int) -> list[int]:
        """The nodes from which the queries start. Each has at least one outgoing link."""
        sources = np.unique([source for source, _ in self.links])
        chosen = np.random.default_rng(self.seed).choice(sources, count, replace=False)
        return [int(node) for node in chosen]


def generate(nodes: int, links_per_node: int, seed: int) -> Network:
    """The same arguments always give the same network. `links_per_node` is an average."""
    rng = np.random.default_rng(seed)
    wanted = nodes * links_per_node
    # Twice as many as needed, because duplicates are dropped.
    popular = rng.zipf(HUB_SKEW, wanted * 2) % nodes
    source = rng.integers(0, nodes, wanted * 2)
    target = np.where(
        rng.random(wanted * 2) < HUB_SHARE, popular, rng.integers(0, nodes, wanted * 2)
    )
    pairs = np.column_stack([source, target])[source != target]
    _, first = np.unique(pairs, axis=0, return_index=True)
    links = pairs[np.sort(first)][:wanted]
    if len(links) < wanted:
        raise ValueError(
            f"{nodes} nodes cannot have {links_per_node} links each here. "
            "Use more nodes or fewer links."
        )
    return Network(nodes, [(int(a), int(b)) for a, b in links], seed)
