# 12: Add the router arm

**What to build:** A fourth arm, `router`, chooses which engines to use for each question and answers in the same format. Its choice is saved and shown. This is tested with fake LLM responses.

**Blocked by:** 11 (Give the sql and kg arms the same query templates)

**Status:** resolved

- [x] The router can use the tools of all three engines, with at most 3 tool calls in total per question
- [x] It uses the same model, effort, answer prompt and repair policy as the other arms
- [x] The tokens and time of the routing step are included in its totals
- [x] The engines it chose are logged for every question
- [x] It can combine links and text in one answer
- [x] Test questions stay hidden: nothing in this ticket opens, prints or searches `questions/test.jsonl`, its gold answers, or the test rows of `questions.csv`. Only `questions/dev.jsonl` is used

## Comments

- 2026-12-29: Done, with fake LLM responses and no paid calls. `make ask` shows all four arms. `make router` shows the router combining links and text for `dev-text-links-01`. Notes for later tickets:
  - The router works in two steps: it chooses engines (one extra LLM reply, which is not a tool call), then answers with the tools of those engines only. With one engine, the second step sends exactly the same requests as the arm of that engine.
  - Each saved attempt holds `routing`: the engines, and the tokens and time of the choice alone. These are in the totals too. An empty list of engines means that it made no valid choice and got all three.
  - The prompt for the choice is `ROUTING_PROMPT` in `src/arms/router.py`, next to the two short texts for several engines. Tune them in ticket 15 and freeze them in ticket 16.
  - If both `sql` and `kg` are chosen, their templates are called `sql_find_company`, `kg_find_company` and so on, because the API refuses two tools with the same name.
  - Fake responses show that the parts work together. They say nothing about how well the real LLM chooses: ticket 15 shows that.
  - The router uses more tokens than the other arms. The estimate still uses one guess for every arm, until real answers replace it. The highest possible cost of one question through all four arms is now about $0.23.
