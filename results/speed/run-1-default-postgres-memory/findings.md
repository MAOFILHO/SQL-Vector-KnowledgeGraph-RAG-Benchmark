# Speed sweep: what we found

> **Run 1: default Postgres memory.** Kept as a check. The main result is run 2, in `../../speed-summary.md`.

Run on 2026-12-28 on an Apple M1 (16 GB) with `make speed-sweep`. The chart is `sweep.svg`, and the numbers are in the JSON files beside it. The question was always: how many nodes can be reached from a start within k hops? Times below are medians over 10 starts, warm cache, one user. The slowest times are in the JSON files, as `slowest_ms`.

## The earlier result (SPEC section 7)

| Earlier claim | Verdict | What we measured |
|---|---|---|
| At 10 links per node, Postgres wins through 4 hops | **Partly confirmed** | Postgres wins through 3 hops. At 4 hops it is about equal to Neo4j: 3.0 against 3.1 ms with 20,000 nodes, and 4.1 against 3.5 ms with 200,000 |
| At 100 links per node, the graph is 13× faster at 3 hops | **Direction confirmed, size rejected** | Neo4j is 3.9× faster than Postgres (median 29 against 113 ms, slowest 50 against 203 ms) |
| At 100 links per node, the graph is 56× faster at 5 hops | **Direction confirmed, size rejected** | Neo4j is 9.8× faster than Postgres (median 67 against 659 ms, slowest 71 against 682 ms) |

The earlier test used another graph engine (Kuzu) and another setup, so this does not show that its numbers were wrong. It shows that they do not carry over to Neo4j here.

## Where Neo4j becomes faster than Postgres

Both in the optimised style, by median time. Where the gap is under 1 ms it is too small to matter, and the table says so.

| Network | Neo4j is faster from |
|---|---|
| 20,000 nodes, 5 links each | 6 hops |
| 20,000 nodes, 10 links each | 5 hops (about equal at 4) |
| 20,000 nodes, 25 links each | 3 hops, narrowly (3.4 against 4.9 ms, but its slowest query was slower: 7.4 against 6.4 ms); clearly from 4 |
| 20,000 nodes, 50 links each | 3 hops |
| 20,000 nodes, 100 links each | 2 hops, by less than 1 ms; clearly from 3 |
| 200,000 nodes, 10 links each | 5 hops (about equal at 4) |

## What else matters

- **"Graph against SQL" is too simple.** DuckDB is also SQL. With 5 or 10 links per node it matched or beat Neo4j at 6 hops. At 100 links per node and 5 hops, Neo4j was 1.4× faster than DuckDB, and at 6 hops 2.5×.
- **On dense networks, style decides whether SQL finishes at all.** At 100 links per node, simple SQL ran out of space at 4 hops in Postgres and at 5 in DuckDB. The optimised style finished every depth. In Neo4j both styles finished everything.
- **No query reached the 60-second limit.** The queries that did not finish hit our own limits on space, so they are marked "out of space", not "timeout". The limits were not the same for Postgres and DuckDB: see `speed-summary.md`.

## Limits

- DuckDB ran directly on the Mac. Postgres and Neo4j ran in Docker behind a network connection, which adds to every query and matters most for the shortest times.
- Postgres used its default memory settings (128 MB shared buffers, 4 MB `work_mem`). More memory might make it faster. DuckDB could use 2 GB and 2 threads, Neo4j a 1 GB heap and a 512 MB page cache.
- One run, one generated network per size, one kind of question. These are descriptions, not statistical tests.
- The Mac ran on battery, which may affect the times. The benchmark's own databases stayed loaded but idle.
