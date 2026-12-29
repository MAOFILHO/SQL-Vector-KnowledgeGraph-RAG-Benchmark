# 21: Write the report and decision table

**What to build:** A reader can open the report and see which engine to use for each question type, how sure we are, and what the results do not show.

**Blocked by:** 18 (Run and score the test questions (paid)), 20 (Run the full speed sweep and draw the chart)

**Status:** ready-for-agent

- [ ] The decision table covers all six question types. It names a winner only where the planned comparison passed, otherwise "no clear difference"
- [ ] Every number comes from saved results by a command, not typed by hand
- [ ] Accuracy, wrong-but-confident, abstained, time, cost and build effort are reported for each arm
- [ ] The speed results are kept separate from the accuracy results
- [ ] Limits are stated: one LLM, 2022 data, the reused companies in text + links questions, and descriptive-only results
- [ ] Results that go against the expected winners in SPEC section 5 are stated plainly
