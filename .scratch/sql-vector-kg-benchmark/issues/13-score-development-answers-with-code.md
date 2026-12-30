# 13: Score development answers with code

**What to build:** One tuning command runs the arms on the development questions and prints a score per arm and question type. Code scores lookup, totals, multi-hop, text + links and no-answer. Meaning shows "not scored". This is tested with fake LLM responses.

**Blocked by:** 10 (Owner reviews the questions)

**Status:** ready-for-agent

- [ ] IDs, numbers and sets need an exact match. Paths are checked with code against the data
- [ ] A text + links answer is correct only if its full list of companies matches exactly. How many companies were right, missed and wrongly added is also shown per arm, as a description only (tested)
- [ ] The development score is reported by question type. A single number per arm is the average of the scores per type, so the 4 extra meaning questions get no extra weight (tested)
- [ ] Wrong-but-confident and abstained are reported separately from correct
- [ ] Time, database time and tokens are shown per arm
- [ ] Scores come from saved answers, so scoring again makes no LLM calls
- [ ] A test fails if the tuning command loads the test question file, directly or through any shared code
- [ ] Test questions stay hidden: nothing in this ticket opens, prints or searches `questions/test.jsonl`, its gold answers, or the test rows of `questions.csv`. Only `questions/dev.jsonl` is used
