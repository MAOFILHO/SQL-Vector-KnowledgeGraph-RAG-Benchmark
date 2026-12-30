# 15: Tune on the development questions (paid)

**What to build:** All four arms are tuned with real LLM calls on the 28 development questions, with the same effort for each arm. The owner sees real costs and a development score per arm.

**Blocked by:** 12 (Add the router arm), 13 (Score development answers with code)

**Status:** resolved

- [x] **Stop:** show the estimated cost and wait for the owner's yes before the first paid call
- [x] **Stop:** after the first 10 paid arm calls, show the real cost per call and an updated total estimate, and wait for a yes
- [x] The test from ticket 13, which fails if tuning loads the test question file, passes before the first paid call
- [x] Every arm gets the same number of tuning rounds, at most the 4 passes in SPEC section 9
- [x] The judge is not used in these rounds
- [x] Scores are compared by question type, or as the average of the types, so the extra meaning questions get no extra weight
- [x] Each round's scores, costs and prompt changes are recorded, including changes that did not help
- [x] The estimate for the test run is updated with measured tokens per attempt
- [x] The `sql` and `kg` arms can run with `find_company`, `shortest_path` and `within_hops` removed and nothing else changed, saved as `sql-no-templates` and `kg-no-templates`. This is for the extra test in SPEC section 4. It is built and tested with fake LLM responses here, before the freeze
- [x] One check, after round 2: the `vector` arm with a 24,000-character result limit on the lookup, totals, multi-hop and text + links development questions, with a hard stop at $0.25. Its answers are kept apart from the tuning results, and the limit of the real test stays 12,000
- [x] Nothing is tuned for the extra test: these two variants get no tuning rounds, no paid calls and no prompt changes of their own
- [x] Test questions stay hidden: nothing in this ticket opens, prints or searches `questions/test.jsonl`, its gold answers, or the test rows of `questions.csv`. Only `questions/dev.jsonl` is used

## Comments

- 2026-12-30: Done, after 3 of the 4 planned rounds. The owner made round 3 the last one.
  - **Version for the test: round 3**, chosen by the freeze rule in SPEC section 4, which was committed (before the round ran) together with the prompts. Round 3 had 0 format errors, and `sql`, `kg` and `router` gave 0 "not in the data" answers to lookup, totals and multi-hop questions. Ticket 16 still records the freeze commit.
  - Correct answers. Meaning is not scored until ticket 16. Order in each cell: round 1, 2, 3.

    | Type | sql | vector | kg | router |
    |---|---|---|---|---|
    | Lookup (4) | 3, 4, 4 | 3, 4, 4 | 4, 4, 4 | 4, 4, 4 |
    | Totals (4) | 4, 4, 4 | 0, 0, 0 | 4, 4, 4 | 4, 4, 4 |
    | Multi-hop (4) | 0, 4, 4 | 0, 0, 1 | 0, 4, 4 | 0, 4, 4 |
    | Text + links (4) | 4, 1, 3 | 0, 0, 0 | 3, 4, 3 | 3, 4, 3 |
    | No answer (4) | 4, 4, 4 | 4, 4, 4 | 4, 3, 4 | 4, 4, 4 |
    | Average of types | 75%, 85%, 95% | 35%, 40%, 45% | 75%, 95%, 95% | 75%, 100%, 95% |
    | Format errors | 5, 0, 0 | 0, 0, 0 | 4, 0, 0 | 4, 0, 0 |

  - Round 1, $0.210: prompts as built. Round 2, $0.195: one shared sentence, "Give only the ID for each company or insider, with no name". It removed all format errors. Round 3, $0.217: two shared sentences (abstain instead of answering 0; abstain instead of giving a partial count) and one search tip per engine. The wrong counts of `vector` on totals went from 4 to 1, and it abstained on the other 3. `router` and `kg` each lost one text + links answer. With 4 questions per type and one run, such small differences can be chance.
  - Vector check after round 2, $0.066: with 24,000 characters the score was the same in every type, at about 40% more cost per answer. The limit stays 12,000.
  - Money: $0.688 spent, $9.312 left. Measured average over the 3 rounds: $0.00185 per answer. With the real mix of test questions: test run about $3.07, extra test about $0.64. `make estimate` still counts the fourth round ($0.21), which will not run.
  - `arms_without_templates` in `src/arms/no_templates.py` opens `sql-no-templates` and `kg-no-templates` for ticket 18. They are made from the normal arms, and a test compares the whole request: only the three tools are gone. They have never been used with a paid call.
