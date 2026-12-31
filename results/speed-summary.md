# Speed summary

**Main result: run 3** (2026-12-31, Apple M1, 16 GB). It adds a third Postgres style, the traversal. Runs 1 and 2 (both 2026-12-28) are kept as they were. Run 1 used the default Postgres memory, runs 2 and 3 used more.

- Run 3: `speed/run-3-postgres-traversal/` (the JSON files, the chart `sweep.svg` and the Postgres `query-plans.md`)
- Run 2: `speed/` (the JSON files and the chart, `speed/sweep.svg`)
- Run 1: `speed/run-1-default-postgres-memory/`
- Nodes reached, the same in all runs: `speed/nodes-reached.md`
- The tables that compare the runs come from `uv run python -m src.speed.tables`

The question was always: how many nodes can be reached from a start within k hops? Times are medians over 10 starts, in milliseconds.

## Correction, 2026-12-31

- **What was wrong.** Until now, this file and the report gave 14 to 15 times as Neo4j's largest lead over Postgres, and the report called the Postgres queries "well-written". But the "optimised" query is a recursive CTE that removes repeated nodes only within each depth. It follows a node again each time a deeper hop reaches it.
- **What changed.** Run 3 adds a traversal: a PL/pgSQL breadth-first search with one table of visited nodes, which follows only new nodes. Neo4j's largest lead over the fastest Postgres style is now **4.4×**. Against the recursive query it is 13.8× in the same run.
- **What did not change.** The results of runs 1 and 2, and every accuracy score.
- **Credit.** Mohammad Sayem Uddin pointed out the problem in a comment on LinkedIn.

In the older sections below, "optimised Postgres" is the recursive query.

## Run 3: every hop, all engines

Median times. The fastest in each row is bold (two, if they are the same after rounding). DuckDB uses the recursive query.

20,000 nodes, 100 links each:

| Hops | Postgres recursive | Postgres traversal | DuckDB | Neo4j |
| --- | --- | --- | --- | --- |
| 1 | **0.4 ms** | 0.5 ms | 23.3 ms | 1.5 ms |
| 2 | 3.5 ms | 4.0 ms | 26.9 ms | **2.5 ms** |
| 3 | 104 ms | 105 ms | 45.2 ms | **27.1 ms** |
| 4 | 380 ms | 270 ms | 89.0 ms | **68.0 ms** |
| 5 | 662 ms | 262 ms | 108 ms | **66.9 ms** |
| 6 | 946 ms | 302 ms | 171 ms | **68.7 ms** |

20,000 nodes, 10 links each:

| Hops | Postgres recursive | Postgres traversal | DuckDB | Neo4j |
| --- | --- | --- | --- | --- |
| 1 | **0.4 ms** | 0.5 ms | 2.8 ms | 1.8 ms |
| 2 | **0.5 ms** | **0.5 ms** | 2.9 ms | 1.7 ms |
| 3 | **0.8 ms** | 0.9 ms | 2.9 ms | 2.4 ms |
| 4 | **3.0 ms** | 3.3 ms | 3.4 ms | 3.1 ms |
| 5 | 15.7 ms | 16.8 ms | **4.7 ms** | 6.9 ms |
| 6 | 52.7 ms | 43.3 ms | **9.9 ms** | 13.6 ms |

The other networks:

20,000 nodes, 5 links each:

| Hops | Postgres recursive | Postgres traversal | DuckDB | Neo4j |
| --- | --- | --- | --- | --- |
| 1 | **0.5 ms** | **0.5 ms** | 1.9 ms | 1.8 ms |
| 2 | **0.4 ms** | 0.5 ms | 1.9 ms | 1.8 ms |
| 3 | **0.6 ms** | **0.6 ms** | 1.9 ms | 1.8 ms |
| 4 | **0.7 ms** | 1.1 ms | 2.3 ms | 2.5 ms |
| 5 | **1.7 ms** | 1.9 ms | 2.1 ms | 2.3 ms |
| 6 | 5.0 ms | 5.0 ms | **2.8 ms** | 3.8 ms |

20,000 nodes, 25 links each:

