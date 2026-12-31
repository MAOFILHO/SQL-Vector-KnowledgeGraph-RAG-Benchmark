# 21: Write the report and decision table

**What to build:** A reader can open the report and see which engine to use for each question type, how sure we are, and what the results do not show.

**Blocked by:** 18 (Run and score the test questions (paid)), 20 (Run the full speed sweep and draw the chart)

**Status:** resolved

- [x] The decision table covers all six question types. It names a winner only where the planned comparison passed, otherwise "no clear difference"
- [x] Every number comes from saved results by a command, not typed by hand
- [x] Accuracy, wrong-but-confident, abstained, time, cost and build effort are reported for each arm
- [x] For meaning questions, "correct" and "correct with proof" are shown as two separate numbers for each arm. The main score stays "correct". The report says that some of these questions can be guessed without reading the text
- [x] The first judge check is described as a comparison with "AI-suggested scores, confirmed by the owner", never with "human scores". The report says that another AI suggested all 30 scores, that this is weaker evidence than scores a person made alone, and that the 10 other real round 3 answers were scored by the judge only
- [x] The second judge check (15 meaning test answers that the owner scored alone, without AI) is reported on its own, as a number out of 15. If fewer than 13 agree, the report says that the meaning scores are not reliable
- [x] Replies that hit the output token limit are shown separately from wrong answers for each arm
- [x] The speed results are kept separate from the accuracy results
- [x] The report shows a simpler speed chart with only the three optimised lines (Postgres, DuckDB, Neo4j), for 10 and 100 links per node. The full chart, `results/speed/sweep.svg`, is kept as an appendix
- [x] The speed numbers and both charts come from run 2 (more Postgres memory), in `results/speed/`. Run 1 (default Postgres memory), in `results/speed/run-1-default-postgres-memory/`, is mentioned only as a check: more memory did not make optimised Postgres faster. Start from `results/speed-summary.md`, which also has the settings table
- [x] Limits are stated: one LLM, 2022 data, the reused companies in text + links questions, and descriptive-only results
- [x] This limit is stated too: many "text + links" questions ask which companies name a topic, so that every verdict is clear. That makes the text part easier for word search than a looser question would. The "meaning" questions test search by meaning
- [x] Results that go against the expected winners in SPEC section 5 are stated plainly
- [x] The report lists the unexplained Postgres result at 25 links and 3 hops (optimised style): 4.9 ms in run 1, 11.0 ms in run 2
- [x] The extra test "without ready-made tools" is shown next to the main multi-hop and text + links results, one type at a time, and is labelled descriptive only. It has no claimed winner and is not in the decision table as a planned comparison
- [x] Format errors (SPEC section 6) are shown on their own for each arm, apart from wrong facts
- [x] The report says that the `vector` arm has no ready-made tools, by design: they follow links, which a vector store does not have. Its tool list is therefore shorter than that of `sql` and `kg`

## Comments

- 2026-12-29 (from ticket 11): the setup of `tests/test_neo4j.py` failed once in a full `make test`, with an error from the Neo4j driver. It passed alone and in the next full run, and the full error was not saved, so the cause is not known. If the Neo4j setup failure happens again, save the full error (the complete output of `make test`) and add it here.
- 2026-12-31: finished. The report is `REPORT.md`, written by `make report` from the saved results and the text in `src/report/template.md`. The command stops if a sentence in the text no longer fits the numbers. No paid call was made, the freeze check passes, and `make score` prints the same as before.
- 2026-12-31: why text + links went better without the ready-made tools (extra analysis, decided after the results; code in `src/score/tool_use.py`). Two causes show in the saved answers. With the tools available, the LLM's own link queries never checked that the link is a director (sql 0 of 39, kg 0 of 38 answers; without the tools 60 of 60 and 46 of 60). And the tools used up calls, so a failed or cut last query had no second try. The data does not show which cause matters more, or why the LLM stopped checking for directors.
- 2026-12-31: the owner corrected the record about the 15 scores of the second judge check. The owner gave all 15 scores, but showed one of the answers to an AI assistant, which repeated the scoring rule and gave no score. The report now says this. The same change narrowed the first sentence to the six planned comparisons, gave the speed gap for both runs, and moved the director-check finding into the summary.
