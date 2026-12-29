# 19: Compare engine speed at one link density

**What to build:** One command generates a network, loads it into Postgres, DuckDB and Neo4j, and times queries at 1 to 6 hops in a simple and an optimised style. It confirms that all engines give the same answers.

**Blocked by:** 02 (Load the same facts into Neo4j)

**Status:** resolved

- [x] The two earlier scripts are ported, not run as they are. Neo4j replaces Kuzu
- [x] Generated data goes into separate speed-track databases, never the benchmark ones, which stay loaded and read-only
- [x] The same seed gives the same network
- [x] The run fails if engines that finished return different answers
- [x] Queries stop after 60 seconds and are reported as timeouts. Deeper hops for that style, engine and density are marked as skipped
- [x] Median and slowest time are saved, with warm cache, one user and the machine used
- [x] This ticket uses a small network to prove that the command works. The full sizes are in ticket 20
- [x] No other Docker container is stopped without asking the owner
- [x] The speed track and the test run (ticket 18) never run at the same time

## Comments

- 2026-12-28: Done. Notes for later tickets:
  - `make speed` runs the small network (2,000 nodes, 10 links each, seed 7). Other sizes: `uv run python -m src.speed --nodes 20000 --links 100`. Each run saves one file in `results/speed/`, only if all answers agree.
  - Generated data: database `benchmark_speed` on the same Postgres server, a DuckDB file in a temporary folder, and a separate Neo4j container on ports 7478 and 7691. All are removed at the end.
  - **Ticket 18 must do its work inside `run_alone("test run")` from `src/lock.py`.** The speed track already does. Whichever starts second is refused.
  - Neo4j's planner makes the simple query visit each node once, so its two styles are close. Two forms that do follow every route, or search per target (a named path, `SHORTEST`), were much slower at 4 or more hops, and were not used.
  - Neo4j needs three things for fair times, all built in: new statistics after loading (without them, 312 ms instead of about 4 ms at 3 hops), the start node as a parameter (otherwise about 40 ms of planning at 1 hop), and 500 warm-up queries after a load or restart.
  - The 60-second limit has a second cut-off at 65 seconds for Neo4j queries that ignore it. It restarts the speed track's own Neo4j container.
  - Added to the spec: a status "out of space". The Docker disk has under 8 GB free and also holds the benchmark data, so a SQL query may use at most 3 GB of temporary space. It is reported separately from a timeout, and also skips deeper hops. Ticket 20 may meet it with simple SQL at 50 or 100 links per node.
  - DuckDB runs directly on the Mac. Postgres and Neo4j run in Docker behind a network connection, which adds to every query. Ticket 20 must say so beside the chart.
  - A slow query is warmed up for at most about 5 seconds, and repeated until its timed runs pass 90 seconds. `timed_queries` shows how many ran.
