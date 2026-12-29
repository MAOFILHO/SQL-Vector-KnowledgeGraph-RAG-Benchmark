import pytest

from src.speed.tables import crossover


@pytest.mark.parametrize(
    ("postgres", "neo4j", "expected"),
    [
        ([1, 2, 9, 30], [2, 3, 4, 5], 3),
        ([1, 4, 2, 30], [2, 3, 4, 5], 4),  # ahead at 2 hops, but not to stay
        ([1, 1, 1, 1], [2, 2, 2, 2], None),
    ],
)
def test_crossover_is_where_neo4j_becomes_faster_and_stays_faster(
    postgres: list[float], neo4j: list[float], expected: int | None
) -> None:
    assert crossover(postgres, neo4j) == expected
