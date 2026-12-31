# 23: Add a Postgres traversal to the speed track (run 3)

**What to build:** A reader can see how Neo4j compares with a Postgres query that follows each node once, next to the recursive query of runs 1 and 2.

**Blocked by:** 20 (Run the full speed sweep and draw the chart), 21 (Write the report and decision table)

**Status:** resolved

- [x] A third Postgres style, "traversal", keeps one visited table and follows only new nodes. A test checks its counts
- [x] Both Postgres styles, DuckDB and Neo4j ran in one session, with the networks, starts and settings of run 2
- [x] The plans of both Postgres styles at 100 links and 6 hops are saved
- [x] The summary, the report and the README show every hop at 100 and 10 links per node, and name the Postgres style in each crossover row
- [x] A dated correction says what changed and why, and credits Mohammad Sayem Uddin
- [x] No paid call. No frozen file, score or earlier speed result changed

## Comments

- 2026-12-31: `make speed-sweep` now saves in `results/speed/run-3-postgres-traversal/`, so runs 1 and 2 stay as they were. The largest gap is 4.4 times against the fastest Postgres style and 13.8 times against the recursive query. No crossover point moved because of the traversal.
