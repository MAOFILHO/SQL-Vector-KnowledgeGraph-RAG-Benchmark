# 11: Give the sql and kg arms the same query templates

**What to build:** The `sql` and `kg` arms can both find a company, find a shortest director path, and list companies within a number of board hops, as well as writing their own queries. This is tested with fake LLM responses.

**Blocked by:** 10 (Owner reviews the questions)

**Status:** resolved

- [x] `find_company`, `shortest_path` and `within_hops` exist for both arms with the same inputs, outputs and descriptions
- [x] Both arms return equivalent results, checked against the gold code on examples that are not test questions. Different valid shortest paths are allowed
- [x] Each template call counts as one of the 3 tool calls
- [x] Templates respect read-only access and the 30-second limit
- [x] Neo4j's warnings about unknown labels, relationship types and property keys (codes 01N50, 01N51 and 01N52) still reach the LLM with the query result, and the query counts as a normal call, the same as a SQL error (built in ticket 05)
- [x] Schema descriptions are still of similar length
- [x] Test questions stay hidden: nothing in this ticket opens, prints or searches `questions/test.jsonl`, its gold answers, or the test rows of `questions.csv`. Only `questions/dev.jsonl` is used

## Comments

- 2026-12-29: Done, with fake LLM responses and no paid calls. `make templates` shows both arms. Notes for later tickets:
  - `template_tools` in `src/arms/templates.py` holds the names, inputs, descriptions and input checks once, for both arms. The queries are in `TEMPLATES` in `src/load/postgres.py` (SQL functions, made by `make load`) and in `src/arms/kg.py` (Cypher).
  - The SQL functions are in their own schema, `templates`, and the LLM is not told about it. Reason: the kg arm cannot use a template inside its own Cypher, so the sql arm should not get that advantage. The **router (ticket 12)** should not mention the schema either. It is hidden, not blocked: a query that names `templates.within_hops` would work, and the error of a template that hits the time limit shows that name. When tuning (ticket 15), check that no saved query uses it.
  - `within_hops` takes at most 10 board hops. Large lists are cut at 12,000 characters, as every result is.
  - The schema descriptions of all three arms are still of similar length. The `vector` arm has no templates, so its tool list is now shorter than that of the other two.
  - Tests use the worked example in the SPEC, some known companies and the development questions.
