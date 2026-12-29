# 12: Add the router arm

**What to build:** A fourth arm, `router`, chooses which engines to use for each question and answers in the same format. Its choice is saved and shown. This is tested with fake LLM responses.

**Blocked by:** 11 (Give the sql and kg arms the same query templates)

**Status:** ready-for-agent

- [ ] The router can use the tools of all three engines, with at most 3 tool calls in total per question
- [ ] It uses the same model, effort, answer prompt and repair policy as the other arms
- [ ] The tokens and time of the routing step are included in its totals
- [ ] The engines it chose are logged for every question
- [ ] It can combine links and text in one answer
- [ ] Test questions stay hidden: nothing in this ticket opens, prints or searches `questions/test.jsonl`, its gold answers, or the test rows of `questions.csv`. Only `questions/dev.jsonl` is used