| Hops | Postgres recursive | Postgres traversal | DuckDB | Neo4j |
| --- | --- | --- | --- | --- |
| 1 | **0.3 ms** | 0.5 ms | 6.2 ms | 1.7 ms |
| 2 | **0.6 ms** | 0.8 ms | 6.2 ms | 2.0 ms |
| 3 | 4.8 ms | 5.3 ms | 7.2 ms | **3.2 ms** |
| 4 | 46.6 ms | 51.5 ms | 14.4 ms | **12.6 ms** |
| 5 | 144 ms | 85.9 ms | **24.0 ms** | 24.2 ms |
| 6 | 215 ms | 90.9 ms | 31.8 ms | **24.2 ms** |

20,000 nodes, 50 links each:

| Hops | Postgres recursive | Postgres traversal | DuckDB | Neo4j |
| --- | --- | --- | --- | --- |
| 1 | **0.5 ms** | **0.5 ms** | 14.4 ms | 1.9 ms |
| 2 | **1.2 ms** | 1.5 ms | 14.7 ms | 1.8 ms |
| 3 | 21.8 ms | 22.4 ms | 18.0 ms | **8.4 ms** |
| 4 | 172 ms | 147 ms | 40.5 ms | **38.5 ms** |
| 5 | 316 ms | 151 ms | 65.0 ms | **40.3 ms** |
| 6 | 478 ms | 151 ms | 78.8 ms | **40.4 ms** |

200,000 nodes, 10 links each:

| Hops | Postgres recursive | Postgres traversal | DuckDB | Neo4j |
| --- | --- | --- | --- | --- |
| 1 | **0.4 ms** | 0.5 ms | 21.5 ms | 1.7 ms |
| 2 | **0.5 ms** | **0.5 ms** | 24.0 ms | 1.6 ms |
| 3 | **0.8 ms** | 1.0 ms | 21.7 ms | 2.9 ms |
| 4 | 4.1 ms | 4.4 ms | 22.7 ms | **3.6 ms** |
| 5 | 29.7 ms | 29.3 ms | 30.7 ms | **10.3 ms** |
| 6 | 200 ms | 179 ms | **45.3 ms** | 46.7 ms |

- **Dense networks, deep searches:** the traversal is about 3 times as fast as the recursive query at 100 links and 6 hops. Neo4j is still the fastest there, and DuckDB is also faster than both Postgres styles.
- **Short searches:** the traversal is about as fast as the recursive query, or a little slower. At 1 hop, Postgres is the fastest engine in every network.
- **Sparse networks, deep searches:** DuckDB is the fastest at 6 hops with 5 or 10 links per node.

## Run 3: where Neo4j becomes faster than Postgres

"Fastest" is the faster of the two Postgres styles at each hop count. "From" means faster there and at every deeper hop count.

| Generated network | Neo4j is ahead of the fastest Postgres style from | Postgres style used there | Postgres vs Neo4j there | Neo4j is ahead of the recursive query from | Recursive vs Neo4j there |
| --- | --- | --- | --- | --- | --- |
| 20,000 nodes, 5 links each | 6 hops | recursive | 5.0 ms vs 3.8 ms | 6 hops | 5.0 ms vs 3.8 ms |
| 20,000 nodes, 10 links each | 5 hops | recursive | 15.7 ms vs 6.9 ms | 5 hops | 15.7 ms vs 6.9 ms |
| 20,000 nodes, 25 links each | 3 hops | recursive | 4.8 ms vs 3.2 ms | 3 hops | 4.8 ms vs 3.2 ms |
| 20,000 nodes, 50 links each | 3 hops | recursive | 21.8 ms vs 8.4 ms | 3 hops | 21.8 ms vs 8.4 ms |
| 20,000 nodes, 100 links each | 2 hops | recursive | 3.5 ms vs 2.5 ms | 2 hops | 3.5 ms vs 2.5 ms |
| 200,000 nodes, 10 links each | 4 hops | recursive | 4.1 ms vs 3.6 ms | 4 hops | 4.1 ms vs 3.6 ms |

- The traversal changed none of these points, because the recursive query was the faster Postgres style at each of them. It changes how large the gap gets after that.
- Where two times are within about 1 ms, the gap is too small to matter. That is so at 100 links and 2 hops, and with 200,000 nodes at 4 hops.

## Run 3: largest speed gap between Postgres and Neo4j

| | Fastest Postgres style | Recursive query |
|---|---|---|
| Neo4j ahead | **4.4×** (302 / 69 ms, traversal) | 13.8× (946 / 69 ms) |
| Postgres ahead | **5.3×** (0.3 / 1.7 ms, recursive) | 5.3× (0.3 / 1.7 ms) |

