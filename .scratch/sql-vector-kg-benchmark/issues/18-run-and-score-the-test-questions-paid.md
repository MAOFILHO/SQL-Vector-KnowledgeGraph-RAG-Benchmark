# 18: Run and score the test questions (paid)

**What to build:** The four frozen arms answer the 140 test questions 3 times each, the judge scores the meaning answers, and `make score` prints the real results. Then `sql` and `kg` answer the 40 multi-hop and the 20 text + links test questions again without the ready-made tools (the extra test in SPEC section 4).

**Blocked by:** 17 (Build make score and the statistics)

**Status:** ready-for-human

- [ ] **Stop:** show the updated cost estimate and wait for the owner's yes before the first paid call
- [ ] **Stop:** before the run starts, compare the estimated cost with the money left. If it does not fit, stop and ask the owner
- [ ] All four arms run on one question and repeat before the next one starts, so that if spending stops the run, every arm has answered the same questions
- [ ] The run refuses to start if any frozen file differs from `freeze.json`. Call `check_frozen()` from `src/freeze.py` first, before the warm-up. `Spending.reserve` also checks it before the first paid call
- [ ] The speed track and the test run (ticket 18) never run at the same time. Check that no speed run is active before starting
- [ ] Before timing starts, the same number of warm-up queries runs for every arm. They are not recorded
- [ ] All 1,680 attempts are saved. Arm calls are normal API calls, not batches
- [ ] After the main run: the extra test runs on the 40 multi-hop and the 20 text + links test questions, with `sql-no-templates` and `kg-no-templates` only, 3 runs each. All 360 attempts are saved under these names and recorded as `Part.TEST_WITHOUT_TEMPLATES`. Its cost is part of the estimate shown at the start
- [ ] Apart from the three removed tools, these two arms are the same as the frozen `sql` and `kg` arms. The extra test uses the same warm-up, lock and stop rules, and runs `sql` and `kg` on one question and repeat before the next
- [ ] A restart does not pay for any saved attempt again. The run stops at the spend limit
- [ ] The judge scores the 240 meaning answers in batches. Code scores all other types
- [ ] **Second judge check (SPEC section 6), fixed before the test run.** After the test run and the judge are finished, and before the owner sees any meaning result, 15 judged meaning test answers are picked at random with a fixed seed, spread as evenly as possible over the four arms. At least 5 are answers that the judge marked wrong, or all of them if there are fewer than 5
- [ ] **Stop:** the owner scores the 15 alone, without help from any AI: no suggestions and no comments. The arm, the judge's score and the number that the judge marked wrong stay hidden until all 15 are scored. Until then no output shows a meaning score, or an average that includes one, `make score` included
- [ ] The agreement is reported as a number out of 15. The judge, the prompts and the scores are not changed because of it. If fewer than 13 of the 15 agree, the report must say that the meaning scores are not reliable
- [ ] `make score` gives identical numbers twice with no LLM calls
- [ ] Prompts, questions and gold answers are not changed after results are seen. Any problem found is reported to the owner
- [ ] After the second judge check, the owner sees the results and the total spent

## Comments

- 2026-12-28 (from ticket 19): run the test run inside `run_alone("test run")` from `src/lock.py`. The speed track uses the same lock, so the two cannot run at the same time.
- 2026-12-30 (from ticket 17): the commands are at the top of `src/test_run.py`: `main --paid --calls 10`, `main --paid`, `extra --paid`, `judge --paid --calls 10`, `judge --paid`. They check the freeze, the lock and the money, and do the warm-up. A timeout or server error stops the run on purpose (SPEC section 9): run the same command again.
- 2026-12-30 (from ticket 17): after the judge, the owner runs `make second-check` in their own terminal. Until it is finished, nobody opens or prints `results/verdicts/test-run.jsonl`, or the meaning answers in `results/attempts/test-run.jsonl`.
