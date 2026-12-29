# 19: Compare engine speed at one link density

**What to build:** One command generates a network, loads it into Postgres, DuckDB and Neo4j, and times queries at 1 to 6 hops in a simple and an optimised style. It confirms that all engines give the same answers.

**Blocked by:** 02 (Load the same facts into Neo4j)

**Status:** ready-for-agent

- [ ] The two earlier scripts are ported, not run as they are. Neo4j replaces Kuzu
- [ ] Generated data goes into separate speed-track databases, never the benchmark ones, which stay loaded and read-only
- [ ] The same seed gives the same network
- [ ] The run fails if engines that finished return different answers
- [ ] Queries stop after 60 seconds and are reported as timeouts. Deeper hops for that style, engine and density are marked as skipped
- [ ] Median and slowest time are saved, with warm cache, one user and the machine used
- [ ] This ticket uses a small network to prove that the command works. The full sizes are in ticket 20
- [ ] No other Docker container is stopped without asking the owner
- [ ] The speed track and the test run (ticket 18) never run at the same time
