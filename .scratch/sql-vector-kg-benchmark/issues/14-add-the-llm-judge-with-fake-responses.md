# 14: Add the LLM judge with fake responses

**What to build:** Meaning answers can be scored by an LLM judge through the Message Batches API. It is built and tested with fake responses; the first paid judge calls happen in ticket 16.

**Blocked by:** 06 (Track spending and stop at the limit), 13 (Score development answers with code)

**Status:** ready-for-agent

- [ ] The judge sees only the question, the gold answer, the arm's answer and the text of the cited evidence (tested). For meaning questions it also sees the "must include" and "optional" lists and the passage that proves the gold answer
- [ ] For meaning questions, the judge accepts an answer that has every "must include" point, in any wording, and nothing that contradicts the passage. Missing optional details never make an answer wrong. A point can say "at least two of" or "either one is enough", and the judge must follow that (the prompt says this, and a test checks that both lists and the passage are sent)
- [ ] For every correct meaning answer, the judge also records whether the passages that the arm cited really support it. An answer with no cited passage, or with passages that do not support it, stays correct but has no proof (tested)
- [ ] The judge scores meaning questions only. Code scores all other types, including text + links
- [ ] It uses `judge_model` from config and always runs in batches
- [ ] A batch is sent only if its highest possible cost fits in what is left
- [ ] Verdicts are saved. A restart collects a batch already sent and does not pay for it again (tested)
- [ ] The judge can run on a first batch of 10 and then stop
- [ ] The judge does not see which arm wrote an answer
- [ ] A sheet for the owner to score 30 answers by hand can be produced, picked at random with a fixed seed. It shows neither the judge's verdicts nor the name of the arm (tested)
- [ ] Answers written to check the judge can be added and judged. They are clearly labelled in the saved file and never count in any arm's score (tested)
- [ ] The judge check reports how many of the 30 agree, how often the judge accepted a wrong answer, and how often it rejected a right one (tested)
- [ ] Test questions stay hidden: nothing in this ticket opens, prints or searches `questions/test.jsonl`, its gold answers, or the test rows of `questions.csv`. Only `questions/dev.jsonl` is used
