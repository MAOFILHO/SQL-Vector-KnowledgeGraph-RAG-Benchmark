# 17: Build make score and the statistics

**What to build:** `make score` turns saved answers into the results table, with uncertainty and the six planned comparisons. It is built and tested on fake saved answers before any real test results exist.

**Blocked by:** 16 (Final development score, judge check and prompt freeze (paid))

**Status:** resolved

- [x] A question counts as solved when at least 2 of 3 runs are correct
- [x] Text + links is scored by code: the full list of companies must match exactly. How many companies were right, missed and wrongly added is reported per arm, as descriptive only
- [x] The six main comparisons in SPEC section 6 use the exact McNemar test with the Holm correction. Tests confirm that an 8–0 split can pass alone and a 6–0 split cannot
- [x] Results that fail are labelled "no clear difference"
- [x] Each arm's score has a 95% bootstrap interval with a fixed random seed
- [x] For meaning questions, each arm has two separate numbers: "correct", and "correct with proof" (correct, and the cited passages really support the answer). The main score and the planned comparison use "correct"
- [x] Accuracy by hop depth is shown as descriptive only, with no p-values or winner
- [x] Format errors (SPEC section 6) are counted for each arm, apart from wrong facts, and do not change the main score (tested)
- [x] The extra test "without ready-made tools" (SPEC section 4) is shown next to the main multi-hop and text + links results, one type at a time: `sql` and `kg`, with and without the templates. It is descriptive only, with no p-value or winner. It is not one of the six main comparisons and does not change the Holm correction (tested)
- [x] The table includes wrong-but-confident, abstained, time, tokens, cost and build effort
- [x] It reports how often each arm had a query result cut at 12,000 characters, by question type
- [x] It reports attempts where a reply hit the output token limit (`reply_cut_off`) separately for each arm, never as ordinary wrong answers
- [x] Running it twice gives identical numbers with no LLM calls (tested)
- [x] The frozen prompts are not changed

## Comments

- 2026-12-30: The owner also asked for the second judge check and a full rehearsal of the test run here. Both are built. No frozen file was changed, and no paid call was made.
- 2026-12-30: `make score` leaves the meaning questions out of every number until the owner has finished `make second-check`. It also gives no conclusion for the other five comparisons before that, because the Holm correction needs all six p-values. It gives no table while answers of the main run are missing.
- 2026-12-30: How the 15 are picked, fixed before the test run (`src/score/second_check.py`, seed 1517): first 5 that the judge marked wrong, then 10 from all the others, each time from the arm with the fewest so far.
- 2026-12-30: `make rehearsal` runs the code of the real test run on the real databases, with a pretend LLM and a pretend judge. Everything it saves is in `rehearsal/`, which is not in git and not in `results/`, because the spending check adds up all saved answers in `results/`.
