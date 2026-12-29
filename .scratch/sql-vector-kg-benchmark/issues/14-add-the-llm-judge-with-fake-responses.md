# 14: Add the LLM judge with fake responses

**What to build:** Meaning and text + links answers can be scored by an LLM judge through the Message Batches API. It is built and tested with fake responses; the first paid judge calls happen in ticket 16.

**Blocked by:** 06 (Track spending and stop at the limit), 13 (Score development answers with code)

**Status:** ready-for-agent

- [ ] The judge sees only the question, the gold answer, the arm's answer and the text of the cited evidence (tested)
- [ ] It uses `judge_model` from config and always runs in batches
- [ ] A batch is sent only if its highest possible cost fits in what is left
- [ ] Verdicts are saved. A restart collects a batch already sent and does not pay for it again (tested)
- [ ] The judge can run on a first batch of 10 and then stop
- [ ] The judge does not see which arm wrote an answer
- [ ] A sheet for the owner to score answers by hand can be produced, without showing the judge's verdicts
- [ ] Test questions stay hidden: nothing in this ticket opens, prints or searches `questions/test.jsonl`, its gold answers, or the test rows of `questions.csv`. Only `questions/dev.jsonl` is used
