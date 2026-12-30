"""The network of companies and their directors, for the multi-hop questions."""

import random
from collections.abc import Sequence

import networkx as nx

from src.gold.records import Records

# A person's ID can be the same number as a company's, so a node says which one it is.
Node = tuple[str, int]


class Network:
    def __init__(self, records: Records) -> None:
        self.records = records
        self._graph: nx.Graph[Node] = nx.Graph()
        for company, directors in sorted(records.directors.items()):
            for director in sorted(directors):
                self._graph.add_edge(("company", company), ("director", director))

    def companies(self) -> list[int]:
        return sorted(number for kind, number in self._graph if kind == "company")

    def board_hops(self, start: int, end: int) -> int | None:
        """None if no chain of directors joins the two companies."""
        try:
            links = nx.shortest_path_length(self._graph, ("company", start), ("company", end))
        except (nx.NetworkXNoPath, nx.NodeNotFound):
            return None
        return int(links) // 2

    def at_board_hops(self, start: int, hops: int) -> list[int]:
        """The companies whose shortest chain from `start` has exactly this many board hops."""
        reached = nx.single_source_shortest_path_length(
            self._graph, ("company", start), cutoff=2 * hops
        )
        return sorted(number for (_, number), links in reached.items() if links == 2 * hops)

    def a_shortest_path(self, start: int, end: int, choose: random.Random) -> list[int]:
        """One of the shortest paths: company, director, company ..."""
        left = nx.single_source_shortest_path_length(self._graph, ("company", end))
        node: Node = ("company", start)
        path = [node]
        while left[node]:
            node = choose.choice(sorted(n for n in self._graph[node] if left[n] == left[node] - 1))
            path.append(node)
        return [number for _, number in path]

    def is_shortest_path(self, answer: Sequence[str], start: int, end: int) -> bool:
        """Any path passes if its length is right and every link exists in the data."""
        if not all(item.strip().isdecimal() for item in answer):
            return False
        path = [
            ("director" if position % 2 else "company", int(item))
            for position, item in enumerate(answer)
        ]
        hops = self.board_hops(start, end)
        return (
            hops is not None
            and len(path) == 2 * hops + 1
            and path[0] == ("company", start)
            and path[-1] == ("company", end)
            and all(self._graph.has_edge(a, b) for a, b in zip(path, path[1:]))
        )
