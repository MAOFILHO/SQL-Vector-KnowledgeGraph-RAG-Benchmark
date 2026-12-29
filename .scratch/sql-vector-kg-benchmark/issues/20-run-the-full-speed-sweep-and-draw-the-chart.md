# 20: Run the full speed sweep and draw the chart

**What to build:** The full speed sweep runs, and a chart shows where the graph becomes faster than SQL, if it does.

**Blocked by:** 19 (Compare engine speed at one link density)

**Status:** resolved

- [x] **Stop:** ask the owner before stopping any other Docker containers, including the owner's other project. Restart the same ones afterwards, even if the run fails
- [x] The speed track and the test run (ticket 18) never run at the same time. Check that no test run is active before starting
- [x] The sweep uses 20,000 nodes at 5, 10, 25, 50 and 100 links per node, for 1 to 6 hops
- [x] One extra run uses 200,000 nodes at 10 links per node, to match the earlier sparse test
- [x] All engines that finished return the same answers
- [x] The chart shows both query styles, and marks timeouts and skipped queries clearly
- [x] The earlier result in SPEC section 7 is confirmed or rejected in plain words

## Comments

- 2026-12-28: Done. Notes for later tickets:
  - `make speed-sweep` runs all six networks (about 12 minutes) and draws `results/speed/sweep.svg`. The plain-language result is in `results/speed/findings.md`; ticket 21 can use it.
  - The sweep refuses to start while containers of other projects run. `uv run python -m src.speed --sweep --stop-others` stops them and starts the same ones again at the end, even after a failure. Use it only with the owner's yes. In this run nothing had to be stopped: the other project's containers were already stopped, and were left that way.
  - The earlier result is confirmed in direction, not in size: at 100 links per node Neo4j is 3.9× faster than Postgres at 3 hops (not 13×) and 9.8× at 5 (not 56×). At 10 links Postgres wins through 3 hops and is about equal at 4.
  - No query timed out. Simple SQL ran out of space instead at 25 or more links per node.
  - The run was on battery power. Postgres had its default memory settings. The report should say both.
- 2026-12-28: The owner approved the chart. Added `results/speed-summary.md` and `results/speed/nodes-reached.md`. Open question for the owner: Postgres and DuckDB had different memory limits, and which limit DuckDB hit is not known. Do not change the limits or run the sweep again without the owner's answer.
- 2026-12-28: The owner answered: run again with 256 MB `work_mem` and 1 GB `shared_buffers`. This run 2 is the main result, in `results/speed/`. Run 1, which the comments above describe, moved to `results/speed/run-1-default-postgres-memory/`. More memory did not make optimised Postgres faster. DuckDB in run 2 hit the temporary disk limit. The speed track now has its own temporary Postgres container (port 5436), and failed queries keep their full error text.
