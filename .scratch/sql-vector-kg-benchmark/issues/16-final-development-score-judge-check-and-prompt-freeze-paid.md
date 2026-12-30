# 16: Final development score, judge check and prompt freeze (paid)

**What to build:** The tuned arms get a final development score that includes judged answers. The judge is compared with AI-suggested scores, confirmed by the owner. The owner decides whether the results are good enough. Then all prompts are frozen.

**Blocked by:** 14 (Add the LLM judge with fake responses), 15 (Tune on the development questions (paid))

**Status:** resolved

- [x] **Stop:** show the estimated cost and wait for the owner's yes before the first paid call
- [x] **Stop:** after the first batch of 10 judge calls, show the real cost per call and an updated total estimate, and wait for a yes
- [x] All 32 meaning answers are judged (8 questions, 4 arms). Code scores the other types
- [x] The development score is reported by question type. A single number per arm is the average of the types
- [x] 30 answers are prepared before the scoring: 22 real ones from round 3, picked with a fixed seed and spread evenly over the four arms and the 8 questions, and 8 made-up ones that are wrong or incomplete, some of them convincing. All 30 are shuffled
- [x] The 30 get AI-suggested scores, confirmed by the owner, 5 at a time, before any judge call. Which answers are made up, the name of the arm and the judge's score stay hidden until all 30 scores are confirmed
- [x] The judge scores the 30 and the 10 other real answers. The made-up answers are clearly labelled in the saved file and never count in any arm's score. No answers are added after the scoring
- [x] The report shows separately how often the judge accepted a wrong answer and how often it rejected a right one, and every disagreement with both reasons
- [x] **Stop:** if the judge agrees on fewer than 27 of the 30, show the disagreements and suggest a fix to the judge prompt
- [x] **Stop:** show the owner the scores and ask whether they are good enough. Moving to Sonnet 5.6 applies to all arms and needs a higher limit or a smaller plan
- [x] All prompts, including the router's and the judge's, are frozen, and the commit is recorded
- [x] Test questions stay hidden: nothing in this ticket opens, prints or searches `questions/test.jsonl`, its gold answers, or the test rows of `questions.csv`. Only `questions/dev.jsonl` is used

## Comments

- 2026-12-30: How the 30 answers of the judge check are scored: from answer 1 on, another AI suggested the scores and the owner confirmed them. So the check compares the judge with AI-suggested scores that a person confirmed, not with scores that a person made alone. Always call them "AI-suggested scores, confirmed by the owner", never "human scores".
- 2026-12-30: The 30 AI-suggested scores, confirmed by the owner, were locked before the first judge call. No score may change after that. SHA-256 of `results/judge-check/tuning-round-3.csv`: `0adf8370e3d73634b24283740ebf39caac99922b284ea6ab7683460eb70af011`.
- 2026-12-30: For the report: the 10 real round 3 answers that are not among the 30 are scored by the judge only, with no other check.
- 2026-12-30: Result of the judge check on round 3: the judge agrees with the AI-suggested scores, confirmed by the owner, on 30 of 30. It accepted 0 of 9 wrong answers and rejected 0 of 21 right ones. Only 1 of the 9 wrong answers is a real one, the other 8 are made up, so the check says little about how the judge treats real wrong answers. All 40 judge calls together cost $0.10. Nothing is frozen yet.
- 2026-12-30: The owner said that the scores are good enough and approved the freeze. Haiku 5.5 stays the model of all arms. Freeze commit: `201ff0c9769431de7558c621b529842951aef87f`, tag `freeze-v1`. Fingerprint in `freeze.json`: `862f7dae9fcae6c70f0109df9dcf8dd44853ff504fd97fb143a3eae4b4cf9cfd`. The database images are now pinned by their exact digest. They are the same images as during tuning.
