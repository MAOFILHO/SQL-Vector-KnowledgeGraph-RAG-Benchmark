"""What only the speed track's Neo4j needs. Needs Docker."""

import time

import pytest

from src.config import load_config
from src.containers import other_containers
from src.speed.compare import compare
from src.speed.engines import QueryTimeout, open_neo4j
from src.speed.network import generate

NEO4J = load_config().neo4j
NETWORK = generate(2_000, 10, seed=7)
# Would take hours.
ENDLESS = "UNWIND range(1, 1000000000) AS a UNWIND range(1, 1000) AS b RETURN count(*)"


def test_first_queries_are_planned_well_and_a_query_that_ignores_the_limit_is_cut_off() -> None:
    # Our own cut-off comes before the server's limit here, as if the server ignored it.
    with open_neo4j(
        NEO4J, limit_seconds=60, name="test-cut-off", port_offset=7, cut_off_seconds=3
    ) as neo4j:
        neo4j.load(NETWORK)
        cells = list(compare([neo4j], NETWORK.starts(5), [3], limit_seconds=60))
        assert [cell.status for cell in cells] == ["finished", "finished"]
        simple, optimised = (cell.median_ms or 0 for cell in cells)
        # With out-of-date statistics, the simple query searched backwards from every node.
        assert simple < 10 * optimised

        start = NETWORK.starts(1)[0]
        before = neo4j.reached("optimised", start, 6)
        with pytest.raises(QueryTimeout):
            neo4j.ask(ENDLESS)
        assert neo4j.reached("optimised", start, 6) == before


def test_stopping_the_run_does_not_wait_for_a_running_query() -> None:
    begin = time.monotonic()
    with (
        pytest.raises(KeyboardInterrupt),
        open_neo4j(NEO4J, limit_seconds=300, name="test-stop", port_offset=8) as neo4j,
    ):
        neo4j._worker.submit(neo4j._run, ENDLESS, None)
        time.sleep(1)
        raise KeyboardInterrupt
    assert time.monotonic() - begin < 60
    assert not [name for name in other_containers("no-project") if "test-stop" in name]
