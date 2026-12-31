# 18: Run and score the test questions (paid)

**What to build:** The four frozen arms answer the 140 test questions 3 times each, the judge scores the meaning answers, and `make score` prints the real results. Then `sql` and `kg` answer the 40 multi-hop and the 20 text + links test questions again without the ready-made tools (the extra test in SPEC section 4).

**Blocked by:** 17 (Build make score and the statistics)

**Status:** resolved

- [x] **Stop:** show the updated cost estimate and wait for the owner's yes before the first paid call
- [x] **Stop:** before the run starts, compare the estimated cost with the money left. If it does not fit, stop and ask the owner
- [x] All four arms run on one question and repeat before the next one starts, so that if spending stops the run, every arm has answered the same questions
- [x] The run refuses to start if any frozen file differs from `freeze.json`. Call `check_frozen()` from `src/freeze.py` first, before the warm-up. `Spending.reserve` also checks it before the first paid call
- [x] The speed track and the test run (ticket 18) never run at the same time. Check that no speed run is active before starting
- [x] Before timing starts, the same number of warm-up queries runs for every arm. They are not recorded
- [x] All 1,680 attempts are saved. Arm calls are normal API calls, not batches
- [x] After the main run: the extra test runs on the 40 multi-hop and the 20 text + links test questions, with `sql-no-templates` and `kg-no-templates` only, 3 runs each. All 360 attempts are saved under these names and recorded as `Part.TEST_WITHOUT_TEMPLATES`. Its cost is part of the estimate shown at the start
- [x] Apart from the three removed tools, these two arms are the same as the frozen `sql` and `kg` arms. The extra test uses the same warm-up, lock and stop rules, and runs `sql` and `kg` on one question and repeat before the next
- [x] A restart does not pay for any saved attempt again. The run stops at the spend limit
- [x] The judge scores the 240 meaning answers in batches. Code scores all other types
- [x] **Second judge check (SPEC section 6), fixed before the test run.** After the test run and the judge are finished, and before the owner sees any meaning result, 15 judged meaning test answers are picked at random with a fixed seed, spread as evenly as possible over the four arms. At least 5 are answers that the judge marked wrong, or all of them if there are fewer than 5
- [x] **Stop:** the owner scores the 15 alone, without help from any AI: no suggestions and no comments. The arm, the judge's score and the number that the judge marked wrong stay hidden until all 15 are scored. Until then no output shows a meaning score, or an average that includes one, `make score` included
- [x] The agreement is reported as a number out of 15. The judge, the prompts and the scores are not changed because of it. If fewer than 13 of the 15 agree, the report must say that the meaning scores are not reliable
- [x] `make score` gives identical numbers twice with no LLM calls
- [x] Prompts, questions and gold answers are not changed after results are seen. Any problem found is reported to the owner
- [x] After the second judge check, the owner sees the results and the total spent

## Comments

- 2026-12-28 (from ticket 19): run the test run inside `run_alone("test run")` from `src/lock.py`. The speed track uses the same lock, so the two cannot run at the same time.
- 2026-12-30 (from ticket 17): the commands are at the top of `src/test_run.py`: `main --paid --calls 10`, `main --paid`, `extra --paid`, `judge --paid --calls 10`, `judge --paid`. They check the freeze, the lock and the money, and do the warm-up. A timeout or server error stops the run on purpose (SPEC section 9): run the same command again.
- 2026-12-30 (from ticket 17): after the judge, the owner runs `make second-check` in their own terminal. Until it is finished, nobody opens or prints `results/verdicts/test-run.jsonl`, or the meaning answers in `results/attempts/test-run.jsonl`.
- 2026-12-30: finished. The two boxes left open are the owner's approvals before the paid run. Nothing in the files shows them, so they could not be checked.
- 2026-12-30: checks. The freeze check passes (fingerprint `862f7dae…cfd`). All 1,680 + 360 answers and 240 verdicts are saved, each once. The 15 scores of the owner are saved and finished, so the code refuses any change. `make score` gave identical output twice. No paid call was made for the scoring. The project has spent $5.21 of $10: test run $2.93, extra test $0.84, judge of the test $0.65, before the test run $0.79.
- 2026-12-30: second judge check: **10 of 15 agree, so the meaning scores are not reliable**. `make score` now marks them everywhere, also in the main comparison and in the average that includes them. No score was changed. The disagreements (owner / judge): `test-meaning-05` router run 1 (wrong / right), `test-meaning-12` vector run 3 (right / wrong), `test-meaning-14` router runs 1 and 3 (right / wrong, the answer is only `103872`), `test-meaning-20` sql run 2 (right / wrong, the arm abstained).
- 2026-12-30: added after the results, on the owner's request: wrong but confident answers by question type, and the extra analysis of bare company IDs. Only `test-meaning-14` has them: all 12 answers are `103872`, the CIK of Volt. The judge accepted one (kg run 1) and rejected 11. The main score is unchanged.
- 2026-12-30: what went wrong in the run. No lost connection, server error, refused call or cut-off reply is on record, and no verdict was unusable. These are for the report:
  - Main run: 52 of 3,612 tool calls failed (sql 20, kg 17, router 15), mostly syntax errors in queries that the LLM wrote. 6 of them hit the 30-second limit, all on `test-text-links-16` (kg 2, router 4). 2 kg queries ran out of Neo4j memory (`test-text-links-18` run 2, `test-text-links-19` run 1).
  - Extra test: 80 of 585 tool calls failed (sql 51, kg 29). 4 hit the 30-second limit (`test-multi-hop-09` and `-21`).
  - Format errors: 6 sql multi-hop answers have the right path, but with names beside the IDs. They are the only reason that `test-multi-hop-12` and `-30` are not solved.
  - `test-no-answer-20`: sql, kg and router all answered 2022 in all 3 runs. These are all 9 wrong no-answer answers.
- 2026-12-30 (from ticket 21): the last two boxes are closed on the owner's word. The owner approved the cost before the run, and `make estimate` had shown that it fitted in the money left. The owner also said that no AI helped with any of the 15 scores of the second judge check.
- 2026-12-31: the owner corrected the record about the 15 scores of the second judge check. The owner gave all 15 scores, but showed one of the answers to an AI assistant, which repeated the scoring rule and gave no score. This replaces "no AI helped" in the comment of 2026-12-30.
