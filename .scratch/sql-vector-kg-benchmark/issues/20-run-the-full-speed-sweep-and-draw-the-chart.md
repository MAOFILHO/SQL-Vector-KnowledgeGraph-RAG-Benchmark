# 20: Run the full speed sweep and draw the chart

**What to build:** The full speed sweep runs, and a chart shows where the graph becomes faster than SQL, if it does.

**Blocked by:** 19 (Compare engine speed at one link density)

**Status:** ready-for-agent

- [ ] **Stop:** ask the owner before stopping any other Docker containers, including the owner's other project. Restart the same ones afterwards, even if the run fails
- [ ] The speed track and the test run (ticket 18) never run at the same time. Check that no test run is active before starting
- [ ] The sweep uses 20,000 nodes at 5, 10, 25, 50 and 100 links per node, for 1 to 6 hops
- [ ] One extra run uses 200,000 nodes at 10 links per node, to match the earlier sparse test
- [ ] All engines that finished return the same answers
- [ ] The chart shows both query styles, and marks timeouts and skipped queries clearly
- [ ] The earlier result in SPEC section 7 is confirmed or rejected in plain words
