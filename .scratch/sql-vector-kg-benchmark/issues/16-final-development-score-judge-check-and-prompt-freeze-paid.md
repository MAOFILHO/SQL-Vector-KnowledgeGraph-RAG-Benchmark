# 16: Final development score, judge check and prompt freeze (paid)

**What to build:** The tuned arms get a final development score that includes judged answers. The owner checks the judge by hand and decides whether the results are good enough. Then all prompts are frozen.

**Blocked by:** 14 (Add the LLM judge with fake responses), 15 (Tune on the development questions (paid))

**Status:** ready-for-human

- [ ] **Stop:** show the estimated cost and wait for the owner's yes before the first paid call
- [ ] **Stop:** after the first batch of 10 judge calls, show the real cost per call and an updated total estimate, and wait for a yes
- [ ] All 32 meaning and text + links answers are judged (8 questions, 4 arms)
- [ ] The owner scores 30 of these answers by hand before seeing the judge's verdicts
- [ ] **Stop:** if the judge agrees on fewer than 27 of 30, show the disagreements and suggest a fix to the judge prompt
- [ ] **Stop:** show the owner the scores and ask whether they are good enough. Moving to Sonnet 5.6 applies to all arms and needs a higher limit or a smaller plan
- [ ] All prompts, including the router's and the judge's, are frozen, and the commit is recorded
- [ ] Test questions stay hidden: nothing in this ticket opens, prints or searches `questions/test.jsonl`, its gold answers, or the test rows of `questions.csv`. Only `questions/dev.jsonl` is used
