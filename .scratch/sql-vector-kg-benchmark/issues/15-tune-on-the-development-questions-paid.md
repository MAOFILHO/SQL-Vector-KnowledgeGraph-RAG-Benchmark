# 15: Tune on the development questions (paid)

**What to build:** All four arms are tuned with real LLM calls on the 28 development questions, with the same effort for each arm. The owner sees real costs and a development score per arm.

**Blocked by:** 12 (Add the router arm), 13 (Score development answers with code)

**Status:** ready-for-human

- [ ] **Stop:** show the estimated cost and wait for the owner's yes before the first paid call
- [ ] **Stop:** after the first 10 paid arm calls, show the real cost per call and an updated total estimate, and wait for a yes
- [ ] The test from ticket 13, which fails if tuning loads the test question file, passes before the first paid call
- [ ] Every arm gets the same number of tuning rounds, at most the 4 passes in SPEC section 9
- [ ] The judge is not used in these rounds
- [ ] Scores are compared by question type, or as the average of the types, so the extra meaning questions get no extra weight
- [ ] Each round's scores, costs and prompt changes are recorded, including changes that did not help
- [ ] The estimate for the test run is updated with measured tokens per attempt
- [ ] The `sql` and `kg` arms can run with `find_company`, `shortest_path` and `within_hops` removed and nothing else changed, saved as `sql-no-templates` and `kg-no-templates`. This is for the extra test in SPEC section 4. It is built and tested with fake LLM responses here, before the freeze
- [ ] One check, after round 2: the `vector` arm with a 24,000-character result limit on the lookup, totals, multi-hop and text + links development questions, with a hard stop at $0.25. Its answers are kept apart from the tuning results, and the limit of the real test stays 12,000
- [ ] Nothing is tuned for the extra test: these two variants get no tuning rounds, no paid calls and no prompt changes of their own
- [ ] Test questions stay hidden: nothing in this ticket opens, prints or searches `questions/test.jsonl`, its gold answers, or the test rows of `questions.csv`. Only `questions/dev.jsonl` is used
