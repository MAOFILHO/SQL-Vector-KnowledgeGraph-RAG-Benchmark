# 17: Build make score and the statistics

**What to build:** `make score` turns saved answers into the results table, with uncertainty and the six planned comparisons. It is built and tested on fake saved answers before any real test results exist.

**Blocked by:** 16 (Final development score, judge check and prompt freeze (paid))

**Status:** ready-for-agent

- [ ] A question counts as solved when at least 2 of 3 runs are correct
- [ ] Text + links is scored by code: the full list of companies must match exactly. How many companies were right, missed and wrongly added is reported per arm, as descriptive only
- [ ] The six main comparisons in SPEC section 6 use the exact McNemar test with the Holm correction. Tests confirm that an 8–0 split can pass alone and a 6–0 split cannot
- [ ] Results that fail are labelled "no clear difference"
- [ ] Each arm's score has a 95% bootstrap interval with a fixed random seed
- [ ] For meaning questions, each arm has two separate numbers: "correct", and "correct with proof" (correct, and the cited passages really support the answer). The main score and the planned comparison use "correct"
- [ ] Accuracy by hop depth is shown as descriptive only, with no p-values or winner
- [ ] Format errors (SPEC section 6) are counted for each arm, apart from wrong facts, and do not change the main score (tested)
- [ ] The extra test "without ready-made tools" (SPEC section 4) is shown next to the main multi-hop and text + links results, one type at a time: `sql` and `kg`, with and without the templates. It is descriptive only, with no p-value or winner. It is not one of the six main comparisons and does not change the Holm correction (tested)
- [ ] The table includes wrong-but-confident, abstained, time, tokens, cost and build effort
- [ ] It reports how often each arm had a query result cut at 12,000 characters, by question type
- [ ] It reports attempts where a reply hit the output token limit (`reply_cut_off`) separately for each arm, never as ordinary wrong answers
- [ ] Running it twice gives identical numbers with no LLM calls (tested)
- [ ] The frozen prompts are not changed
