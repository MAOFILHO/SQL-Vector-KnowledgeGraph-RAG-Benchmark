import numpy as np
import pytest

from src.speed.network import generate


def test_same_seed_gives_the_same_network() -> None:
    first, second = generate(500, 10, seed=7), generate(500, 10, seed=7)
    assert first.links == second.links
    assert first.starts(10) == second.starts(10)


def test_another_seed_gives_another_network() -> None:
    assert generate(500, 10, seed=7).links != generate(500, 10, seed=8).links


def test_network_has_the_size_asked_for() -> None:
    network = generate(500, 10, seed=7)
    assert len(network.links) == len(set(network.links)) == 5_000
    assert all(a != b and 0 <= a < 500 and 0 <= b < 500 for a, b in network.links)


def test_some_nodes_are_hubs() -> None:
    incoming = np.bincount([b for _, b in generate(2_000, 10, seed=7).links])
    assert incoming.max() > 20 * np.median(incoming)


def test_starts_are_different_nodes_with_outgoing_links() -> None:
    network = generate(500, 10, seed=7)
    starts = network.starts(10)
    assert len(set(starts)) == 10
    assert set(starts) <= {a for a, _ in network.links}


def test_a_network_that_cannot_exist_is_refused() -> None:
    with pytest.raises(ValueError, match="links"):
        generate(10, 50, seed=7)
