from src.speed.network import Network
from src.speed.reached import count_reached


def test_counts_the_nodes_within_each_depth_without_the_start() -> None:
    # 0 -> 1 -> 3 -> 4, also 0 -> 2 -> 3, and 4 -> 0 closes a circle. 5 cannot be reached.
    links = [(0, 1), (0, 2), (1, 3), (2, 3), (3, 4), (4, 0), (5, 0)]
    network = Network(nodes=6, links=links, seed=0)
    assert count_reached(network, start=0, depth=4) == [2, 3, 4, 4]
    assert count_reached(network, start=5, depth=2) == [1, 3]
