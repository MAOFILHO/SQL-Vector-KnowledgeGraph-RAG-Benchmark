# Speed summary

> **Run 1: default Postgres memory.** Kept as a check. The main result is run 2, in `../../speed-summary.md`.

From the sweep of 2026-12-28 on an Apple M1. Details: `findings.md`, `sweep.svg`, `../nodes-reached.md`.

The question was always: how many nodes can be reached from a start within k hops?

## Where Neo4j becomes faster than optimised Postgres

Both in the optimised style. Median times in milliseconds, Postgres / Neo4j.

| Network | Last hop count where Postgres is faster | First hop count where Neo4j is faster |
|---|---|---|
| 20,000 nodes, 5 links each | 5 hops (1.7 / 2.6) | 6 hops (5.4 / 2.8) |
| 20,000 nodes, 10 links each | 4 hops (3.0 / 3.1, about equal) | 5 hops (16.0 / 7.3) |
| 20,000 nodes, 25 links each | 2 hops (0.6 / 1.7) | 3 hops (4.9 / 3.4, narrowly) |
| 20,000 nodes, 50 links each | 2 hops (1.2 / 2.7) | 3 hops (21.1 / 8.2) |
| 20,000 nodes, 100 links each | 1 hop (0.5 / 1.9) | 2 hops (3.4 / 2.5, narrowly) |
| 200,000 nodes, 10 links each | 3 hops (0.9 / 2.4) | 4 hops (4.1 / 3.5, about equal) |

## Largest speed gap

- **Neo4j ahead:** 14× at 100 links per node and 6 hops (68 against 947 ms).
- **Postgres ahead:** about 5× at 1 hop and 25 links per node (0.4 against 2.1 ms). That is less than 2 ms.
- With simple queries on both sides, the largest gap is 141×, at 25 links per node and 5 hops (29 ms against 4.1 s). It mostly shows the cost of the simple SQL, which follows every route.

## Queries that ran out of space

Only simple SQL did. No optimised query did, so the tables above are not affected.

| Engine | Where | Limit that was hit |
|---|---|---|
| Postgres | 25 links at 6 hops, 50 at 5, 100 at 4 | Temporary disk space: our limit of 3 GB. The server log says so for all three |
| DuckDB | 50 links at 6 hops, 100 at 5 | **Not known.** Either our limit of 2 GB of memory or our limit of 3 GB of temporary disk space. The error text was not saved |

- The Docker disk was not full. Postgres stopped at our own limit, and DuckDB does not use the Docker disk.
- **The two engines did not have the same limits.** Both could use 3 GB of temporary disk. DuckDB could also use 2 GB of memory. Postgres could use only 4 MB per sort and 8 MB per hash (its defaults) before it had to use the disk.
- So the depth at which simple SQL ran out of space is not a fair comparison between Postgres and DuckDB.

## Limits

- Generated data, not the SEC network. One network per size and one kind of question.
- One user, no load from others.
- Warm cache: first-time queries are slower.
- DuckDB ran directly on the Mac, without Docker or network delay. Postgres and Neo4j had both, which matters most for the shortest times.