Neo4j's largest lead is at 100 links and 6 hops against both. Postgres's is at 1 hop, and is less than 2 ms.

## Run 3: why the recursive query is slower

The plans in `query-plans.md` show the rows that each query read, for one start at 100 links and 6 hops:

- The recursive query read about 6.8 million links, although the network has only 2 million.
- The traversal read 2.0 million, so each link once. It stopped after 4 hops, because nothing new was left.

## Run 3: how it was done

- All engines ran in one session, on the same networks and starts, with the settings of run 2. The Mac was on mains power, and no containers of other projects were running. The simple style ran too, as before.
- All counts agreed. A test also compares both Postgres styles with counts made in plain Python.
- Before the run, we tried several ways to write the traversal, on networks made with another seed, and chose a simple one that was among the fastest. So it is a fair effort, but not proven to be the fastest possible.
- The traversal has a cost of its own: it is a function that must be installed, and it writes to a temporary table.
- The same simple SQL queries ran out of space at the same places as in runs 1 and 2.

# Earlier runs

## Did the small Postgres defaults slow the optimised queries?

**No.** With 64 times the `work_mem` and 8 times the `shared_buffers`, optimised Postgres was not faster in any way that matters. Most times moved by less than 15% in either direction, and at 5 and 6 hops on the densest network they were 11 to 12% slower.

Optimised Postgres, run 1 → run 2, median ms:

| Network | 1 hop | 2 hops | 3 hops | 4 hops | 5 hops | 6 hops |
|---|---|---|---|---|---|---|
| 20,000 nodes, 5 links each | 0.5 → 0.3 (-31%) | 0.5 → 0.5 (+2%) | 0.5 → 0.5 (+6%) | 0.9 → 0.8 (-16%) | 1.7 → 1.7 (-1%) | 5.4 → 5.0 (-6%) |
| 20,000 nodes, 10 links each | 0.5 → 0.4 (-11%) | 0.5 → 0.5 (+7%) | 0.8 → 0.8 (+3%) | 3.0 → 3.0 (+2%) | 16.0 → 17.0 (+6%) | 53.9 → 52.7 (-2%) |
| 20,000 nodes, 25 links each | 0.4 → 0.4 (+5%) | 0.6 → 0.6 (+3%) | 4.9 → 11.0 (+126%) | 44.1 → 56.3 (+28%) | 126.3 → 131.7 (+4%) | 210.8 → 228.1 (+8%) |
| 20,000 nodes, 50 links each | 0.4 → 0.4 (-7%) | 1.2 → 1.2 (-1%) | 21.1 → 23.4 (+11%) | 167.9 → 177.3 (+6%) | 316.8 → 321.0 (+1%) | 474.5 → 534.5 (+13%) |
| 20,000 nodes, 100 links each | 0.5 → 0.4 (-4%) | 3.4 → 3.4 (+0%) | 113.3 → 106.4 (-6%) | 372.9 → 407.5 (+9%) | 658.6 → 739.3 (+12%) | 946.9 → 1046.5 (+11%) |
| 200,000 nodes, 10 links each | 0.5 → 0.4 (-4%) | 0.5 → 0.5 (+4%) | 0.9 → 0.8 (-3%) | 4.1 → 4.1 (-1%) | 29.5 → 29.5 (-0%) | 212.3 → 202.8 (-4%) |

- Small changes are noise. DuckDB and Neo4j had the same settings in both runs, and their times also moved, mostly by less than 20% and at most by 46%.
- One cell stands out: 25 links at 3 hops, 4.9 → 11.0 ms, with a slowest time of 44 ms. We did not find the cause. Neo4j was also about 30% slower on that network at 4 and 5 hops, so the computer may have been busier.
- The runs also differed in two other ways. Run 1 was on battery and used the benchmark's own Postgres server. Run 2 was on mains power and used a separate Postgres container, so that the benchmark's settings stay as they are.

## Runs 1 and 2: where Neo4j becomes faster than Postgres

Both in the optimised style, so for Postgres the recursive query. "From" means faster there and at every deeper hop count.

