# 18: Run and score the test questions (paid)

**What to build:** The four frozen arms answer the 140 test questions 3 times each, the judge scores the meaning answers, and `make score` prints the real results.

**Blocked by:** 17 (Build make score and the statistics)

**Status:** ready-for-human

- [ ] **Stop:** show the updated cost estimate and wait for the owner's yes before the first paid call
- [ ] **Stop:** before the run starts, compare the estimated cost with the money left. If it does not fit, stop and ask the owner
- [ ] All four arms run on one question and repeat before the next one starts, so that if spending stops the run, every arm has answered the same questions
- [ ] The run refuses to start if the prompts differ from the recorded freeze commit
- [ ] The speed track and the test run (ticket 18) never run at the same time. Check that no speed run is active before starting
- [ ] Before timing starts, the same number of warm-up queries runs for every arm. They are not recorded
- [ ] All 1,680 attempts are saved. Arm calls are normal API calls, not batches
- [ ] A restart does not pay for any saved attempt again. The run stops at the spend limit
- [ ] The judge scores the 240 meaning answers in batches. Code scores all other types
- [ ] `make score` gives identical numbers twice with no LLM calls
- [ ] Prompts, questions and gold answers are not changed after results are seen. Any problem found is reported to the owner
- [ ] The owner sees the results and the total spent

## Comments

- 2026-12-28 (from ticket 19): run the test run inside `run_alone("test run")` from `src/lock.py`. The speed track uses the same lock, so the two cannot run at the same time.
