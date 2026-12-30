# 16: Final development score, judge check and prompt freeze (paid)

**What to build:** The tuned arms get a final development score that includes judged answers. The owner checks the judge by hand and decides whether the results are good enough. Then all prompts are frozen.

**Blocked by:** 14 (Add the LLM judge with fake responses), 15 (Tune on the development questions (paid))

**Status:** ready-for-human

- [ ] **Stop:** show the estimated cost and wait for the owner's yes before the first paid call
- [ ] **Stop:** after the first batch of 10 judge calls, show the real cost per call and an updated total estimate, and wait for a yes
- [ ] All 32 meaning answers are judged (8 questions, 4 arms). Code scores the other types
- [ ] The development score is reported by question type. A single number per arm is the average of the types
- [ ] The owner scores 30 of the 32 judged answers by hand, picked at random with a fixed seed. The judge's score and the name of the arm stay hidden until all 30 are scored
- [ ] If the owner marks fewer than 8 of the 30 as wrong, wrong or incomplete answers written for this check are added until at least 8 are wrong, and the judge scores them too. They are clearly labelled in the saved file and never count in any arm's score
- [ ] The report shows separately how often the judge accepted a wrong answer and how often it rejected a right one
- [ ] **Stop:** if the judge agrees on fewer than 27 of the 30, show the disagreements and suggest a fix to the judge prompt
- [ ] **Stop:** show the owner the scores and ask whether they are good enough. Moving to Sonnet 5.6 applies to all arms and needs a higher limit or a smaller plan
- [ ] All prompts, including the router's and the judge's, are frozen, and the commit is recorded
- [ ] Test questions stay hidden: nothing in this ticket opens, prints or searches `questions/test.jsonl`, its gold answers, or the test rows of `questions.csv`. Only `questions/dev.jsonl` is used