| Network | Run 1 | Run 2 | Run 2: Postgres / Neo4j before | from there |
|---|---|---|---|---|
| 20,000 nodes, 5 links each | 6 hops | 6 hops | 1.7 / 2.2 ms | 5.0 / 3.2 ms |
| 20,000 nodes, 10 links each | 5 hops | 4 hops | 0.8 / 2.6 ms | 3.0 / 2.9 ms |
| 20,000 nodes, 25 links each | 3 hops | 3 hops | 0.6 / 1.9 ms | 11.0 / 3.6 ms |
| 20,000 nodes, 50 links each | 3 hops | 3 hops | 1.2 / 1.8 ms | 23.4 / 8.6 ms |
| 20,000 nodes, 100 links each | 2 hops | 2 hops | 0.4 / 1.5 ms | 3.4 / 2.5 ms |
| 200,000 nodes, 10 links each | 4 hops | 4 hops | 0.8 / 1.9 ms | 4.1 / 3.2 ms |

- The one change, 5 → 4 hops at 10 links, is a tie in both runs: the gap at 4 hops is about 0.1 ms.
- At 100 links and 2 hops, and with 200,000 nodes at 4 hops, the gap is about 1 ms. Neo4j is clearly ahead one hop later.

## Runs 1 and 2: largest speed gap, against the recursive query

| | Run 1 | Run 2 |
|---|---|---|
| Neo4j ahead, optimised | 14.0× (947 / 68 ms) | **14.8×** (1,047 / 71 ms) |
| Postgres ahead, optimised | 5.1× (0.4 / 2.1 ms) | **6.7×** (0.3 / 2.1 ms) |

Neo4j's largest lead is at 100 links and 6 hops in both runs. Postgres's is at 1 hop, and is less than 2 ms.

## The earlier result (SPEC section 7), against run 2

Run 3 gives the same verdicts. Against the fastest Postgres style, the graph was 3.8× faster at 3 hops and 3.9× at 5.

| Earlier claim | Verdict |
|---|---|
| At 10 links per node, Postgres wins through 4 hops | **Partly confirmed.** It wins through 3 hops and is about equal at 4 |
| At 100 links per node, the graph is 13× faster at 3 hops | **Direction confirmed, size rejected.** 3.7× (106 / 29 ms) |
| At 100 links per node, the graph is 56× faster at 5 hops | **Direction confirmed, size rejected.** 10.6× (739 / 70 ms) |

"Graph against SQL" is still too simple. DuckDB is also SQL. At 10 links and 6 hops it matched or beat Neo4j, and at 100 links and 5 or 6 hops Neo4j was only about 2× faster than DuckDB.

## Settings

| | Postgres | DuckDB | Neo4j |
|---|---|---|---|
| Version, all runs | 17.12 | 2.0.1 | 2026.11.0 Community |
| Memory, run 1 | `shared_buffers` 128 MB, `work_mem` 4 MB per sort (8 MB per hash) | 2 GB in total | 1 GB heap, 512 MB page cache |
| Memory, runs 2 and 3 | `shared_buffers` **1 GB**, `work_mem` **256 MB** per sort (512 MB per hash) | 2 GB in total | 1 GB heap, 512 MB page cache |
| Temporary disk, all runs | 3 GB | 3 GB | no limit set |
| CPU threads, all runs | one process per query, plus up to 2 helpers if Postgres chooses; 6 CPUs in Docker | 2; runs on the Mac (8 CPUs) | no limit set; 6 CPUs in Docker |

- The engines divide memory in different ways, so the settings are closer now but not identical.
- The engines also count a GB differently. DuckDB's 2 GB and 3 GB are 1.8 and 2.7 GiB. Postgres's 3 GB is 3.0 GiB, about 7% more.
- Everything fitted in Docker's 7.7 GB. In a trial on the densest network the peak was about 4.3 GB.

## Queries that ran out of space

Only simple SQL did, at the same places in all runs. All of them hit our 3 GB limit on **temporary disk** in run 2. No query timed out.

| Engine | Where | Error in run 2 |
|---|---|---|
| Postgres | 25 links at 6 hops, 50 at 5, 100 at 4 | `temporary file size exceeds temp_file_limit (3145728kB)` |
| DuckDB | 50 links at 6 hops, 100 at 5 | `failed to offload data block ... (2.7 GiB/2.7 GiB used)`, limit `max_temp_directory_size` |

The full error texts are in the JSON files. The error text of DuckDB in run 1 was not saved, but it had the same limits and stopped at the same places.

## Limits

- Generated data, not the SEC network. One network per size and one kind of question.
- One user, no load from others.
- Warm cache: first-time queries are slower.
- DuckDB ran directly on the Mac, without Docker or network delay. Postgres and Neo4j had both, which matters most for the shortest times.
